"""Duration fitting stops early and reuses valid takes for repeated translations."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from stages.speech import run as speech
from stages.speech.timing import MAX_TEMPO, natural_duration_bounds
from stages.speech.translation import duration_shortening_budget, retry_translation_prompt


class SpeechFitReuseTests(unittest.TestCase):
    def fit(self, duration, rewritten="same", *, original="same"):
        row = dict(id="line", target_text=original, status="translated",
                   start=0., end=6., window_start=0., window_end=6.)
        def synthesize(rows, *args, **kwargs):
            return [{**item, "tts_duration": duration(item["target_text"])} for item in rows]
        def rewrite(rows, *args, **kwargs):
            return [{**item, "target_text": rewritten} for item in rows]
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(speech, "synthesize", side_effect=synthesize) as synth,
            patch.object(speech, "retry_translations", side_effect=rewrite) as retry,
            patch.object(speech, "align_record", return_value=object()),
            patch.object(speech, "save_record"),
        ):
            result = speech.fit_dialogue([row], {}, SimpleNamespace(), Path(directory))
        return result[0], synth.call_count, retry.call_count

    def test_accepts_audio_within_twenty_percent_after_first_take(self):
        row, calls, retries = self.fit(lambda text: 7.1)
        self.assertEqual(MAX_TEMPO, 1.2)
        self.assertEqual((calls, retries, row["selected_take"]), (1, 0, 1))
        self.assertNotIn("timing_fallback", row)

    def test_same_translation_reuses_existing_best_take(self):
        row, calls, retries = self.fit(lambda text: 8.)
        self.assertEqual((calls, retries), (1, 1))
        self.assertEqual(row["selected_version"], 1)
        self.assertEqual(row["duration_attempts"][1]["reused_version"], 1)
        self.assertEqual(row["timing_fallback"], "speed_up")

    def test_unicode_and_whitespace_equivalents_reuse_takes(self):
        row, calls, retries = self.fit(lambda text: 8., rewritten="  cafe\u0301   test ", original="café test")
        self.assertEqual((calls, retries), (1, 1))
        self.assertEqual(row["selected_version"], 1)

    def test_changed_translation_is_synthesized_and_accepted(self):
        row, calls, retries = self.fit(lambda text: 8. if text == "same" else 7., rewritten="shorter")
        self.assertEqual((calls, retries), (2, 1))
        self.assertEqual((row["target_text"], row["selected_version"]), ("shorter", 2))

    def test_pause_window_still_limits_natural_duration(self):
        self.assertEqual(natural_duration_bounds(dict(start=0., end=10., window_start=0., window_end=4.))[1], 4.8)


    def test_shortening_budget_uses_measured_audio_and_target_capacity(self):
        row = dict(start=0., end=6., window_start=0., window_end=6.)
        attempts = [{"text": "あいうえおかきくけこ", "takes_seconds": [9.]}]
        self.assertEqual(duration_shortening_budget(row, attempts, "ja"), 8)

    def test_ineffective_shortening_reuses_measured_candidate(self):
        row = dict(id="line", start=0., end=6., window_start=0., window_end=6.,
                   text="source", target_text="あいうえおかきくけこ")
        attempts = {"line": [{"text": row["target_text"], "takes_seconds": [9.]}]}
        config = SimpleNamespace(translation_url="", translation_model="", translation_api_key_env="",
                                 translation_backend="", translation_options={}, source_language="en", target_language="ja")
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(speech, "create_translator"),
            patch.object(speech, "retry_translation_prompt", return_value="prompt"),
            patch.object(speech, "translation_system_prompt", return_value="system"),
            patch.object(speech, "ask_translator", return_value="response"),
            patch.object(speech, "parse_translation", return_value=("あいうえおかきくけこさ", None)),
        ):
            result = speech.retry_translation_one(row, attempts=attempts, conversation=[], config=config,
                                                  output=Path(directory), version=2)
        self.assertIs(result, row)
