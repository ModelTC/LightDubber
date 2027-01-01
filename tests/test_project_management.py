import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from runtime.config import DEFAULT_CONFIG
from scripts.projects import project_path, remember_job
from web.server import create_app
from web.store import Settings


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = Settings(data_dir=self.root, config=DEFAULT_CONFIG, jobs_per_gpu=1, min_free_bytes=0)
        with patch("web.server.service_profile", return_value={"id": "modern", "models": [], "available": True}):
            self.app = create_app(self.settings, start_worker=False)
        self.store = self.app.state.store
        self.cli, self.guest, self.other = (self.session() for _ in range(3))
        self.uid = self.upload(self.cli)
        with patch("web.server.probe_video", return_value=5):
            self.job = self.cli.post("/api/jobs", json={"upload_id": self.uid, "target_language": "en"}).json()["id"]
        self.path = "/api/jobs/" + self.job
        self.code = self.path + "/import-code"

    def session(self):
        client = TestClient(self.app)
        self.addCleanup(client.close)
        client.headers["X-CSRF-Token"] = client.get("/api/bootstrap").json()["csrf_token"]
        return client

    def upload(self, client):
        uid = client.post("/api/uploads", json={"filename": "clip.mp4", "size": 4}).json()["upload_id"]
        client.put(f"/api/uploads/{uid}", content=b"test", headers={"Upload-Offset": "0"}).raise_for_status()
        return uid

    def test_workbenches_keep_separate_sessions_and_accept_legacy_receipts(self):
        # Simulate one browser sharing its cookie jar across two forwarded ports.
        legacy = self.cli.cookies.get(self.store.cookie)
        self.cli.cookies.clear()
        self.cli.cookies.set("dub_session", legacy, domain="testserver.local")
        self.assertEqual(self.cli.get(self.path).status_code, 200)
        self.cli.get("/api/bootstrap").raise_for_status()
        self.assertEqual(self.cli.cookies[self.store.cookie], legacy)
        other = Settings(data_dir=self.root / "second", config=DEFAULT_CONFIG, min_free_bytes=0)
        with patch("web.server.service_profile", return_value={"id": "modern", "models": [], "available": True}):
            second = create_app(other, start_worker=False)
        with TestClient(second) as browser:
            browser.cookies.update(self.cli.cookies)
            browser.get("/api/bootstrap").raise_for_status()
            self.assertEqual(browser.get(self.path).status_code, 404)
            self.cli.cookies.update(browser.cookies)
        self.assertEqual(self.cli.get(self.path).status_code, 200)
        self.assertEqual(self.cli.post(self.path + "/cancel").status_code, 200)

    def test_single_use_owner_and_restart(self):
        self.assertEqual(self.guest.post(self.code).status_code, 404)
        self.assertEqual(self.cli.post(self.code).status_code, 409)
        self.assertEqual(self.cli.post(self.path + "/cancel").status_code, 200)
        old = self.cli.post(self.code).json()
        ticket = self.cli.post(self.code).json()
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT token FROM import_codes").fetchone()[0],
                             hashlib.sha256(ticket["code"].encode()).hexdigest())
        self.assertEqual(self.guest.post("/api/imports", json=old).status_code, 404)
        self.assertEqual(self.guest.post("/api/imports", json=ticket, headers={"X-CSRF-Token": "x"}).status_code, 403)
        self.assertEqual(self.guest.post("/api/imports", json=ticket).json()["id"], self.job)
        for client in (self.cli, self.other):
            self.assertEqual(client.post("/api/imports", json=ticket).status_code, 404)
            self.assertEqual(client.get(self.path + "/source").status_code, 404)
            self.assertEqual(client.get(f"/api/uploads/{self.uid}").status_code, 404)
            self.assertEqual(client.post(self.path + "/continue").status_code, 404)
        self.assertEqual(self.guest.get(self.path + "/source").content, b"test")
        self.assertTrue(self.guest.get(self.path).json()["can_resume"])
        with patch("web.server.service_profile", return_value={"id": "modern", "models": [], "available": True}):
            with TestClient(create_app(self.settings, start_worker=False)) as revived:
                revived.cookies.update(self.guest.cookies)
                revived.headers["X-CSRF-Token"] = self.guest.headers["X-CSRF-Token"]
                self.assertEqual(revived.post(self.path + "/continue").json()["status"], "queued")

    def test_expiration_and_session_isolation(self):
        self.cli.post(self.path + "/cancel")
        ticket = self.cli.post(self.code).json()
        with self.store.connection(write=True) as db:
            db.execute("UPDATE import_codes SET expires=0")
        self.assertEqual(self.guest.post("/api/imports", json=ticket).status_code, 404)
        for payload in ({"path": "/etc/hosts"}, {"code": "../x"}, {**ticket, "owner": "other"}):
            self.assertEqual(self.guest.post("/api/imports", json=payload).status_code, 422)
        graph = self.cli.get("/api/studio/catalog").json()["template"]
        self.cli.put("/api/studio/workflows", json={"graph": graph}).raise_for_status()
        self.assertEqual(self.cli.post(self.code).status_code, 409)

    def test_upload_only_archive_and_remove(self):
        uid = self.upload(self.guest)
        url = "/api/imports/video"
        body = {"upload_id": uid}
        self.assertEqual(self.other.post(url, json=body).status_code, 404)
        with patch("web.projects.probe_video", return_value=4):
            job = self.guest.post(url, json=body).json()["id"]
            self.assertEqual(self.guest.post(url, json=body).status_code, 409)
        row = self.guest.get("/api/jobs/" + job).json()
        self.assertFalse(row["can_review"])
        self.assertEqual(self.guest.get(row["files"]["video"]).content, b"test")
        self.assertEqual(self.other.get(row["files"]["video"]).status_code, 404)
        self.assertEqual(self.other.delete("/api/projects/" + job).status_code, 404)
        self.assertEqual(self.guest.get("/api/projects/storage").json()["projects"][0]["bytes"], 4)
        self.assertEqual(self.guest.delete("/api/projects/" + job).status_code, 200)
        self.assertFalse(self.store.upload_path(uid).exists())
        self.assertTrue(self.store.upload_path(self.uid).exists())

    def test_cleanup_protects_active_and_shared_inputs(self):
        path = "/api/projects/" + self.job
        self.assertEqual(self.cli.delete(path).status_code, 409)
        self.cli.post(self.path + "/cancel")
        url = "/api/studio/workflows"
        graph = self.cli.get("/api/studio/catalog").json()["template"]
        next(n for n in graph["nodes"] if n["id"] == "source")["params"]["upload_id"] = self.uid
        wid = self.cli.put(url, json={"graph": graph}).json()["id"]
        self.assertEqual(self.other.get(url + "/" + wid + "/versions").status_code, 404)
        folder = self.store.output(self.job)
        folder.mkdir(parents=True)
        outside = self.root / "keep"
        outside.write_text("keep")
        (folder / "link").symlink_to(outside)
        self.assertEqual(self.cli.delete(path).status_code, 200)
        self.assertEqual(outside.read_text(), "keep")
        self.assertFalse(folder.exists())
        self.assertTrue(self.store.upload_path(self.uid).exists())
        self.assertEqual(self.cli.delete("/api/projects/" + wid).status_code, 200)
        self.assertFalse(self.store.upload_path(self.uid).exists())

    def test_private_receipt_stays_outside_output(self):
        with patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "state")):
            out = self.root / "local.mp4"
            data = {"job_id": self.job, "cookie": "secret", "csrf": "token", "result": "not needed"}
            receipt = self.root / "receipt.json"
            receipt.write_text(json.dumps(data))
            remember_job(receipt, out, 18320)
            path = project_path(out, 18320)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertNotIn("result", json.loads(path.read_text()))
            result = subprocess.run(["./lightdubber", "import", str(out.with_name("unknown.mp4"))],
                                    capture_output=True, text=True)
            self.assertIn("No local job receipt", result.stderr)
            self.assertNotIn("secret", result.stderr)
