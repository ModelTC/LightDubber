"""Keep the same dialogue decisions across models and timing passes."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from stages.speech.timing import natural_duration_bounds, placement
from stages.speech.translation import duration_shortening_budget, timed_translation_prompt


class ShortReplyTests(unittest.TestCase):
    def test_duplicate_overlong_reply_gets_one_last_rewrite_without_duplicate_audio(self):
        from stages.speech import run as speech
        row = dict(id="r", speaker_id="s", start=.35, end=.85, window_start=0., window_end=1.2,
                   text="来得及吗？", target_text="Are we going to get there in time?", status="translated")
        calls = []

        def synthesize(rows, *args, **kwargs):
            calls.append(rows[0]["target_text"])
            return [dict(rows[0], tts_duration=1.7 if len(calls) == 1 else 1.1)]

        def rewrite(rows, *args, **kwargs):
            return rows if args[-1] == 2 else [dict(rows[0], target_text="Will we make it?")]

        with (tempfile.TemporaryDirectory() as directory,
              patch.object(speech, "synthesize", side_effect=synthesize),
              patch.object(speech, "retry_translations", side_effect=rewrite),
              patch.object(speech, "save_record")):
            result, = speech.fit_dialogue([row], {}, SimpleNamespace(target_language="en"), Path(directory))
        self.assertEqual(calls, [row["target_text"], "Will we make it?"])
        self.assertEqual(result["selected_version"], 3)
        self.assertNotIn("timing_fallback", result)

    def test_shorter_take_can_fit_despite_missing_word_estimate_by_one(self):
        from stages.speech import run as speech
        row = dict(id="r", speaker_id="s", start=1., end=1.49, window_start=.66, window_end=1.86,
                   text="不关你的事。", target_text="This is none of your business at all.", translation_history=[])
        attempts = {"r": [{"text": row["target_text"], "takes_seconds": [1.67]}]}
        self.assertEqual(duration_shortening_budget(row, attempts["r"], "en"), 5)
        config = SimpleNamespace(source_language="zh", target_language="en")
        with tempfile.TemporaryDirectory() as directory, patch.object(speech, "create_translator") as factory:
            def rewrite(line):
                factory.return_value.return_value = line
                output = Path(tempfile.mkdtemp(dir=directory))
                return speech.retry_translation_one(row, attempts=attempts, conversation=[row], config=config,
                                                    output=output, version=2)["target_text"]

            self.assertEqual(rewrite("Why do you care so much?"), "Why do you care so much?")
            self.assertEqual(rewrite("This really is none of your business."), row["target_text"])

    def test_only_borrow_silence_inside_the_placement_window(self):
        row = dict(id="a", speaker_id="one", text="真的吗？", start=1., end=1.6,
                   window_start=.8, window_end=2.1, tts_duration=1.15)
        self.assertGreaterEqual(natural_duration_bounds(row)[1], 1.15)
        self.assertLessEqual(natural_duration_bounds(row)[1], 1.3)
        start, tempo = placement(row)
        self.assertEqual(tempo, 1.)
        self.assertGreaterEqual(start, row["window_start"])
        self.assertLessEqual(start + row["tts_duration"], row["window_end"])
        takes = [{"text": "Are you serious?", "takes_seconds": [1.15]}]
        self.assertIsNone(duration_shortening_budget(row, takes, "en"))
        self.assertNotIn("1 spoken words", timed_translation_prompt(row, [row], "zh", "en"))
        row.update(window_start=1., window_end=1.6)
        self.assertAlmostEqual(natural_duration_bounds(row)[1], .72)
        self.assertIsNotNone(duration_shortening_budget(row, takes, "en"))

    def test_rejected_rewrite_is_not_requested_again_on_resume(self):
        from stages.speech.run import retry_translation_one
        row = dict(id="u", speaker_id="a", text="来得及吗？", target_text="Will we get there in time?",
                   start=0., end=1., window_start=0., window_end=1.)
        with tempfile.TemporaryDirectory() as directory, patch("stages.speech.run.create_translator") as factory:
            factory.return_value.return_value = "Are we going to get there in time?"
            for _ in range(2):
                result = retry_translation_one(
                    row, attempts={"u": [{"text": row["target_text"], "takes_seconds": [2.1]}]},
                    conversation=[row], config=SimpleNamespace(source_language="zh", target_language="en"),
                    output=Path(directory), version=2)
                self.assertEqual(result, row)
            factory.return_value.assert_called_once()


class DialogueStrategyTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=f"u{i}", speaker_id=f"s{i}", text=s, target_text=t,
                          start=i, end=i+1, window_start=i, window_end=i+1,
                          status="translated", tts_duration=1.)
                     for i, (s, t) in enumerate([("小周说要给。", "Zhou wanted to give..."), ("别说了。", "Stop.")])]
        self.config = SimpleNamespace(source_language="zh", target_language="en", translation_backend="vllm",
                                      translation_model="test", translation_options={}, dubbing_adapter="")
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name)
        self.notes = dict(scene="An interruption", terms={"小周": "Zhou", "不存在": "Invented"},
                          speakers={"s0": "colleague", "s3": "invented"},
                          turns={"u0": {"intent": "unfinished", "reply_to": "u1"},
                                 "u1": {"intent": "retort", "reply_to": "u0"}, "u2": {"intent": "teasing"}})

    def test_analyze_once_then_use_source_only_notes_in_every_pass(self):
        from stages.speech.scene import analyze_scene
        from stages.speech.translation import retry_translation_prompt
        from stages.speech.review import dialogue_review_payload, dialogue_review_prompts

        with patch("stages.speech.scene.create_translator") as factory:
            client = factory.return_value
            client.return_value = json.dumps(self.notes)
            scene = analyze_scene(self.rows, self.config, self.output)
            self.assertEqual(scene, analyze_scene(self.rows, self.config, self.output))
            client.assert_called_once()
            client.close.assert_called_once()
            self.assertNotIn("wanted to give", client.call_args.args[0])
            self.assertEqual(scene["terms"], {"小周": "Zhou"})
            self.assertNotIn("speakers", scene)
            self.assertNotIn("u2", scene["turns"])
            self.assertNotIn("reply_to", scene["turns"]["u0"])
            self.assertEqual(scene["turns"]["u1"]["reply_to"], "u0")
            self.assertIn("retort", timed_translation_prompt(self.rows[1], self.rows, "zh", "en", scene))
            takes = [{"text": "Stop.", "takes_seconds": [1.7]}]
            retry = retry_translation_prompt(self.rows[1], self.rows, "zh", "en", takes, scene)
            self.assertIn("retort", retry)
            self.assertIn("反问", retry)
            self.assertNotIn("只输出一句简短的反问句", retry)
            question = dict(self.rows[1], text="关你什么事？", target_text="Why do you care?")
            retry_question = retry_translation_prompt(question, self.rows, "zh", "en", takes, scene)
            self.assertIn("只输出一句简短的反问句", retry_question)
            self.assertNotIn("反问", retry_translation_prompt(self.rows[1], self.rows, "zh", "en", takes))
            payload = dialogue_review_payload(self.rows, {}, self.config, scene)
            self.assertIn("retort", dialogue_review_prompts(payload)[0])
            local_budget = factory.call_args.kwargs["min_tokens"]
            self.config.dubbing_adapter = "adapter"
            self.assertEqual(scene, analyze_scene(self.rows, self.config, self.output))
            self.assertNotEqual(factory.call_args.kwargs["min_tokens"], local_budget)
            self.assertEqual(client.call_args_list[0], client.call_args_list[1])

    def test_refusal_is_not_prompted_as_a_rhetorical_question(self):
        from stages.speech.scene import _notes, _script
        self.notes["turns"]["u1"]["intent"] = "refusal"
        scene = _notes(json.dumps(self.notes), _script(self.rows))
        prompt = timed_translation_prompt(self.rows[1], self.rows, "zh", "en", scene)
        self.assertIn('"turn": "refusal"', prompt)
        self.assertNotIn("Use a sharp, idiomatic retort", prompt)

    def test_review_cannot_complete_an_interruption_but_can_restore_a_named_recipient(self):
        from stages.speech.review import dialogue_review_payload, parse_dialogue_review
        response = json.dumps({"edits": [{"id": "u0", "segment_index": 0,
                               "text": "Zhou wanted to give it to Ava.", "reason": "omission"}]})
        for source in ("包裹是寄给。", "我本来想说……", "I was going to tell..."):
            self.rows[0]["text"] = source
            payload = dialogue_review_payload(self.rows, {}, self.config)
            self.assertEqual(parse_dialogue_review(response, payload)["edits"], [])
        self.rows[0]["text"] = "小周想把它送给艾娃。"
        payload = dialogue_review_payload(self.rows, {}, self.config)
        self.assertEqual(len(parse_dialogue_review(response, payload)["edits"]), 1)

    def test_grammar_fix_can_preserve_a_cutoff(self):
        from stages.speech.review import dialogue_review_payload, parse_dialogue_review
        self.rows[0].update(text="小周本来想给……", target_text="Zhou want to give...")
        payload = dialogue_review_payload(self.rows, {}, self.config)
        patch = dict(id="u0", segment_index=0, text="Zhou wanted to give...", reason="grammar")
        result = parse_dialogue_review(json.dumps({"edits": [patch]}), payload)
        self.assertEqual(result["edits"], [patch])

    def test_timing_preserves_a_cutoff_and_a_reply_that_already_fit(self):
        from stages.speech import run as speech
        self.rows[1].update(text="谁让你管了。", target_text="Who asked you?")
        self.rows[0]["tts_duration"] = .84
        # The duration estimate is just over the limit, but measured atempo output fits.
        self.rows[1]["tts_duration"] = 1.21
        with (patch.object(speech, "synthesize", side_effect=lambda rows, *a, **kw: rows) as tts,
              patch.object(speech, "align_record", return_value=({}, None)) as align,
              patch.object(speech, "retry_translations", side_effect=AssertionError("unnecessary rewrite"))):
            result = speech.fit_dialogue(self.rows, {}, self.config, self.output, scene=self.notes)
        self.assertEqual([r["target_text"] for r in result], [r["target_text"] for r in self.rows])
        tts.assert_called_once()
        align.assert_called_once()

    def test_reply_too_long_for_safe_alignment_can_still_be_shortened(self):
        from stages.speech import run as speech
        self.rows[1].update(text="谁让你管了。", target_text="Who asked you to get involved?", tts_duration=1.7)
        with (patch.object(speech, "synthesize", side_effect=lambda rows, *a, **kw: rows),
              patch.object(speech, "align_record", return_value=None),
              patch.object(speech, "retry_translations",
                           return_value=[dict(self.rows[1], target_text="Who asked you?", tts_duration=.95)]) as rewrite):
            result = speech.fit_dialogue(self.rows, {}, self.config, self.output, scene=self.notes)
        rewrite.assert_called_once()
        self.assertEqual(result[1]["target_text"], "Who asked you?")

    def test_review_cannot_replace_a_question_with_the_next_speakers_answer(self):
        from stages.speech.review import dialogue_review_payload, parse_dialogue_review
        self.rows[0].update(text="你还来吗？", target_text="Are you still coming?")
        self.rows[1].update(text="我去不了。", target_text="I can't come.")
        payload = dialogue_review_payload(self.rows, {}, self.config)
        edit = dict(id="u0", segment_index=0, reason="meaning", text="I can't make it.")
        self.assertFalse(parse_dialogue_review(json.dumps({"edits": [edit]}), payload)["edits"])
        edit["text"] = "Are you coming after all?"
        self.assertEqual(parse_dialogue_review(json.dumps({"edits": [edit]}), payload)["edits"], [edit])

    def test_invalid_notes_do_not_replace_source_or_block_translation(self):
        from stages.speech.scene import analyze_scene
        with patch("stages.speech.scene.create_translator") as factory:
            factory.return_value.return_value = '{"turns": ["bad"]}'
            self.assertFalse(analyze_scene(self.rows, self.config, self.output))
            self.assertFalse(analyze_scene(self.rows[:1], self.config, self.output))
            factory.return_value.assert_called_once()
            self.rows[0]["text"] = "新的一句。"
            factory.return_value.return_value = "bad json"
            self.assertFalse(analyze_scene(self.rows, self.config, self.output))
            self.assertEqual(factory.return_value.call_count, 2)

    def test_long_scene_samples_adjacent_turns_without_drafts(self):
        from stages.speech.scene import _script
        rows = [dict(id=str(i), speaker_id=str(i % 2), text="字" * 400, target_text="draft") for i in range(103)]
        sample = _script(rows)
        self.assertEqual(len(sample), 16)
        self.assertEqual((sample[0][0], sample[-1][0]), ("0", "102"))
        for a, b in zip(sample[::2], sample[1::2]):
            self.assertEqual(int(a[0]) + 1, int(b[0]))
            self.assertEqual(a[2], "字" * 160)

    def test_scene_format_does_not_override_adapter_or_request_options(self):
        from stages.speech.scene import json_response
        client = SimpleNamespace(options={})
        self.config.dubbing_adapter = "adapter"
        json_response(client, self.config)
        self.assertEqual(client.options, {})
        self.config.dubbing_adapter = ""
        client.options["response_format"] = {"type": "text"}
        json_response(client, self.config)
        self.assertEqual(client.options["response_format"], {"type": "text"})

    def test_timeout_on_optional_scene_notes_falls_back_to_adjacent_turns(self):
        from requests import Timeout
        from stages.speech.scene import analyze_scene
        with patch("stages.speech.scene.create_translator") as factory:
            factory.return_value.side_effect = Timeout()
            self.assertEqual(analyze_scene(self.rows, self.config, self.output), {})
            self.assertEqual(analyze_scene(self.rows, self.config, self.output), {})
            factory.return_value.assert_called_once()
            factory.return_value.close.assert_called_once()

    def test_review_preserves_the_question_in_a_short_retort_after_a_cutoff(self):
        from stages.speech.review import dialogue_review_payload, parse_dialogue_review
        self.rows[1].update(text="关你什么事。", target_text="What's it to you?")
        payload = dialogue_review_payload(self.rows, {}, self.config, self.notes)
        correction = {"id": "u1", "segment_index": 0, "text": "It's your business.", "reason": "meaning"}
        self.assertFalse(parse_dialogue_review(json.dumps({"edits": [correction]}), payload)["edits"])
        correction["text"] = "Why do you care?"
        self.assertEqual(parse_dialogue_review(json.dumps({"edits": [correction]}), payload)["edits"], [correction])
