import unittest

from scripts.replay_seed import align


class SeedReplayTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(id="a", person_id="p", speaker_id="s", start=1.1, end=2.9),
            dict(id="b", person_id=None, speaker_id="t", start=3.2, end=4),
        ]
        self.cues = [dict(start=1, end=2, text="你好"), dict(start=2, end=3, text="。"),
                     dict(start=3, end=4, text="嗯")]

    def test_preserves_ids_and_offscreen_audio(self):
        a, b = align(self.rows, self.cues)
        self.assertEqual((a["id"], a["speaker_id"], a["person_id"]), ("a", "s", "p"))
        self.assertEqual((a["start"], a["end"], a["target_text"]), (1, 3, "你好。"))
        self.assertFalse(a["audio_only"])
        self.assertTrue(b["audio_only"])
        self.assertEqual(self.rows[0]["start"], 1.1)

    def test_rejects_cross_speaker_cue(self):
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            align(self.rows, [dict(start=1, end=4, text="你好")])

    def test_rejects_missing_or_overlapping_cues(self):
        with self.assertRaisesRegex(ValueError, "Missing"):
            align(self.rows, self.cues[:2])
        with self.assertRaisesRegex(ValueError, "overlapping"):
            align(self.rows, self.cues + self.cues)
