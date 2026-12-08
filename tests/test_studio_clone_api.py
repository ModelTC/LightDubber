"""Regression for the Studio clone API contract in Japanese dubbing."""

import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from stages.speech.model import LightX2VSpeechModel


class StudioCloneTests(unittest.TestCase):
    def test_studio_retry_uses_original_speaker_reference_and_skips_delivered_lines(self):
        with tempfile.TemporaryDirectory() as temporary:
            job = Path(temporary) / "jobs" / "fixture"
            job.mkdir(parents=True)
            (job / ".studio-speech").write_text("fixture-grant")
            request = job / "speech.json"
            lines = []
            for index, speaker in enumerate(("a", "b", "a")):
                reference = job / f"{speaker}.wav"
                sf.write(reference, np.full(800, 0.1 if speaker == "a" else 0.2), 8000)
                lines.append({"reference": str(reference), "reference_text": speaker,
                              "text": "こんにちは", "path": str(job / f"line{index}.wav")})
            request.write_text(json.dumps({"language": "ja", "studio_speech": True, "rows": lines,
                                           "voice_clone_cache_dir": str(job / "output" / "voices")}))
            config = SimpleNamespace(tts_model="fish_s2", tts_url="https://studio.example.test",
                                     tts_api_key_env="TEST_TTS_KEY")
            received = []

            def respond(send, url, operation, **kwargs):
                self.assertTrue(url.endswith("/internal/dubbing/speech"))
                self.assertEqual(kwargs["headers"]["X-Studio-Dub-Grant"], "fixture-grant")
                self.assertEqual(kwargs["data"]["language"], "ja-JP")
                name, data, _ = kwargs["files"]["file"]
                received.append((name, data))
                return SimpleNamespace(content=data)

            with patch.dict(os.environ, {"TEST_TTS_KEY": "test"}), patch("runtime.clients.request_api", side_effect=respond):
                LightX2VSpeechModel(config).generate(request)
                Path(lines[1]["path"]).unlink()
                LightX2VSpeechModel(config).generate(request)
            self.assertEqual([name for name, _ in received], ["a.wav", "b.wav", "a.wav", "b.wav"])
            self.assertEqual(received[0], received[2])
            self.assertEqual(received[1], received[3])
            self.assertNotEqual(received[0][1], received[1][1])

    def test_missing_studio_grant_cannot_create_personal_clone(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            request = root / "speech.json"
            request.write_text(json.dumps({"language": "ja", "source_language": "zh",
                                           "studio_speech": True, "voice_clone_cache_dir": str(root / "voices"),
                                           "rows": [{"path": str(root / "out.wav")}]}))
            model = LightX2VSpeechModel(SimpleNamespace(tts_model="fish_s2", tts_url="https://studio.example.test",
                                                       tts_api_key_env="TEST_TTS_KEY"))
            with patch("stages.speech.model.LightX2VSpeechSynthesizer") as client:
                with self.assertRaisesRegex(RuntimeError, "authorization is unavailable"):
                    model.generate(request)
                client.assert_not_called()

    def test_two_speakers_reuse_studio_clones_and_send_japanese_locale(self):
        audio = io.BytesIO()
        sf.write(audio, np.zeros(8000), 8000, format="WAV", subtype="PCM_16")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            references = [root / "a.wav", root / "b.wav"]
            for index, reference in enumerate(references, start=1):
                sf.write(reference, np.full(8000, index / 10.0), 8000)
            rows = [
                {"path": str(root / f"line{i}.wav"), "reference": str(references[speaker]),
                 "reference_text": f"角色 {speaker}", "reference_language": "zh", "text": "こんにちは"}
                for i, speaker in enumerate((0, 1, 0))
            ]
            request = root / "request.json"
            request.write_text(json.dumps({"language": "ja", "source_language": "zh", "rows": rows,
                                           "voice_clone_cache_dir": str(root / "voices")}))
            model = LightX2VSpeechModel(SimpleNamespace(tts_model="fish_s2", tts_url="https://studio.example.test",
                                                       tts_api_key_env="TEST_TTS_KEY"))
            receipts = []

            def respond(send, url, operation, **kwargs):
                receipts.append(kwargs)
                if url.endswith("/clone"):
                    speaker = "a" if kwargs["files"]["file"][0] == "a.wav" else "b"
                    return SimpleNamespace(json=lambda: {"speaker_id": speaker, "provider": "fish_s2"})
                return SimpleNamespace(content=audio.getvalue())

            with patch.dict(os.environ, {"TEST_TTS_KEY": "test"}), \
                    patch("runtime.clients.request_api", side_effect=respond):
                model.generate(request)
                for row in rows:
                    Path(row["path"]).unlink()
                model.generate(request)
            clones = [receipt for receipt in receipts if "files" in receipt]
            self.assertEqual(len(clones), 2)
            self.assertTrue(all("provider" not in clone["data"] for clone in clones))
            self.assertEqual(len({clone["headers"]["Idempotency-Key"] for clone in clones}), 2)
            synthesis = [receipt["json"] for receipt in receipts if "json" in receipt]
            self.assertEqual([body["speaker_id"] for body in synthesis], ["a", "b", "a"] * 2)
            self.assertEqual({body["language"] for body in synthesis}, {"ja-JP"})
