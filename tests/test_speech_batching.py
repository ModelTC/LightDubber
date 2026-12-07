import unittest
from threading import Event
from unittest.mock import Mock, patch

import numpy as np

from stages.speech.run import parallel_translation, retimed_dialogue


class SpeechBatchingTests(unittest.TestCase):
    def test_translation_refills_free_slot_while_preserving_input_order(self):
        third_started = Event()

        def translate(index):
            if index == 0:
                self.assertTrue(third_started.wait(timeout=5))
            elif index == 2:
                third_started.set()
            return index

        self.assertEqual(parallel_translation(translate, list(range(4)), None, workers=2), list(range(4)))

    def test_bad_alignment_preserves_other_rows_and_skips_original_audio(self):
        rows = [dict(id=str(i), target_text=str(i), status="translated", clause_anchors=[i]) for i in range(5)]
        rows[0]["status"] = "preserve_original"
        waveform = np.zeros((480, 2), dtype=np.float32)
        aligner = Mock()

        def align(audio, text, language):
            self.assertEqual((len(audio), language), (160, "en"))
            if text == "2":
                raise ValueError("invalid clip")
            return [text]

        aligner.align.side_effect = align
        aligner.align_batch.side_effect = lambda requests: [align(*request) for request in requests]
        with patch("stages.speech.run.align_record", side_effect=lambda row, *args, **kw: (row, waveform)), \
             patch("stages.speech.run.place_clause_pauses", side_effect=lambda row, audio, out, words:
                   ({**row, "words": words}, audio)):
            fitted = list(retimed_dialogue(rows, None, aligner, "en", []))
        self.assertEqual([record["id"] for record, _, _ in fitted], list("01234"))
        self.assertEqual([row.get("words") for _, row, _ in fitted], [None, ["1"], None, ["3"], ["4"]])
        self.assertEqual([len(call.args[0]) for call in aligner.align_batch.call_args_list], [3, 1])
