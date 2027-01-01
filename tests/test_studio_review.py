import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from runtime.config import DEFAULT_CONFIG, load_config
from runtime.paths import JobPaths
from studio.worker import RunContext
from web.server import create_app, resume_after_detection
from web.store import Settings
from workflow.edits import edit_translations
from workflow.engine import execute, read_json, write_json
from workflow.nodes import TTS
from workflow.speech import cached_lines, line_cache


class StudioReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings = Settings(data_dir=Path(tmp.name), config=DEFAULT_CONFIG, jobs_per_gpu=1, min_free_bytes=0)
        profile = {"id": "modern", "models": [], "available": True}
        with patch("web.server.service_profile", return_value=profile):
            self.app = create_app(settings, start_worker=False)
        self.client = self.session()
        self.store = self.app.state.store
        self.worker = self.app.state.worker
        upload = self.client.post("/api/uploads", json={"filename": "clip.mp4", "size": 4}).json()["upload_id"]
        self.client.put(f"/api/uploads/{upload}", content=b"test", headers={"Upload-Offset": "0"})
        with patch("web.server.probe_video", return_value=3):
            job = self.client.post("/api/jobs", json={"upload_id": upload, "target_language": "en"}).json()
        self.job = job["id"]
        self.endpoint = f"/api/jobs/{self.job}/studio"
        self.source = self.store.upload_path(upload)
        self.paths = JobPaths(self.store.output(self.job))
        self.config = load_config(DEFAULT_CONFIG)

    def session(self):
        client = TestClient(self.app)
        self.addCleanup(client.close)
        client.headers["X-CSRF-Token"] = client.get("/api/bootstrap").json()["csrf_token"]
        return client

    def test_workbench_exposes_review_without_the_canvas(self):
        for path in ("/studio", "/static/studio/index.html"):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get("/api/studio/catalog").status_code, 200)

    def test_review_waits_for_a_new_language_only_if_all_dialogue_matches(self):
        routes = self.app.state.studio
        graph = self.client.get("/api/studio/catalog").json()["template"]
        nodes = {n["id"]: n["params"] for n in graph["nodes"]}
        nodes["source"]["upload_id"] = self.source.parent.name
        nodes["translation"]["target_language"] = "en"
        url = "/api/studio/workflows"
        wid = self.client.put(url, json={"graph": graph}).json()["id"]
        url += "/" + wid
        run = self.client.post(url + "/run", json={"target": "mix", "check_language": True}).json()
        folder = routes.store.run_directory(wid, run["id"])
        source = folder / "recognition.json"
        speech = {"language": "en", "segments": [{"text": "Hello there.", "start": 0, "end": 2}]}
        write_json(source, speech)
        recognition = {"status": "succeeded", "nodes": {"recognition": {
            "status": "cached", "outputs": {"recognition": str(source)}}}}
        with patch("studio.worker.StageClient"), patch.dict("os.environ", DUB_STAGE_SOCKET="unused"):
            worker = RunContext(folder / "request.json")
        with patch("studio.worker.execute", return_value=recognition) as execute_stage:
            worker.run()
        self.assertEqual([c.kwargs["target"] for c in execute_stage.call_args_list], ["recognition"])
        with self.store.connection(write=True) as db:
            routes.queue.claim(db, 0, float("inf"))
        routes.queue.finish(run["id"], "succeeded")
        self.assertTrue(self.client.get(url).json()["latest_run"]["translation_skipped"])
        speech["segments"].append({"text": "欢迎光临。", "start": 2, "end": 4, "language": "zh"})
        write_json(source, speech)
        with patch("studio.worker.execute", side_effect=[recognition, {"status": "succeeded", "nodes": {}}]) as call:
            worker.run()
        self.assertEqual([c.kwargs["target"] for c in call.call_args_list], ["recognition", "mix"])
        self.assertFalse(self.client.get(url).json()["latest_run"].get("translation_skipped"))
        write_json(folder / "result.json", {"translation_skipped": True})
        self.client.put(url, json={"graph": graph, "revision": 1})
        self.assertFalse(self.client.get(url).json()["latest_run"].get("translation_skipped"))

    def test_legacy_review_preserves_mixed_dialogue_and_manual_edits(self):
        from studio.artifacts import RunArtifacts

        wid, rid = "draft", "take"
        folder = self.app.state.studio.store.run_directory(wid, rid)
        script = folder / "translation.json"
        write_json(folder / "result.json", {"nodes": {"translation_edit": {"outputs": {"translation": str(script)}}}})
        line = {"human_speech": True, "reason": "source_already_in_target_language", "status": "preserve_original"}
        write_json(script, {"utterances": [line]})
        artifacts = RunArtifacts(self.app.state.studio.store, wid, rid)
        self.assertTrue(artifacts.language_required())
        for other in ({"status": "translated", "target_text": "Welcome."}, {"status": "pending"},
                      {**line, "status": "pending", "manual_translation": True, "target_text": "Hello!"}):
            write_json(script, {"utterances": [line, other]})
            self.assertFalse(artifacts.language_required())
        script.write_text("{")
        self.assertFalse(artifacts.language_required())

    def test_direct_translation_can_change_only_a_skipped_target(self):
        endpoint = f"/api/jobs/{self.job}/retranslate"
        other = {"target_language": "zh"}
        self.assertEqual(self.client.post(endpoint, json=other).status_code, 409)
        write_json(self.paths.state, {"result_mode": "passthrough_original", "detected_source_language": "en",
                                     "request": {"config": {**self.config, "target_language": "en", "source_language": "auto"}},
                                     "completed": ["prepare", "audio_nemotron3", "report"]})
        write_json(self.paths.report, {"translation_skipped": "auto_detected_same_as_target"})
        write_json(self.paths.recognition, {"language": "en"})
        write_json(self.paths.media, {})
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET status='succeeded' WHERE id=?", (self.job,))
        self.assertEqual(self.session().post(endpoint, json=other).status_code, 404)
        self.assertEqual(self.client.post(endpoint, json={"target_language": "en"}).status_code, 422)
        self.assertEqual(self.client.post(endpoint, json=other).status_code, 202)
        self.assertEqual(self.client.post(endpoint, json=other).status_code, 409)
        row = self.store.job(self.job)
        self.assertEqual((row["status"], row["target_language"]), ("queued", "zh"))
        self.paths.final.write_bytes(b"old copy")
        resume_after_detection(self.paths.root, row)
        self.assertFalse(self.paths.report.exists())
        self.assertFalse(self.paths.final.exists())
        state = read_json(self.paths.state)
        self.assertEqual(state["request"]["config"]["target_language"], "zh")
        self.assertEqual(state["completed"], ["prepare", "audio_nemotron3"])
        self.assertTrue(self.paths.recognition.is_file())
        self.assertEqual(self.source.read_bytes(), b"test")

    def finish(self):
        p = self.paths
        for path in (p.media, p.recognition, p.vision, p.identity, p.timed_plan, p.source_audio_manifest,
                     p.audio_mix, p.native_plan, p.render_manifest, p.final.with_suffix(".json")):
            write_json(path, {})
        p.final.write_bytes(b"original")
        rows = [{"id": str(i), "text": "source", "target_text": f"final {i}", "status": "translated",
                 "duration_fit_complete": True, "tts_aligned_path": str(p.speech / f"{i}.wav")} for i in range(2)]
        write_json(p.speech / "assembly_request.json", {"records": rows})
        write_json(p.dialogue, {"utterances": rows, "source_language": "zh", "target_language": "en"})
        for row in rows:
            Path(row["tts_aligned_path"]).write_bytes(b"voice")
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET status='succeeded' WHERE id=?", (self.job,))

    def test_review_reopens_saved_revision_and_only_changed_line_needs_speech(self):
        self.assertEqual(self.client.post(self.endpoint).status_code, 409)
        self.finish()
        self.assertEqual(self.session().post(self.endpoint).status_code, 404)
        with patch("workflow.engine.Context.call", side_effect=AssertionError("unexpected inference")):
            workflow = self.client.post(self.endpoint).json()["workflow_id"]
        url = f"/api/studio/workflows/{workflow}"
        data = self.client.get(url).json()
        run = data["latest_run"]["id"]
        preview = self.client.get(f"{url}/runs/{run}/nodes/tts").json()
        voice = next(item for item in preview["artifacts"] if item["name"] == "0.wav")
        self.assertEqual(self.client.get(voice["url"]).content, b"voice")
        self.assertEqual(self.session().get(voice["url"]).status_code, 404)
        graph = data["graph"]
        editor = next(n for n in graph["nodes"] if n["type"] == "TranslationEdit")
        editor["params"]["edits"] = [{"id": "1", "target_text": "New line"}]
        saved = self.client.put(url, json={"name": "edited", "graph": graph, "revision": 1})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(self.client.post(self.endpoint).json()["workflow_id"], workflow)
        self.assertEqual(self.client.get(url).json()["revision"], 2)
        root = self.app.state.studio_store.directory(workflow)
        result = execute(graph, self.config, root, lambda _: self.source, target="translation_edit")
        self.assertEqual(sum(n["status"] == "cached" for n in result["nodes"].values()), 9)
        doc = read_json(result["nodes"]["translation_edit"]["outputs"]["translation"])
        self.assertEqual([r["target_text"] for r in doc["utterances"]], ["final 0", "New line"])
        self.assertNotIn("duration_fit_complete", doc["utterances"][1])

        def voices(**params):
            return cached_lines(line_cache(root, doc, self.paths.source_audio_manifest, self.config, **(TTS.defaults() | params)))

        self.assertEqual(set(voices()), {"0"})
        self.assertFalse(voices(seed=43))
        (self.paths.speech / "0.wav").write_bytes(b"other")
        self.assertFalse(voices())
        self.assertEqual(self.paths.final.read_bytes(), b"original")

    def test_interrupted_cache_write_does_not_block_other_lines_or_recovery(self):
        from workflow.engine import cached_result, fingerprint

        audio = self.source
        folder = audio.parent
        path = folder / "voice.json"
        row = {"id": "first", "status": "translated", "tts_aligned_path": str(audio)}
        write_json(path, {"row": row, "audio": fingerprint(audio)})
        broken = folder / "broken.json"
        broken.write_text("{")
        self.assertEqual(cached_lines({"first": path, "second": broken, "wrong": path}), {"first": row})
        self.assertIsNone(cached_result(broken, "step"))
        node = {"cache_key": "step", "outputs": {"audio": str(audio)}, "signatures": {"audio": fingerprint(audio)}}
        write_json(broken, node)
        self.assertEqual(cached_result(broken, "step"), node)
        self.assertIsNone(cached_result(broken, "other"))
        audio.unlink()
        self.assertIsNone(cached_result(broken, "step"))

    def test_another_take_changes_only_the_selected_voice_seed(self):
        doc = {"utterances": [{"id": str(i), "target_text": "Hello", "tts_seed_index": i} for i in range(2)]}
        patch = {"id": "1", "target_text": "Hello", "take": 1}
        first, second = edit_translations(doc, [patch])["utterances"]
        self.assertEqual(first, doc["utterances"][0])
        self.assertEqual(second["target_text"], "Hello")
        self.assertEqual(second["tts_seed_index"], 2)
        self.assertEqual(doc["utterances"][1]["tts_seed_index"], 1)
        with self.assertRaises(ValueError):
            edit_translations(doc, [{**patch, "take": -1}])

    def test_unavailable_review_does_not_create_a_workflow(self):
        self.finish()
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET sync_lips=0 WHERE id=?", (self.job,))
        self.assertEqual(self.client.post(self.endpoint).status_code, 409)
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET sync_lips=1 WHERE id=?", (self.job,))
        self.paths.dialogue.unlink()
        self.assertEqual(self.client.post(self.endpoint).status_code, 409)
        self.assertFalse(self.client.get("/api/studio/workflows").json()["workflows"])

    def test_same_queue_and_owner_limits(self):
        self.finish()
        workflow = self.client.post(self.endpoint).json()["workflow_id"]
        store = self.app.state.studio_store
        owner = self.store.job(self.job)["owner"]
        run = store.enqueue(store.get(workflow, owner), "tts")
        store.publish_run(run)
        self.store.settings.session_pending = 1
        upload = {"filename": "another.mp4", "size": 4}
        self.assertEqual(self.client.post("/api/uploads", json=upload).status_code, 429)
        self.assertLess(self.session().post("/api/uploads", json=upload).status_code, 300)
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET status='queued',created_at=0")
        self.assertEqual(self.worker.claim(0)["id"], self.job)
        self.assertEqual(self.worker.claim(0)["id"], run)
        self.assertIsNone(self.worker.claim(0))
