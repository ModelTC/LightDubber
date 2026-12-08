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
