import tempfile
import unittest
from pathlib import Path
import numpy as np
import soundfile as sf
from stages.speech.subtitles import align_target_subtitles, absolute_words
from stages.postprocess.subtitles import write_subtitles


class FakeAligner:
    def align_batch(self, requests):
        assert all(len(audio) == 16000 for audio, _, _ in requests)
        return [[{"word": "Hello", "start": .1, "end": .35},
                 {"word": "world", "start": .6, "end": .9}] for _ in requests]


class TargetSubtitleTests(unittest.TestCase):
    def test_final_wav_alignment_uses_absolute_final_placement(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "final.wav"
            sf.write(path, np.zeros((48000, 2)), 48000)
            rows = [{"status": "translated", "start": 3.25, "target_text": "Hello world",
                     "tts_aligned_path": str(path)}]
            align_target_subtitles(rows, FakeAligner(), "en")
            self.assertEqual(rows[0]["target_words"], [
                {"text": "Hello", "start": 3.35, "end": 3.6},
                {"text": "world", "start": 3.85, "end": 4.15}])
            result = write_subtitles(Path(directory) / "captions.srt",
                [(3.25, 4.25, "Hello world", rows[0]["target_words"])])
            self.assertEqual(result["segments"][0]["words"], rows[0]["target_words"])
            self.assertEqual(rows[0]["target_word_alignment"]["audio"], "final_retimed_speech")

    def test_unavailable_alignment_does_not_reuse_source_words(self):
        row = {"status": "translated", "start": 2, "target_text": "Hello",
               "words": [{"text": "原文", "start": 1, "end": 2}],
               "target_words": [{"text": "stale", "start": 0, "end": 1}]}
        align_target_subtitles([row], None, "en")
        self.assertNotIn("target_words", row)
        self.assertEqual(row["target_word_alignment"]["status"], "unavailable")

    def test_invalid_timestamps_are_not_exported_as_word_alignment(self):
        for words in [[{"word": "wrong", "start": 0, "end": 9}],
                      [{"word": "wrong", "start": float("nan"), "end": 1}],
                      [{"word": "one", "start": 0, "end": .6},
                       {"word": "two", "start": .4, "end": .9}]]:
            with self.subTest(words=words), self.assertRaises(ValueError):
                absolute_words(words, 0, 1)

    def test_existing_plain_srt_cues_still_work(self):
        with tempfile.TemporaryDirectory() as directory:
            track = write_subtitles(Path(directory) / "captions.srt", [(0, 1, "原文")])
            self.assertEqual(track["segments"], [{"start": 0, "end": 1, "text": "原文"}])

if __name__ == "__main__":
    unittest.main()
