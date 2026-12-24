import unittest

from stages.speech.seed import bind_cues


class SeedBindingTest(unittest.TestCase):
    def test_split_and_offscreen(self):
        rows = [dict(start=0, end=2, person_id="p1", human_speech=True),
                dict(start=2, end=3, person_id=None, human_speech=True)]
        a, b = bind_cues(rows, [dict(start=i, end=i+1, text=str(i)) for i in range(3)], 3)
        self.assertEqual((a["person_id"], a["target_text"], a["audio_only"]), ("p1", "01", False))
        self.assertTrue(b["audio_only"])

    def test_shared_cue_cannot_drive_two_faces(self):
        rows = [dict(start=0, end=2, person_id=p, human_speech=True) for p in ("a", "b")]
        result = bind_cues(rows, [dict(start=.5, end=1, text="Hello")], 2)
        self.assertTrue(all(row["status"] == "unmatched" for row in result))
