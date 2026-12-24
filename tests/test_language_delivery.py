import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from runtime.config import DEFAULT_CONFIG
from runtime.languages import DUBBING_LANGUAGES, SOURCE_LANGUAGES, target_languages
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
                request = {"request_id": "studio-test-1", "sync_lips": False, "upload_id": upload, "target_language": "en", "source_language": "yue"}
                for unsupported in ("nl", "yue"):
                    self.assertEqual(client.post("/api/jobs", json={**request, "target_language": unsupported}).status_code, 422)
                self.assertEqual(client.post("/api/jobs", json={**request, "output_mode": "subtitles"}).status_code, 422)
                with patch("web.server.probe_video", return_value=1.0):
                    response = client.post("/api/jobs", json=request)
                self.assertEqual(response.status_code, 201, response.text)
                replay = client.post("/api/jobs", json=request)
                self.assertEqual(replay.status_code, 201, replay.text)
                self.assertEqual(replay.json()["id"], response.json()["id"])
                self.assertFalse(replay.json()["sync_lips"])
                self.assertEqual(client.post("/api/jobs", json={**request, "sync_lips": True}).status_code, 409)
                job = client.get(f"/api/jobs/{response.json()['id']}").json()
                self.assertEqual((job["source_language"], job["target_language"], job["output_mode"]), ("yue", "en", "dubbing"))
                self.assertEqual(app.state.worker.claim(0)["output_mode"], "dubbing")

    def test_target_languages_follow_configured_tts_backend(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = json.loads(DEFAULT_CONFIG.read_text())
            config.pop("tts_model", None)
            for backend, expected in (("lightx2v", 83), ("openai_compatible", 10), ("qwen3tts", 10)):
                with self.subTest(backend=backend):
                    cfg = root / f"{backend}.json"
                    cfg.write_text(json.dumps({**config, "tts_backend": backend, "tts_url": "http://localhost"}))
                    settings = Settings(data_dir=root / backend, config=cfg, min_free_bytes=0)
                    profile = {"id": "modern", "models": [], "available": True}
                    with patch("web.server.service_profile", return_value=profile):
                        app = create_app(settings, start_worker=False)
                    with TestClient(app) as client:
                        info = client.get("/api/bootstrap").json()
                        options = {item["code"] for item in info["target_languages"]["dubbing"]}
                        self.assertEqual(options, set(target_languages(backend)))
                        self.assertEqual(len(options), expected)
                        self.assertEqual("ar" in options, backend == "lightx2v")
                        client.headers["X-CSRF-Token"] = info["csrf_token"]
                        upload = client.post("/api/uploads", json={"filename": "sample.mp4", "size": 3}).json()["upload_id"]
                        client.put(f"/api/uploads/{upload}", headers={"Upload-Offset": "0"}, content=b"abc").raise_for_status()
                        with patch("web.server.probe_video", return_value=1.0):
                            response = client.post("/api/jobs", json={"upload_id": upload, "target_language": "ar"})
                        self.assertEqual(response.status_code, 201 if backend == "lightx2v" else 422, response.text)

    def test_worker_rejects_retired_mode_on_queued_jobs(self):
        args = SimpleNamespace(config=DEFAULT_CONFIG, target_language="en", output_mode="subtitles")
        with self.assertRaisesRegex(ValueError, "output mode"):
            configure(args, resident=True)

    def test_cantonese_han_text_preserves_detected_language(self):
        self.assertEqual(detected_language("Cantonese"), "yue")
        self.assertEqual(transcript_language("夜晚最後一班火車九點開。請喺車站等我。", "yue"), "yue")
