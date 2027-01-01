"""Compact deliveries across the upload, worker, restart and download paths."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from runtime.config import DEFAULT_CONFIG
from runtime.pipeline import Pipeline
from runtime.utils import write_json
from web.server import create_app
from web.store import Settings, Store


class RetentionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = Settings(data_dir=self.root / "service", config=DEFAULT_CONFIG, keep_final_only=True,
                                 max_upload_bytes=4096, min_free_bytes=0)
        profile = {"id": "modern", "models": [], "available": True}
        with patch("web.server.service_profile", return_value=profile):
            self.app = create_app(self.settings, start_worker=False)
        self.store = self.app.state.store
        self.worker = self.app.state.worker
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.client.headers["X-CSRF-Token"] = self.client.get("/api/bootstrap").json()["csrf_token"]
        self.original = self.root / "case.mov"
        self.original.write_bytes(b"original-user-video")

    def submit(self, *, external_request=None):
        upload = self.client.post("/api/uploads", json={"filename": self.original.name,
                                                        "size": self.original.stat().st_size})
        self.assertEqual(upload.status_code, 201, upload.text)
        upload_id = upload.json()["upload_id"]
        body = self.client.put(f"/api/uploads/{upload_id}", content=self.original.read_bytes(),
                               headers={"Upload-Offset": "0"})
        self.assertEqual(body.status_code, 200, body.text)
        with patch("web.server.probe_video", return_value=3.5):
            job = {"upload_id": upload_id, "target_language": "en"}
            if external_request:
                job.update(dubbing_input="speech", request_id=external_request)
            response = self.client.post("/api/jobs", json=job)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def test_restart_retains_only_active_dubbing_inputs(self):
        def prepare(config, body, headers, source, inputs):
            (inputs / "fixture").write_text("active")
        with patch("web.server.load_config", return_value={"tts_backend": "lightx2v", "dubbing_adapter": "fixture"}), \
                patch("web.server.import_module", return_value=SimpleNamespace(prepare=prepare)), \
                patch("web.server.service_profile", return_value={"id": "modern", "models": [], "available": True}):
            app = create_app(self.settings, start_worker=False)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.client.headers["X-CSRF-Token"] = self.client.get("/api/bootstrap").json()["csrf_token"]
        for terminal in ("succeeded", "failed", "canceled"):
            with self.subTest(terminal=terminal):
                job_id = self.submit(external_request=terminal)
                marker = self.store.output(job_id).parent / "dubbing-input" / "fixture"
                recovered = Store(self.settings)
                recovered.recover_cleanup()
                self.assertEqual(marker.read_text(), "active")
                with recovered.connection(write=True) as db:
                    # Retained jobs keep their diagnostics across restart.
                    db.execute("UPDATE jobs SET status=?,delivery=NULL WHERE id=?", (terminal, job_id))
                for _ in range(2):
                    recovered.recover_cleanup()
                    self.assertFalse(marker.exists())
                    self.assertEqual(recovered.job(job_id)["status"], terminal)

    def test_lipsync_owns_both_uploads_and_delivers_only_media(self):
        def upload(name):
            response = self.client.post("/api/uploads", json={"filename": name, "size": 3})
            ident = response.json()["upload_id"]
            self.client.put(f"/api/uploads/{ident}", headers={"Upload-Offset": "0"}, content=b"abc").raise_for_status()
            return ident

        video, audio = upload("silent.mp4"), upload("drive.wav")
        body = {"output_mode": "lipsync", "upload_id": video, "audio_upload_id": audio}
        with TestClient(self.app) as stranger:
            stranger.headers["X-CSRF-Token"] = stranger.get("/api/bootstrap").json()["csrf_token"]
            self.assertEqual(stranger.post("/api/jobs", json=body).status_code, 404)
        with patch("web.server.probe_video", side_effect=[5., 2.]):
            response = self.client.post("/api/jobs", json=body)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["duration"], 2.0)
            self.assertEqual(self.client.post("/api/jobs", json=body).status_code, 409)
        job_id = response.json()["id"]
        row = self.worker.claim(0)
        out = self.store.output(job_id)
        out.mkdir(parents=True)
        (out / "final.mp4").write_bytes(b"result")
        write_json(out / "report.json", {"status": "complete", "video_mode": "audio_only"})
        process = self.process(row)
        self.worker.run_one(row, 0, process)
        self.assertEqual(json.loads(process.stdin.getvalue())["target_audio"], str(self.store.upload_path(audio)))
        result = self.client.get(f"/api/jobs/{job_id}").json()
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(set(result["files"]), {"source", "final.mp4"})
        self.assertFalse(self.store.upload_path(audio).exists())

    def process(self, row, ok=True):
        return SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO(json.dumps(
            {"type": "done", "id": row["id"], "ok": ok}) + "\n"))

    def test_completed_delivery_survives_restart_cleanup_and_downloads(self):
        job_id = self.submit()
        row = self.worker.claim(0)
        out = self.store.output(job_id)
        out.mkdir(parents=True)
        (out.parent / "pipeline.log").write_text("job log")
        scratch = out / "render"
        scratch.mkdir()
        (scratch / "original").symlink_to(self.original)
        (scratch / "frame.png").write_bytes(b"frame")
        expected = {"final.mp4": b"dub", "source.txt": "原文\n".encode(), "translated.txt": b"translated\n"}
        for name, data in expected.items():
            (out / name).write_bytes(data)
        write_json(out / "run.json", {"stage_seconds": {"speech": 1.2}, "stage": "report"})
        write_json(out / "report.json", {"status": "complete", "source_language": "zh", "translated": 1,
                                         "speech_timings": {"tts_seconds": 0.9, "rounds": []}})
        write_json(out / "compose.json", {"duration": 3.5})
        process = self.process(row)
        # Simulate a process exit after committing success but before deleting scratch.
        with patch.object(self.store, "release_files"):
            self.worker.run_one(row, 0, process)
        self.assertTrue(json.loads(process.stdin.getvalue())["keep_final_only"])
        before_cleanup = self.client.get(f"/api/jobs/{job_id}").json()
        self.assertEqual(before_cleanup["status"], "running")
        self.assertEqual(before_cleanup["files"], {})
        self.store.recover_cleanup()
        self.store.recover_cleanup()
        self.assertEqual({p.name for p in out.parent.rglob("*") if p.is_file()}, set(expected) | {"original.mov"})
        self.assertEqual((out / "original.mov").read_bytes(), self.original.read_bytes())
        self.assertFalse(self.store.upload_path(row["upload_id"]).parent.exists())
        self.assertEqual(self.original.read_bytes(), b"original-user-video")
        status = self.client.get(f"/api/jobs/{job_id}").json()
        self.assertEqual(status["status"], "succeeded")
        self.assertEqual(status["detected_source_language"], "zh")
        self.assertEqual(status["stage_seconds"], {"speech": 1.2})
        self.assertEqual(status["speech_timings"], {"tts_seconds": 0.9})
        expected["source"] = self.original.read_bytes()
        self.assertEqual(set(status["files"]), set(expected))
        for name, url in status["files"].items():
            self.assertEqual(self.client.get(url).content, expected[name])
        with TestClient(self.app) as stranger:
            stranger.get("/api/bootstrap")
            self.assertEqual(stranger.get(status["files"]["source"]).status_code, 404)
        for url in ("files/report.json", "files/comparison.mp4"):
            self.assertEqual(self.client.get(f"/api/jobs/{job_id}/{url}").status_code, 404)

    def test_legacy_three_file_delivery_survives_cleanup(self):
        job_id = self.submit()
        row = self.worker.claim(0)
        out = self.store.output(job_id)
        out.mkdir(parents=True)
        for name in ("final.mp4", "source.txt", "translated.txt"):
            (out / name).write_bytes(b"existing result")
        summary = json.dumps({"result_video_file": "final.mp4"})
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET status='succeeded',delivery=? WHERE id=?", (summary, job_id))
        self.store.upload_path(row["upload_id"]).unlink()
        self.store.recover_cleanup()
        self.store.release_files(job_id)
        status = self.client.get(f"/api/jobs/{job_id}").json()
        self.assertEqual(status["status"], "succeeded")
        self.assertEqual(set(status["files"]), {"final.mp4", "source.txt", "translated.txt"})
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}/source").status_code, 404)

    def test_historical_subtitle_job_download(self):
        job_id = self.submit()
        out = self.store.output(job_id)
        out.mkdir(parents=True)
        (out / "final.mp4").write_bytes(b"existing video")
        (out / "source.txt").write_text("Hello")
        (out / "translated.txt").write_text("Hallo")
        summary = json.dumps({"result_video_file": "final.mp4", "video_mode": "subtitles"})
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET status='succeeded', delivery=?, output_mode='subtitles', target_language='nl' WHERE id=?",
                       (summary, job_id))
        self.store.recover_cleanup()
        status = self.client.get(f"/api/jobs/{job_id}").json()
        self.assertEqual((status["status"], status["target_language"]), ("succeeded", "nl"))
        self.assertEqual(self.client.get(status["files"]["final.mp4"]).content, b"existing video")

    def test_cancellation_waits_for_the_running_stage_and_failure_discards_partials(self):
        job_id = self.submit()
        row = self.worker.claim(0)
        process = self.process(row)
        self.worker.processes[0] = process

        def cancel_during_stage(process):
            self.worker.cancel(job_id, row["owner"])
            self.assertTrue((self.store.output(job_id).parent / ".cancel").is_file())
            self.assertTrue(self.store.upload_path(row["upload_id"]).is_file())
            return {"type": "done", "id": job_id, "ok": False, "error": "Dubbing job canceled"}

        with patch.object(self.worker, "receive", side_effect=cancel_during_stage):
            self.worker.run_one(row, 0, process)
        self.assertEqual(self.store.job(job_id)["status"], "canceled")
        self.assertFalse(self.store.output(job_id).parent.exists())
        self.assertFalse(self.store.upload_path(row["upload_id"]).exists())

        job_id = self.submit()
        row = self.worker.claim(0)
        out = self.store.output(job_id)
        out.mkdir(parents=True)
        (out / "final.mp4").write_bytes(b"partial")
        write_json(out / "report.json", {"status": "complete"})
        self.worker.run_one(row, 0, self.process(row))
        self.assertEqual(self.store.job(job_id)["status"], "failed")
        self.assertTrue(self.store.job(job_id)["error"])
        self.assertFalse(out.parent.exists())
        self.assertFalse(self.store.upload_path(row["upload_id"]).exists())

    def test_cancel_before_dispatch_and_legacy_job_keep_policy(self):
        job_id = self.submit()
        row = self.worker.claim(0)
        self.worker.cancel(job_id, row["owner"])
        self.worker.run_one(row, 0, self.process(row))
        self.assertFalse(self.store.output(job_id).parent.exists())
        self.assertFalse(self.store.upload_path(row["upload_id"]).exists())

        self.settings.keep_final_only = False
        job_id = self.submit()
        row = self.worker.claim(0)
        self.worker.cancel(job_id, row["owner"])
        self.assertTrue(self.store.upload_path(row["upload_id"]).is_file())
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}/source").content, self.original.read_bytes())

    def arguments(self, source, output):
        return SimpleNamespace(source=source, source_filename=self.original.name, output=output, config=DEFAULT_CONFIG,
                               target_language="en", source_language="auto", resume=True, keep_final_only=True,
                               analysis_plan=None, source_audio_manifest=None, dialogue=None)

    def test_passthrough_preserves_recognized_transcript_and_video_container(self):
        job_id = self.submit()
        row = self.worker.claim(0)
        out = self.store.output(job_id)
        p = Pipeline(self.arguments(self.store.upload_path(row["upload_id"]), out))
        write_json(p.paths.recognition, {"language": "en", "segments": [{"text": "Hello there."}]})
        self.assertTrue(p.preserve_same_language(p.paths.recognition))
        self.worker.run_one(row, 0, self.process(row))
        status = self.client.get(f"/api/jobs/{job_id}").json()
        self.assertEqual(status["translation_skipped"], "auto_detected_same_as_target")
        self.assertEqual(status["result_video_file"], "final.mov")
        for name in ("source.txt", "translated.txt"):
            self.assertEqual(self.client.get(status["files"][name]).text, "Hello there.\n")
        video = self.client.get(status["files"]["final.mov"])
        self.assertEqual(video.content, self.original.read_bytes())
        self.assertIn("case.mov", video.headers["Content-Disposition"])

    def test_vision_frames_reclaimed_before_identity_and_vision_resumes(self):
        calls = []
        args = self.arguments(self.original, self.root / "analysis")

        def execute(python, call, log, env):
            calls.append(call.module)
            path = pipeline.paths
            if call.module == "stages.prepare.run":
                path.work.mkdir()
                write_json(path.media, {})
            elif call.module == "stages.recognition.run":
                write_json(path.recognition, {"language": "zh"})
            elif call.module == "stages.speakers.run":
                frames = path.vision_work / "frames"
                frames.mkdir(parents=True)
                (frames / "000001.jpg").touch()
                write_json(path.vision, {})
            elif call.module == "stages.speakers.identity":
                self.assertFalse((path.vision_work / "frames").exists())
                write_json(path.identity, {})
            else:
                write_json(path.plan, {"analysis": "done"})

        pipeline = Pipeline(args, execute=execute)
        self.assertEqual(pipeline.analyze(), {"analysis": "done"})
        self.assertEqual(len(calls), 5)
        pipeline = Pipeline(args, execute=execute)
        self.assertEqual(pipeline.analyze(), {"analysis": "done"})
        self.assertEqual(len(calls), 5)

    def test_resume_after_translation_and_failed_lipsync(self):
        job_id = self.submit()
        root = self.store.output(job_id).parent
        root.mkdir(exist_ok=True)
        (root / "translate-only").touch()
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET status='translated', dubbing_input='speech' WHERE id=?", (job_id,))
        path = f"/api/jobs/{job_id}/continue"
        with TestClient(self.app) as other:
            other.headers["X-CSRF-Token"] = other.get("/api/bootstrap").json()["csrf_token"]
            self.assertEqual(other.post(path).status_code, 404)
        for _ in range(2):
            self.assertEqual(self.client.post(path).json()["status"], "queued")
        self.assertTrue((root / "finish-only").exists())
        (root / ".cancel").touch()
        self.worker.cancel(job_id, self.store.job(job_id)["owner"])
        self.store.recover_cleanup()
        self.assertEqual(self.client.post(path).json()["status"], "queued")
        self.assertFalse((root / ".cancel").exists())
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET status='failed' WHERE id=?", (job_id,))
        self.store.release_files(job_id)
        self.store.recover_cleanup()
        self.assertEqual(self.client.post(path).json()["status"], "queued")
        self.assertEqual(self.worker.claim(0)["id"], job_id)
        self.assertIsNone(self.worker.claim(0))
