"""Source timing repairs require acoustic, text and stable word-anchor evidence."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from stages.recognition.boundaries import SOURCE_TIMING_POLICY, edge_candidates, refine_dialogue_boundaries, shares_dialogue_text
from stages.recognition.utils import SAMPLE_RATE
from stages.speech.run import speaking_windows
from stages.speech.source_timing import refine_source_intervals
from runtime.pipeline import Pipeline
from stages.speech.timing import placement
from test_multilingual_asr_boundaries import PHRASES


RATE = 48000


def fixture():
    speech = np.zeros(4 * RATE, dtype=np.float32)
    for start, end in ((1., 1.4), (2.4, 3.2)):
        t = np.arange(round((end - start) * RATE)) / RATE
        speech[round(start * RATE):round(start * RATE) + len(t)] = .08 * np.sin(2 * np.pi * 220 * t)
    # The mock recognizer can read the absolute times of its requested crop.
    source = np.arange(4 * SAMPLE_RATE, dtype=np.float64) / SAMPLE_RATE
    words = [{"text": text, "start": start, "end": end} for text, start, end in
             (("What ", 1., 2.64), ("did ", 2.64, 2.8), ("you ", 2.8, 2.96), ("say?", 2.96, 3.2))]
    row = dict(id="a", start=1., end=3.2, text="What did you say?", words=words,
               source_language="en", speaker_id="unknown_a", speaker_ids=["unknown_a"],
               person_id=None, human_speech=True, requires_translation=True)
    row["source_parts"] = [deepcopy(row)]
    return dict(fps=25, frames=100, tracks=[], utterances=[row]), speech, source


class SourceBoundaryTests(unittest.TestCase):
    def run_fixture(self, *, prefix="Oh.", unstable=False, mismatch=False, transform=None):
        plan, speech, source = fixture()
        if transform:
            transform(plan, speech)
        original = deepcopy(plan)
        row = plan["utterances"][0]

        def recognize(clip, language):
            return {"transcription": prefix if clip[-1] < 2.4 else ("Different." if mismatch else row["text"])}

        def align(clip, text, language):
            offset = float(clip[0])
            return [{"word": w["text"], "start": max(0., w["start"] - offset),
                     "end": w["end"] - offset + (.4 if unstable else 0.)} for w in row["words"]]

        recognize, align = Mock(side_effect=recognize), Mock(side_effect=align)
        result = refine_dialogue_boundaries(plan, speech, source, RATE, recognize, align)
        self.assertEqual(plan, original)
        return result, recognize, align, speech

    def test_reaction_then_dialogue_corrects_only_outer_word_edge_without_face(self):
        result, recognize, align, speech = self.run_fixture()
        row = result["utterances"][0]
        self.assertAlmostEqual(row["start"], 2.32)
        self.assertEqual(row["end"], 3.2)
        self.assertEqual(row["words"][0]["end"], 2.64)
        self.assertEqual(row["words"][1:], fixture()[0]["utterances"][0]["words"][1:])
        self.assertEqual(row["source_parts"][0]["start"], row["start"])
        self.assertEqual(row["raw_source_interval"], {"start": 1., "end": 3.2})
        self.assertEqual(row["source_timing_verification"]["checks"][0]["status"], "applied")
        self.assertEqual(row["source_timing_verification"]["policy"], SOURCE_TIMING_POLICY)
        self.assertEqual((recognize.call_count, align.call_count), (3, 2))
        windows = speaking_windows(result, speech, RATE)
        self.assertEqual(windows[0]["start"], row["start"])
        self.assertEqual(placement({**windows[0], "tts_duration": .8})[0], row["start"])
        self.assertTrue(windows[0]["audio_only"])
        self.assertIsNone(windows[0]["person_id"])

    def test_later_visual_refinement_cannot_undo_verified_audio_edge(self):
        result, _, _, speech = self.run_fixture()
        row = result["utterances"][0]
        row["person_id"] = "face"
        result["tracks"] = [dict(id="track", person_id="face", frames=list(range(100)), asd_scores=[1.] * 100)]
        activity = (40, 85, np.zeros(100, dtype=bool), 2, None,
                    np.zeros(100, dtype=bool), np.zeros(100, dtype=bool))
        with (patch("stages.speech.source_timing.uncertain_edge", return_value=False),
              patch("stages.speech.source_timing.source_turn_activity", return_value=activity),
              patch("stages.speech.source_timing.supports_voice_reference", return_value=False)):
            refined = refine_source_intervals(result, speech, RATE)[0]
        self.assertAlmostEqual(refined["start"], 2.32)
        self.assertAlmostEqual(refined["end"], 3.4)
        self.assertEqual(refined["raw_source_interval"], {"start": 1., "end": 3.2})

    def test_true_long_syllable_before_pause_is_retained(self):
        result, _, align, _ = self.run_fixture(prefix="What")
        self.assertEqual(result["utterances"][0]["start"], 1.)
        self.assertEqual(result["utterances"][0]["source_timing_verification"]["checks"][0]["reason"],
                         "discarded_audio_contains_dialogue")
        align.assert_not_called()

    def test_japanese_readings_and_cjk_partial_words_are_not_discarded(self):
        self.assertTrue(shares_dialogue_text("滝くんがいる。", "タキ", "ja"))
        self.assertTrue(shares_dialogue_text("我今天会回家。", "我", "zh"))
        self.assertFalse(shares_dialogue_text("我今天会回家。", "啊。", "zh"))

    def test_global_source_language_is_used_for_older_plans(self):
        plan, speech, source = fixture()
        row = plan["utterances"][0]
        row.pop("source_language")
        languages = []
        def recognize(clip, language):
            languages.append(language)
            return {"transcription": "Other."}
        refine_dialogue_boundaries(plan, speech, source, RATE, recognize, Mock(), source_language="en")
        self.assertEqual(languages, ["en", "en"])
        languages.clear()
        result = refine_dialogue_boundaries(plan, speech, source, RATE, recognize, Mock())
        self.assertEqual(languages, [])
        self.assertEqual(result["utterances"][0]["source_timing_verification"]["checks"][0]["reason"], "unknown_source_language")

    def test_repeated_complete_phrase_is_not_relocated(self):
        result, _, _, _ = self.run_fixture(prefix="What did you say?")
        self.assertEqual(result["utterances"][0]["start"], 1.)

    def test_unrecognized_audible_prefix_is_not_discarded(self):
        result, _, _, _ = self.run_fixture(prefix="")
        check = result["utterances"][0]["source_timing_verification"]["checks"][0]
        self.assertEqual(check["reason"], "unrecognized_audible_prefix_or_suffix")
        self.assertEqual(check["status"], "unresolved")

    def test_verified_leading_silence_can_be_removed(self):
        def silence(plan, speech):
            speech[RATE:round(1.4 * RATE)] = 0
        result, _, _, _ = self.run_fixture(prefix="", transform=silence)
        self.assertAlmostEqual(result["utterances"][0]["start"], 2.32)

    def test_low_voice_leading_word_is_protected_by_text(self):
        def quiet(plan, speech):
            speech[RATE:round(1.4 * RATE)] *= .0001
        result, _, _, _ = self.run_fixture(prefix="What", transform=quiet)
        self.assertEqual(result["utterances"][0]["start"], 1.)

    def test_cropped_transcript_must_be_complete(self):
        result, _, align, _ = self.run_fixture(mismatch=True)
        self.assertEqual(result["utterances"][0]["start"], 1.)
        align.assert_not_called()

    def test_unstable_anchor_keeps_original_time(self):
        result, _, _, _ = self.run_fixture(unstable=True)
        self.assertEqual(result["utterances"][0]["start"], 1.)

    def test_manual_timing_nonhuman_and_same_language_rows_are_untouched(self):
        for key, value in (("manual_timing", True), ("human_speech", False), ("requires_translation", False)):
            with self.subTest(key=key):
                result, recognize, _, _ = self.run_fixture(transform=lambda p, s: p["utterances"][0].update({key: value}))
                self.assertEqual(result["utterances"][0]["start"], 1.)
                recognize.assert_not_called()

    def test_manual_part_and_competing_speakers_are_protected(self):
        def lock(p, s):
            p["utterances"][0]["source_parts"][0]["manual_timing"] = True
        def rivals(p, s):
            p["utterances"][0]["speaker_ids"] = ["a", "b"]
        def overlap(p, s):
            p["utterances"].append(dict(id="b", start=2., end=2.2, human_speech=False))
        for transform in (lock, rivals, overlap):
            result, recognize, _, _ = self.run_fixture(transform=transform)
            self.assertEqual(result["utterances"][0]["start"], 1.)
            recognize.assert_not_called()

    def test_continuous_long_vowel_and_ordinary_alignment_need_no_model_calls(self):
        def continuous(p, s):
            t = np.arange(round(2.2 * RATE)) / RATE
            s[RATE:round(3.2 * RATE)] = .08 * np.sin(2 * np.pi * 220 * t)
        def ordinary(p, s):
            p["utterances"][0]["start"] = 2.4
            p["utterances"][0]["words"][0]["start"] = 2.4
        for transform in (continuous, ordinary):
            result, recognize, _, _ = self.run_fixture(transform=transform)
            recognize.assert_not_called()
            self.assertNotIn("source_timing_verification", result["utterances"][0])

    def test_same_rules_apply_to_all_supported_source_languages(self):
        for language, (head, tail, _) in PHRASES.items():
            with self.subTest(language=language):
                plan, speech, source = fixture()
                row = plan["utterances"][0]
                row.update(text=head + tail, source_language=language,
                           words=[dict(text=head, start=1., end=2.8), dict(text=tail, start=2.8, end=3.2)])
                row.pop("source_parts")
                def recognize(clip, lang):
                    self.assertEqual(lang, language)
                    return {"transcription": "Zzz." if clip[-1] < 2.4 else head + tail}
                def align(clip, text, lang):
                    offset = float(clip[0])
                    return [dict(word=head, start=0., end=2.8 - offset),
                            dict(word=tail, start=2.8 - offset, end=3.2 - offset)]
                result = refine_dialogue_boundaries(plan, speech, source, RATE, recognize, align)
                self.assertAlmostEqual(result["utterances"][0]["start"], 2.32)

    def test_tail_boundary_does_not_remove_real_held_last_word(self):
        plan, speech, source = fixture()
        row = plan["utterances"][0]
        row["words"] = [dict(text="Please ", start=1., end=1.2), dict(text="stay.", start=1.2, end=3.2)]
        row.update(text="Please stay.")
        row.pop("source_parts")
        speech[:] = 0
        for a, b in ((1., 1.8), (2.8, 3.2)):
            speech[round(a * RATE):round(b * RATE)] = .08
        candidate, = edge_candidates(row, speech, RATE)
        self.assertEqual(candidate["edge"], "end")
        for suffix, expected in (("Oh.", 1.88), ("stay", 3.2)):
            def recognize(clip, lang):
                return {"transcription": suffix if clip[0] > 1.5 else row["text"]}
            def align(clip, text, lang):
                return [dict(word="Please ", start=0., end=.2), dict(word="stay.", start=.2, end=.7)]
            result = refine_dialogue_boundaries(plan, speech, source, RATE, recognize, align)
            self.assertAlmostEqual(result["utterances"][0]["end"], expected)


class PipelineSourceTimingTests(unittest.TestCase):
    def test_refined_plan_is_shared_by_speech_and_lip_planning(self):
        pipeline = Pipeline.__new__(Pipeline)
        pipeline.state = {"status": "running"}
        pipeline.inputs = SimpleNamespace(analysis_plan=None, dialogue=None)
        pipeline.paths = SimpleNamespace(plan=Path("plan.json"), timed_plan=Path("source_timed_plan.json"))
        pipeline.config = dict(asr_model="asr", alignment_model="align")
        pipeline.analyze = Mock(return_value=dict(frames=100, fps=25))
        pipeline.validate_analysis = Mock(return_value="en")
        pipeline.separate = Mock(return_value=("manifest", dict(source_speech_path="speech", source_mix_path="mix")))
        pipeline.stage = Mock()
        pipeline.speak = Mock(return_value=("dialogue", ["row"]))
        pipeline.render = Mock()
        self.assertTrue(pipeline.dub())
        self.assertEqual(pipeline.stage.call_args.args[0], "source_timing")
        self.assertEqual(pipeline.speak.call_args.args[0], pipeline.paths.timed_plan)
        self.assertEqual(pipeline.render.call_args.args[0], pipeline.paths.timed_plan)
        pipeline.inputs.dialogue = "external.json"
        pipeline.stage.reset_mock()
        pipeline.dub()
        pipeline.stage.assert_not_called()
        self.assertEqual(pipeline.speak.call_args.args[0], pipeline.paths.plan)
        pipeline.state["status"] = "translated"
        self.assertFalse(pipeline.dub())


if __name__ == "__main__":
    unittest.main()
