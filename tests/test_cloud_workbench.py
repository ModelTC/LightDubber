import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from scripts.platform_api import ApiError, Client, DownloadInterrupted
from web.cloud import create_app
from web.store import Settings


class CloudWorkbenchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = Settings(data_dir=self.root, min_free_bytes=0)
        self.app = create_app(self.settings)
        self.client = self.browser()
        self.key = "only-in-this-browser-session"
        self.route = {"dub": "seed", "lipsync": "api"}
        self.calls = []
        self.start_patch("web.cloud_tasks.probe_video", return_value=4)
        self.start_patch("scripts.platform_api.probe", return_value={"width": 640, "height": 360, "duration_seconds": 4})
        self.start_patch("scripts.platform_api.Client.call", autospec=True, side_effect=self.call)
        self.start_patch("scripts.platform_api.Client.download", side_effect=self.download)
        self.prepare_upload()

    def prepare_upload(self):
        self.connect()
        upload = self.client.post("/api/uploads", json={"filename": "clip.mp4", "size": 4}).json()["upload_id"]
        self.client.put(f"/api/uploads/{upload}", content=b"clip", headers={"Upload-Offset": "0"})
        self.body = {**self.route, "upload_id": upload, "target": "en"}

    def enable_local(self):
        from runtime.config import DEFAULT_CONFIG
        from web.server import create_app as gpu_app

        self.settings.config = DEFAULT_CONFIG
        with patch("web.server.service_profile", return_value={"id": "modern", "models": [], "available": True}):
            self.app = gpu_app(self.settings, start_worker=False)
        self.client = self.browser()
        self.prepare_upload()

    def start_patch(self, name, **kwargs):
        p = patch(name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def browser(self):
        client = TestClient(self.app)
        self.addCleanup(client.close)
        client.headers["X-CSRF-Token"] = client.get("/api/bootstrap").json()["csrf_token"]
        return client

    def connect(self):
        resp = self.client.post("/api/cloud/session", json=self.route, headers={"X-LightX2V-Key": self.key})
        self.assertTrue(resp.json()["connected"])
        self.assertNotIn(self.key, resp.text)

    def call(self, client, path, body=None, **kwargs):
        self.assertEqual(client.key, self.key)
        self.calls.append((path, body))
        if path == "task/list":
            return {}
        if path == "model/specs":
            return {"specs": [{"model_cls": name, "parameters": {
                "target_language": {"options": ["en", "ja"]}, "include": {}, "output_type": {}}}
                for name in ("SeedAudioDub", "LightDubber", "TBDub")]}
        if path == "billing/quote":
            return {"quoted_credits": 20}
        if path == "task/submit":
            if getattr(self, "drop_response", False):
                raise TimeoutError
            self.submitted = body
            return {"task_id": "job"}
        if path == "task/resume":
            self.assertEqual(body, {"task_id": "job"})
            self.failed = False
            if getattr(self, "drop_retry_response", False):
                raise TimeoutError
            return {}
        if path == "task/query":
            if getattr(self, "failed", False):
                return {"status": "FAILED", "task_id": "job"}
            outputs = {k: {"kind": k} for k in ("audio", "video", "lipsync_report")}
            for slot in ("subtitles", "subtitles_source"):
                outputs[slot] = [{"format": f, "kind": slot} for f in ("jsonl", "srt")]
            return {"status": "SUCCEED", "task_id": "job", "outputs": outputs}
        raise AssertionError(path)

    @staticmethod
    def download(file, path, **kwargs):
        if file["kind"].startswith("subtitles"):
            text = "原文" if file["kind"] == "subtitles_source" else "Hello"
            path.write_text(json.dumps({"start": 0, "end": 2, "text": text}))
        elif file["kind"] == "lipsync_report":
            path.write_text('{"rendered":[{}],"audio_only":[]}')
        else:
            path.write_text(file["kind"])

    def quote(self, **changes):
        resp = self.client.post("/api/cloud/quote", json={**self.body, **changes})
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def finish(self, ticket, status="succeeded"):
        path = f"/api/cloud/confirm/{ticket}"
        resp = self.client.post(path)
        self.assertEqual(resp.status_code, 202, resp.text)
        self.assertEqual(self.client.post(path).status_code, 409)
        return self.wait(ticket, status)

    def wait(self, ticket, status):
        url = f"/api/cloud/projects/{ticket}"
        for _ in range(200):
            result = self.client.get(url).json()
            if result["status"] not in ("queued", "running"):
                self.assertEqual(result["status"], status, result)
                return result
            time.sleep(.01)
        self.fail("Task did not finish")

    def test_skipped_cloud_review_requotes_original_without_reusing_old_subtitles(self):
        with patch("web.cloud_tasks.run_cloud", return_value=False):
            first = self.finish(self.quote(review=True)["ticket"])
        self.assertTrue(first["translation_skipped"])
        self.assertFalse(first["can_review"])
        new = {**self.route, "parent": first["id"], "review": True, "target": "ja"}
        url = "/api/cloud/quote"
        self.assertEqual(self.client.post(url, json={**new, "target": "en"}).status_code, 422)
        self.assertEqual(self.client.post(url, json={**new, "review": False}).status_code, 409)
        ticket = self.client.post(url, json=new)
        self.assertEqual(ticket.status_code, 200, ticket.text)
        self.assertNotIn("task/submit", [name for name, _ in self.calls])
        final = self.finish(ticket.json()["ticket"])
        self.assertEqual(final["target"], "ja")
        self.assertTrue(final["review"] and final["can_review"])
        self.assertNotIn("dubbing_config", self.submitted)

    def test_zero_render_keeps_the_dub_and_report(self):
        report = {"rendered": [], "audio_only": [{"start": 0, "end": 2}]}

        def download(file, path, **kwargs):
            if file["kind"] == "lipsync_report":
                path.write_text(json.dumps(report))
            else:
                self.download(file, path, **kwargs)

        with patch.object(Client, "download", side_effect=download):
            job = self.finish(self.quote()["ticket"])
        self.assertEqual(job["video_mode"], "audio_only")
        self.assertEqual(job["lipsync_report"], report)
        self.assertIsNone(job["resume"])
        self.assertEqual(self.client.get(job["files"]["final.mp4"]).content, b"video")
        self.assertEqual(self.client.get(job["files"]["mixed.wav"]).content, b"audio")

    def test_retry_requires_confirmation_and_reuses_original_task(self):
        self.failed = True
        ticket = self.quote()["ticket"]
        self.assertEqual(self.finish(ticket, "failed")["resume"], "retry")
        path = f"/api/cloud/projects/{ticket}/resume"
        self.assertEqual(self.client.post(path).status_code, 409)
        path += "?retry_failed=true"
        with patch.object(Client, "quote", return_value=21):
            self.assertEqual(self.client.post(path).status_code, 200)
            self.assertEqual(self.wait(ticket, "failed")["updated_credits"], 21)
            self.assertEqual(self.client.post(path).status_code, 409)
            self.assertNotIn("task/resume", dict(self.calls))
            self.assertEqual(self.client.post(path + "&approved_credits=21").status_code, 200)
            self.wait(ticket, "succeeded")
        self.assertEqual(self.client.post(path).status_code, 409)
        calls = [name for name, _ in self.calls]
        self.assertEqual(calls.count("task/submit"), 1)
        self.assertEqual(calls.count("task/resume"), 1)

    def test_lost_retry_response_only_polls_the_original_receipt(self):
        self.failed = True
        ticket = self.quote()["ticket"]
        self.finish(ticket, "failed")
        path = f"/api/cloud/projects/{ticket}/resume"
        self.drop_retry_response = True
        self.assertEqual(self.client.post(path + "?retry_failed=true").status_code, 200)
        self.assertEqual(self.wait(ticket, "failed")["resume"], "poll")
        self.assertEqual(self.client.delete(f"/api/projects/{ticket}").status_code, 409)
        self.assertEqual(self.client.post(path + "?retry_failed=true").status_code, 409)
        self.assertEqual(self.client.post(path).status_code, 200)
        self.wait(ticket, "succeeded")
        calls = [name for name, _ in self.calls]
        self.assertEqual(calls.count("task/submit"), 1)
        self.assertEqual(calls.count("task/resume"), 1)

    def test_resume_download_does_not_resubmit_or_retry_a_completed_task(self):
        ticket = self.quote()["ticket"]
        with patch.object(Client, "download", side_effect=DownloadInterrupted("signed-url")):
            result = self.finish(ticket, "failed")
        self.assertEqual(result["resume"], "download")
        self.assertNotIn("signed-url", result["error"])
        path = f"/api/cloud/projects/{ticket}/resume"
        self.assertEqual(self.client.post(path + "?retry_failed=true").status_code, 409)
        self.assertEqual(self.client.post(path).status_code, 200)
        self.assertNotIn("error", self.wait(ticket, "succeeded"))
        calls = [name for name, _ in self.calls]
        self.assertEqual(calls.count("task/submit"), 1)
        self.assertNotIn("task/resume", calls)

    def test_language_counts_follow_the_session_catalog(self):
        path = "/api/cloud/session"
        preview = {"seed": 30, "lightdubber-api": 83}
        self.assertEqual(self.browser().get(path).json()["target_counts"], preview)
        self.assertEqual(self.client.get(path).json()["target_counts"], {"seed": 2, "lightdubber-api": 2})
        self.assertEqual(self.client.delete(path).json()["target_counts"], preview)

    def test_cpu_has_no_local_queues_or_local_choices(self):
        self.assertEqual(self.client.get("/healthz").json()["total_workers"], 0)
        self.assertFalse(self.client.get("/api/cloud/session").json()["local"])
        self.assertEqual(self.client.get("/api/jobs").status_code, 404)
        for change in ({"dub": "local"}, {"lipsync": "local"}, {"target": "zz"},
                       {"output_type": "audio"}, {"target": "en", "source": "en"}):
            self.assertEqual(self.client.post("/api/cloud/quote", json={**self.body, **change}).status_code, 422)
        self.assertEqual(self.client.get("/samples/config.example.json").status_code, 404)

    def test_language_match_stops_before_cloud_lips_and_reuses_the_local_workflow(self):
        self.enable_local()
        studio = self.app.state.studio
        start = studio.start
        seen = []

        def detect(wid, body, owner):
            workflow = studio.store.get(wid, owner)
            nodes = {node["id"]: node["params"] for node in workflow["graph"]["nodes"]}
            seen.append((wid, nodes["translation"]["target_language"]))
            self.assertTrue(body.check_language)
            rid = start(wid, body, owner)
            folder = studio.store.run_directory(wid, rid)
            (folder / "result.json").write_text(json.dumps({"translation_skipped": True, "nodes": {}}))
            with studio.store.uploads.connection(write=True) as db:
                studio.queue.claim(db, 0, float("inf"))
            studio.queue.finish(rid, "succeeded")
            return rid

        with patch.object(studio, "start", side_effect=detect):
            first = self.finish(self.quote(dub="local")["ticket"])
            self.assertTrue(first["translation_skipped"])
            options = {**self.route, "parent": first["id"], "dub": "local", "target": "ja"}
            quote = self.client.post("/api/cloud/quote", json=options)
            self.assertEqual(quote.status_code, 200, quote.text)
            self.assertEqual(len(seen), 1)
            self.finish(quote.json()["ticket"])
        self.assertEqual(seen, [(first["workflow_id"], "en"), (first["workflow_id"], "ja")])
        self.assertNotIn("task/submit", [name for name, _ in self.calls])

    def test_local_dub_sends_only_the_accepted_cues_to_tbdub(self):
        self.enable_local()
        studio = self.app.state.studio

        def mix(wid, body, owner):
            self.assertEqual(body.target, "mix")
            run = studio.store.enqueue(studio.store.get(wid, owner), body.target)
            folder = studio.store.run_directory(wid, run)
            folder.mkdir(parents=True)
            wav = folder / "mix.wav"
            wav.write_bytes(b"mix")
            (folder / "mix.json").write_text(json.dumps({
                "mixed_audio_path": str(wav), "metadata": {"accepted_replacement_ids": ["s1"]}}))
            (folder / "speech.json").write_text(json.dumps({"utterances": [
                {"id": "s1", "start": 0, "end": 2, "target_text": "Hello"}, {"id": "s2"}]}))
            (folder / "result.json").write_text(json.dumps({"nodes": {
                "mix": {"outputs": {"mix": str(folder / "mix.json")}},
                "tts": {"outputs": {"dialogue": str(folder / "speech.json")}}}}))
            return run

        with patch.object(studio, "start", side_effect=mix), patch.object(studio.queue, "run_status", return_value="succeeded"):
            quote = self.quote(dub="local")
            self.assertEqual(quote["step"], "lipsync")
            result = self.finish(quote["ticket"])
        self.assertEqual(result["stats"], {"translated": 1, "dubbed": 1})
        self.assertEqual(self.submitted["model_cls"], "TBDub")
        self.assertEqual(json.loads(self.submitted["input_subtitles"]["data"])["text"], "Hello")
        self.assertIn("input_audio", self.submitted)
        self.assertNotIn("target_language", self.submitted)

    def test_hosted_dub_supplies_the_local_queue_with_audio_and_subtitles(self):
        self.enable_local()
        store = self.app.state.store
        original = store.job

        def complete(job_id, owner):
            row = original(job_id, owner)
            output = store.output(job_id)
            output.mkdir(parents=True, exist_ok=True)
            (output / "final.mp4").write_bytes(b"local lips")
            (output / "report.json").write_text('{"video_mode":"partially_lip_edited"}')
            self.assertEqual(row["output_mode"], "lipsync")
            self.assertEqual(json.loads(row["options"])["input_subtitles"][0]["text"], "Hello")
            self.assertEqual(store.upload_path(row["audio_upload_id"]).read_bytes(), b"audio")
            return {**row, "status": "succeeded"}

        with patch.object(store, "job", side_effect=complete), patch("web.server.probe_video", return_value=4):
            result = self.finish(self.quote(lipsync="local")["ticket"])
        self.assertEqual(self.submitted["output_type"], "audio")
        self.assertFalse(self.submitted["sync_lips"])
        self.assertEqual(result["video_mode"], "partially_lip_edited")
        self.assertEqual(self.client.get(result["files"]["final.mp4"]).content, b"local lips")

    @patch("web.server.probe_video", return_value=4)
    def test_interrupted_local_lips_resume_without_key_or_cloud_request(self, _):
        self.enable_local()
        store = self.app.state.store
        ticket = self.quote(lipsync="local")["ticket"]
        project = f"/api/cloud/projects/{ticket}"

        def finish_local(status):
            for _ in range(200):
                if job := self.client.get(project).json().get("job_id"):
                    break
                time.sleep(.01)
            self.assertTrue(job)
            if status == "succeeded":
                output = store.output(job)
                output.mkdir(parents=True, exist_ok=True)
                (output / "final.mp4").write_bytes(b"local lips")
                (output / "report.json").write_text('{"video_mode":"lip_edited"}')
            with store.connection(write=True) as db:
                db.execute("UPDATE jobs SET status=? WHERE id=?", (status, job))
            return self.wait(ticket, status)

        self.assertEqual(self.client.post(f"/api/cloud/confirm/{ticket}").status_code, 202)
        interrupted = finish_local("failed")
        self.assertEqual(interrupted["resume"], "local")
        self.assertEqual(interrupted["subtitle_count"], 1)
        with store.connection(write=True) as db:
            db.execute("UPDATE cloud_projects SET status='canceled' WHERE id=?", (ticket,))
        self.client.delete("/api/cloud/session")
        self.calls.clear()
        self.assertEqual(self.client.post(project + "/resume").status_code, 200)
        done = finish_local("succeeded")
        self.assertEqual(done["job_id"], interrupted["job_id"])
        self.assertFalse(self.calls)

    def test_revoked_key_does_not_leave_a_valid_quote(self):
        ticket = self.quote()["ticket"]
        with patch.object(Client, "quote", side_effect=ApiError("billing/quote", 403, self.key)):
            resp = self.client.post("/api/cloud/quote", json=self.body)
        self.assertEqual(resp.status_code, 403)
        self.assertNotIn(self.key, resp.text)
        self.assertFalse(self.client.get("/api/cloud/session").json()["connected"])
        self.assertEqual(self.client.post("/api/cloud/confirm/" + ticket).status_code, 409)

    def test_confirm_is_bound_to_session_and_the_quoted_video(self):
        quote = self.quote()
        self.assertEqual(quote["credits"], 20)
        self.assertNotIn("input_video", self.calls[-1][1])
        self.assertNotIn("task/submit", dict(self.calls))
        stranger = self.browser()
        self.assertFalse(stranger.get("/api/cloud/session").json()["connected"])
        ticket = quote["ticket"]
        self.assertEqual(stranger.post(f"/api/cloud/confirm/{ticket}").status_code, 409)
        job = self.finish(ticket)
        self.assertEqual(self.submitted["model_cls"], "SeedAudioDub")
        self.assertTrue(self.submitted["sync_lips"])
        self.assertEqual(self.client.get(job["files"]["final.mp4"]).text, "video")
        self.assertEqual(stranger.get(job["files"]["final.mp4"]).status_code, 404)
        self.assertEqual(self.client.get(f"/api/cloud/projects/{ticket}/files/receipt.json").status_code, 404)
        self.assertNotIn(self.key, json.dumps(job))
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(self.key.encode(), path.read_bytes())
        self.assertNotIn("task/submit", dict(self.calls[:-2]))
        self.client.delete("/api/cloud/session")
        self.assertFalse(self.client.get("/api/cloud/session").json()["connected"])

    def test_reviewed_seed_submits_one_new_srt_only_after_confirmation(self):
        job = self.finish(self.quote(review=True)["ticket"])
        self.assertEqual(self.submitted["output_type"], "audio")
        self.assertFalse(self.submitted["sync_lips"])
        url = "/api/cloud/projects/" + job["id"] + "/script"
        script = self.client.get(url).json()
        self.assertEqual(script["lines"][0]["text"], "原文")
        revision = {"revision": 1, "lines": ["Good morning"]}
        self.assertEqual(self.client.put(url, json=revision).json(), {"revision": 2})
        self.assertEqual(self.client.put(url, json=revision).status_code, 409)
        self.assertEqual(self.client.get(url).json()["lines"][0]["voiced"], "Hello")
        quote = self.quote(parent=job["id"], upload_id=None, revision=2)
        self.assertNotIn("Good morning", str(self.calls))
        self.assertEqual(sum(k == "task/submit" for k, _ in self.calls), 1)
        revised = self.finish(quote["ticket"])
        self.assertIn("Good morning", self.submitted["dubbing_config"]["custom_subtitle"]["data"])
        self.assertNotIn("subtitles_source.jsonl", self.submitted["include"])
        self.assertEqual(self.client.get(f"/api/cloud/projects/{revised['id']}/script").json()["lines"][0]["text"], "原文")

    def test_new_edits_invalidate_a_pending_quote(self):
        job = self.finish(self.quote(review=True)["ticket"])
        ticket = self.quote(parent=job["id"], upload_id=None, revision=1)["ticket"]
        url = f"/api/cloud/projects/{job['id']}/script"
        self.client.put(url, json={"revision": 1, "lines": ["A new line"]}).raise_for_status()
        self.assertEqual(self.client.post(f"/api/cloud/confirm/{ticket}").status_code, 409)
        self.assertEqual(sum(k == "task/submit" for k, _ in self.calls), 1)

    def test_unedited_review_only_charges_for_lips(self):
        job = self.finish(self.quote(review=True)["ticket"])
        quote = self.quote(parent=job["id"], upload_id=None, revision=1)
        self.assertEqual(quote["step"], "lipsync")
        self.finish(quote["ticket"])
        self.assertEqual(self.submitted["model_cls"], "TBDub")
        self.assertIn("input_audio", self.submitted)
        self.assertIn("input_subtitles", self.submitted)

    def test_audio_only_and_no_source_subtitles_for_hosted_lightdubber(self):
        job = self.finish(self.quote(dub="lightdubber-api", lipsync="off", output_type="audio")["ticket"])
        self.assertNotIn("final.mp4", job["files"])
        self.assertNotIn("subtitles_source.jsonl", self.submitted["include"])
        self.assertFalse(self.submitted["sync_lips"])
        self.assertIn("mixed.wav", job["files"])

    def test_key_change_invalidates_quotes_and_forbidden_key_is_not_echoed(self):
        old = self.quote()
        self.connect()
        self.assertEqual(self.client.post("/api/cloud/confirm/" + old["ticket"]).status_code, 409)
        with patch("web.cloud.discover", side_effect=ApiError("auth", 401, self.key)):
            result = self.client.post("/api/cloud/session", json=self.route, headers={"X-LightX2V-Key": self.key})
            self.assertEqual(result.status_code, 403)
            self.assertNotIn(self.key, result.text)
        with patch.dict(os.environ, LIGHTX2V_API_KEY="another-key"):
            self.assertEqual(Client(api_key=self.key).key, self.key)
            with self.assertRaises(ValueError):
                Client(api_key="")

    def test_price_increase_stops_before_upload(self):
        quote = self.quote()
        with patch.object(Client, "quote", return_value=21):
            job = self.finish(quote["ticket"], "failed")
        self.assertEqual(job["updated_credits"], 21)
        route = f"/api/cloud/projects/{quote['ticket']}/resume"
        self.assertEqual(self.client.post(route).status_code, 409)
        route += "?confirm_submit=true"
        self.assertEqual(self.client.post(route).status_code, 409)
        with patch.object(Client, "quote", return_value=22):
            self.assertEqual(self.client.post(route + "&approved_credits=21").status_code, 200)
            self.assertEqual(self.wait(quote["ticket"], "failed")["updated_credits"], 22)
            for amount in (21, 23):
                self.assertEqual(self.client.post(route + f"&approved_credits={amount}").status_code, 409)
            self.assertNotIn("task/submit", dict(self.calls))
            self.assertEqual(self.client.post(route + "&approved_credits=22").status_code, 200)
            self.assertEqual(self.wait(quote["ticket"], "succeeded")["credits"], 22)
        self.assertEqual([k for k, _ in self.calls].count("task/submit"), 1)

    def test_bad_or_missing_receipt_never_offers_another_submission(self):
        self.failed = True
        ticket = self.quote()["ticket"]
        self.finish(ticket, "failed")
        path = f"/api/cloud/projects/{ticket}"
        with patch.object(Client, "quote", return_value=21):
            self.client.post(path + "/resume?retry_failed=true").raise_for_status()
            self.assertEqual(self.wait(ticket, "failed")["updated_credits"], 21)
        receipt = self.root / "cloud" / ticket / "receipt.json"
        self.calls.clear()
        for content in ("{", "{}", "null", '{"digest":"x","task_id":"job","status":[]}', None):
            if content is None:
                receipt.unlink()
            else:
                receipt.write_text(content)
            entry = self.client.get(path).json()
            self.assertIsNone(entry["resume"])
            self.assertNotIn("updated_credits", entry)
            self.assertIn("回执", entry["error"])
            self.assertEqual(self.client.delete(f"/api/projects/{ticket}").status_code, 409)
            self.assertEqual(self.client.post(path + "/resume?confirm_submit=true").status_code, 409)
        self.assertFalse(self.calls)

    def test_lost_submit_response_polls_by_request_id(self):
        ticket = self.quote()["ticket"]
        self.drop_response = True
        self.assertEqual(self.finish(ticket, "failed")["resume"], "poll")
        self.calls.clear()
        self.assertEqual(self.client.post(f"/api/cloud/projects/{ticket}/resume").status_code, 200)
        self.wait(ticket, "succeeded")
        self.assertTrue(self.calls)
        self.assertEqual({k for k, _ in self.calls}, {"task/query"})
