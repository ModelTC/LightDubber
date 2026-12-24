"""Regression for the LightX2V clone API contract in Japanese dubbing."""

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

from stages.speech import run as speech
from stages.speech.model import LightX2VSpeechModel


class VoiceReferenceTests(unittest.TestCase):
    def test_cloud_reference_crops_audio_and_text_at_same_word_boundary(self):
        for words, transcript, expected in [
            (["你好，", "今天", "出发。"], "你好，今天出发。", "你好，今天"),
            (["Hello,", " world", " again."], "Hello, world again.", "Hello, world"),
            (["Hello", "world", "again"], "Hello world again", "Hello world"),
        ]:
            with self.subTest(transcript=transcript):
                reference = self.build_reference(words, transcript)
                self.assertEqual(reference["text"], expected)
                self.assertEqual(reference["duration"], 9.5)
                self.assertEqual(reference["source_intervals"][0]["end"], 10.5)

    def test_cloud_reference_uses_another_complete_clip_when_timing_is_estimated(self):
        usable = {"id": "short", "start": 14, "end": 20, "text": "完整的一句。"}
        reference = self.build_reference(["你好", "今天", "出发"], "你好今天出发",
                                         alternate=usable, alignment_method="diarization_estimate")
        self.assertEqual(reference["text"], usable["text"])
        self.assertEqual(reference["source_intervals"], [{"id": "short", "start": 14, "end": 20}])

    def test_cloud_reference_skips_audio_without_a_matching_transcript(self):
        reference = self.build_reference(["你好", "今天", "出发"], "你好今天出发",
                                         alignment_method="diarization_estimate")
        self.assertIsNone(reference)

    def build_reference(self, words, transcript, *, alternate=None, **word_metadata):
        record = {"id": "turn", "speaker_id": "speaker", "speaker_ids": ["speaker"], "person_id": None,
                  "status": "pending", "start": 1, "end": 12, "text": transcript,
                  "words": [dict(text=text, start=start, end=end, **word_metadata)
                            for text, (start, end) in zip(words, [(1, 5), (5, 10.5), (10.6, 12)])]}
        records = [record, {**record, **alternate, "words": []}] if alternate else [record]
        rate = 16000
        with tempfile.TemporaryDirectory() as directory:
            references = speech.voice_references(records, np.full(20 * rate, .1), rate, Path(directory),
                                                 cloud_clone=True)
            result = references.get("speaker")
            if result is not None:
                self.assertEqual(sf.info(result["path"]).frames, round(result["duration"] * rate))
            return result


class LightX2VCloneTests(unittest.TestCase):
    def test_two_speakers_reuse_cloud_clones_and_send_japanese_locale(self):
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
