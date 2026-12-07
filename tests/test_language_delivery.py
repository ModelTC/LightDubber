import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from runtime.config import DEFAULT_CONFIG
from runtime.languages import DUBBING_LANGUAGES, SOURCE_LANGUAGES
from runtime.pipeline import configure
from stages.recognition.utils import detected_language, transcript_language
from web.server import create_app
from web.store import Settings


class LanguageDeliveryTests(unittest.TestCase):
    def test_language_capabilities_and_submission(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(data_dir=Path(directory), config=DEFAULT_CONFIG, min_free_bytes=0)
            profile = {"id": "modern", "models": [], "available": True}
            with patch("web.server.service_profile", return_value=profile):
                app = create_app(settings, start_worker=False)
            with TestClient(app) as client:
                info = client.get("/api/bootstrap").json()
                client.headers["X-CSRF-Token"] = info["csrf_token"]
                self.assertEqual({v["code"] for v in info["languages"]}, set(DUBBING_LANGUAGES))
                self.assertEqual({v["code"] for v in info["source_languages"]}, set(SOURCE_LANGUAGES))
                self.assertEqual(info["target_languages"], {"dubbing": info["languages"]})
                self.assertEqual(len(info["languages"]), 10)
                self.assertEqual(len(info["source_languages"]), 11)
                upload = client.post("/api/uploads", json={"filename": "source.mp4", "size": 3}).json()["upload_id"]
                client.put(f"/api/uploads/{upload}", headers={"Upload-Offset": "0"}, content=b"abc").raise_for_status()
                request = {"upload_id": upload, "target_language": "en", "source_language": "yue"}
                for unsupported in ("nl", "yue"):
                    self.assertEqual(client.post("/api/jobs", json={**request, "target_language": unsupported}).status_code, 422)
                self.assertEqual(client.post("/api/jobs", json={**request, "output_mode": "subtitles"}).status_code, 422)
                with patch("web.server.probe_video", return_value=1.0):
                    response = client.post("/api/jobs", json=request)
                self.assertEqual(response.status_code, 201, response.text)
                job = client.get(f"/api/jobs/{response.json()['id']}").json()
                self.assertEqual((job["source_language"], job["target_language"], job["output_mode"]), ("yue", "en", "dubbing"))
                self.assertEqual(app.state.worker.claim(0)["output_mode"], "dubbing")

    def test_worker_rejects_retired_mode_on_queued_jobs(self):
        args = SimpleNamespace(config=DEFAULT_CONFIG, target_language="en", output_mode="subtitles")
        with self.assertRaisesRegex(ValueError, "output mode"):
            configure(args, resident=True)

    def test_cantonese_han_text_preserves_detected_language(self):
        self.assertEqual(detected_language("Cantonese"), "yue")
        self.assertEqual(transcript_language("夜晚最後一班火車九點開。請喺車站等我。", "yue"), "yue")
