"""CPU-only regression coverage for synthesis reuse, retry stopping, and API auth."""

import copy
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import soundfile as sf

from runtime.clients import Translator
from stages.speech import run as speech
from stages.speech.model import APISpeechModel
from stages.speech.review import dialogue_review_prompts
from stages.speech.translation import timed_translation_prompt
from stages.speech.utils import loudness_references, summarize_timings


class FakeSpeechModel:
    name = "fixture"
    reference_mode = "x_vector_only"

    def __init__(self):
        self.identity = {"backend": "fixture", "revision": 1}
        self.calls = []
        self.durations = {}

    def generate(self, request_path):
        request = json.loads(Path(request_path).read_text())
        self.calls.append(request)
        for row in request["rows"]:
            if Path(row["path"]).exists():
                continue
            seconds = self.durations.get((row["text"], row["seed"]), self.durations.get(row["text"], 2))
            samples = round(seconds * 24000)
            timeline = np.arange(samples) / 24000
            audio = (.1 * np.sin(2 * np.pi * 240 * timeline)).astype(np.float32)
            sf.write(row["path"], audio, 24000, subtype="FLOAT")


class SpeechCacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        reference = self.output / "reference.wav"
        sf.write(reference, np.sin(np.arange(24000) / 10).astype(np.float32) * .1,
                 24000, subtype="FLOAT")
        self.references = {"speaker": {"path": str(reference), "text": "reference", "rms": .1}}
        self.args = SimpleNamespace(
            seed=42, target_language="en", source_language="zh", device="cpu",
            tts_backend="qwen3tts", tts_model="fixture", tts_python="unused", tts_voice="alloy",
            qwen_x_vector_only_mode=True, duration_mode="fixed", translation_url="unused",
            translation_model="fixture", translation_backend="openai_compatible",
            translation_api_key_env="TEST_LLM_KEY", translation_options={}, tts_url="", tts_api_key_env="TEST_TTS_KEY",
        )
        self.record = {
            "id": "u0", "speaker_id": "speaker", "text": "source", "target_text": "same words",
            "start": 0, "end": 1, "window_start": 0, "window_end": 1.1, "status": "pending",
            "tts_seed_index": 0, "translation_attempt": 0, "translation_ready": True,
            "translation_history": [{"round": 0, "text": "same words"}],
        }
        self.backend = FakeSpeechModel()
        factory = patch.object(speech, "create_speech_model", return_value=self.backend)
        factory.start()
        self.addCleanup(factory.stop)

    def initial(self):
        return speech.synthesize([self.record], self.references, self.args, self.output)[0]

    def round_dir(self, number):
        output = self.output / f"shortening_round_{number}"
        output.mkdir(exist_ok=True)
        return output

    def test_same_text_reuses_exact_wav_and_seed(self):
        item = self.initial()
        path = Path(item["tts_raw_path"])
        original = path.read_bytes()
        candidate = {**item, "translation_attempt": 1}
        result = speech.synthesize([candidate], self.references, self.args, self.round_dir(1), attempt=1)[0]
        self.assertEqual(len(self.backend.calls), 1)
        self.assertEqual(result["tts_seed"], 42)
        self.assertEqual(result["tts_raw_path"], str(path))
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(result["tts_reused"])
        self.assertEqual(summarize_timings(self.output)["tts_requested_utterances"], 1)
        self.assertEqual(summarize_timings(self.output)["tts_cache_hits"], 1)

    def test_api_voice_does_not_require_clean_clone_reference(self):
        self.args.tts_backend = "openai_compatible"
        self.backend.reference_mode = "preset_voice"
        records = [{**self.record, "speaker_id": "overlapping", "start": 0., "end": .1},
                   {**self.record, "id": "u1", "speaker_id": "short", "start": .05, "end": .1}]
        references = loudness_references(records, np.ones(4800, dtype=np.float32) * .1, 48000, "alloy")
        self.assertEqual(set(references), {"overlapping", "short"})
        self.assertAlmostEqual(references["overlapping"]["rms"], .1)
        self.assertNotIn("path", references["overlapping"])
        result = speech.synthesize(records, references, self.args, self.output)
        self.assertEqual(len(result), 2)
        self.assertTrue(all(item["reference_speaker_id"] is None for item in result))
        cached = speech.synthesize(result, references, self.args, self.round_dir(1), attempt=1)
        self.assertTrue(all(item["tts_reused"] for item in cached))
        self.assertEqual(summarize_timings(self.output)["tts_cache_hits"], 2)

    def test_rewritten_identical_reference_is_reusable_on_resume(self):
        item = self.initial()
        path = Path(self.references["speaker"]["path"])
        path.write_bytes(path.read_bytes())
        result = speech.synthesize([item], self.references, self.args, self.round_dir(1), attempt=1)[0]
        self.assertTrue(result["tts_reused"])
        self.assertEqual(len(self.backend.calls), 1)

    def test_identical_float_reference_preserves_header_and_timestamp(self):
        path = Path(self.references["speaker"]["path"])
        audio, rate = sf.read(path, dtype="float32")
        os.utime(path, (100, 100))
        original = path.read_bytes()
        speech.write_voice_reference(path, audio, rate)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(path.stat().st_mtime, 100)
        speech.write_voice_reference(path, audio * .5, rate)
        updated, _ = sf.read(path, dtype="float32")
        self.assertTrue(np.array_equal(updated, audio * .5))

    def test_changed_conditioning_invalidates_cache(self):
        item = self.initial()
        for number, change in enumerate(("text", "seed", "reference", "speaker", "model", "audio"), 1):
            with self.subTest(change=change):
                candidate, args, references = copy.deepcopy(item), copy.copy(self.args), copy.deepcopy(self.references)
                if change == "text":
                    candidate["target_text"] = "different words"
                elif change == "seed":
                    args.seed += 1
                elif change == "reference":
                    references["speaker"]["text"] = "changed reference"
                elif change == "speaker":
                    candidate["speaker_id"] = "other"
                    references["other"] = references["speaker"]
                elif change == "model":
                    self.backend.identity = {"backend": "fixture", "revision": 2}
                elif change == "audio":
                    Path(item["tts_raw_path"]).write_bytes(b"corrupt")
                before = len(self.backend.calls)
                result = speech.synthesize([candidate], references, args, self.round_dir(number), attempt=number)[0]
                self.assertEqual(len(self.backend.calls), before + 1)
                self.assertFalse(result["tts_reused"])
                self.backend.identity = {"backend": "fixture", "revision": 1}

    def test_pause_borrowing_can_cross_a_cut_but_stops_at_source_voice(self):
        base = {**self.record, "person_id": "person", "speaker_ids": ["speaker"]}
        plan = {"fps": 25, "frames": 75,
                "shots": [{"start_frame": 0, "end_frame": 30}, {"start_frame": 30, "end_frame": 75}],
                "utterances": [{**base, "start": .8, "end": 1.2},
                               {**base, "id": "u1", "start": 2., "end": 2.2}]}
        waveform = np.zeros(3 * 48000, dtype=np.float32)
        waveform[round(1.45 * 48000):round(1.58 * 48000)] = .08
        window, following = speech.speaking_windows(plan, waveform)
        self.assertGreater(window["window_end"], 1.2)
        self.assertLessEqual(window["window_end"], 1.45)
        self.assertLessEqual(window["window_end"], following["window_start"])
        self.assertIs(type(window["window_end"]), float)
        start, speed = speech.placement({**window, "tts_duration": .70})
        self.assertLess(start, window["start"])
        self.assertEqual(speed, 1.)
        self.assertAlmostEqual(start + .70, window["window_end"])

    def test_overflow_without_fallback_reports_the_unplaced_line(self):
        item = self.initial()
        with self.assertRaisesRegex(RuntimeError, "fixed timeline: u0"):
            speech.align_record(item, self.output)
        report = json.loads((self.output / "incomplete.json").read_text())
        self.assertEqual(report["stage"], "duration_fit")
        issue, = report["missing_dialogue"]
        self.assertEqual(issue["id"], "u0")
        self.assertGreater(issue["required_tempo"], speech.MAX_TEMPO)

    def test_short_clip_uses_measured_atempo_when_guard_overestimates(self):
        self.backend.durations["same words"] = .48
        item = {**self.initial(), "end": .45, "window_end": .45}
        _, guarded = speech.placement(item)
        self.assertGreater(guarded, speech.MAX_TEMPO)
        aligned, waveform = speech.align_record(item, self.output)
        self.assertLessEqual(aligned["tempo_ratio"], speech.MAX_TEMPO)
        self.assertLessEqual(aligned["end"], item["window_end"])
        self.assertGreater(len(waveform), 0)

    def test_review_rejects_locked_edits_and_only_resynthesizes_the_corrected_line(self):
        self.backend.durations["She left."] = 1.
        first = self.initial()
        other = {**first, "id": "u1", "text": "a different turn", "manual_translation": True}
        edit = {"id": "u0", "segment_index": 0, "text": "She left.", "reason": "meaning"}
        args = [first, other], self.references, {}, self.args, self.output
        with patch("stages.speech.review.create_translator") as factory:
            client = factory.return_value
            client.side_effect = [json.dumps({"edits": [{**edit, "id": "u1"}]}), json.dumps({"edits": [edit]})]
            rows, summary = speech.review_fitted_dialogue(*args)
            resumed, _ = speech.review_fitted_dialogue(*args)
        self.assertEqual(client.call_count, 2)
        self.assertIn("a different turn", client.call_args_list[0].args[0])
        self.assertIn("locked row u1", client.call_args_list[1].args[0])
        self.assertEqual(summary["changed_ids"], ["u0"])
        self.assertEqual(rows[0]["target_text"], "She left.")
        self.assertEqual(rows[0]["translation_review"], "whole_dialogue_corrected")
        self.assertEqual(resumed[0]["tts_raw_path"], rows[0]["tts_raw_path"])
        self.assertEqual(rows[1], other)
        self.assertEqual(len(self.backend.calls), 2)

    def test_reply_uses_source_speakers_and_keeps_split_sentence_context(self):
        speaker = {**self.record, "text": "我有事想和你说。"}
        reply = {**speaker, "id": "u1", "speaker_id": "other", "text": "等一下。"}
        rows = [speaker, reply]
        prompt = timed_translation_prompt(reply, rows, "zh", "en")
        self.assertIn("A: 我有事想和你说", prompt)
        self.assertIn("B: [your line]", prompt)
        self.assertNotIn(reply["target_text"], prompt)

        reply["source_asr_text"] = "等一下。我先停车。"
        prompt = timed_translation_prompt(reply, rows, "zh", "en")
        self.assertIn(reply["source_asr_text"], prompt)
        self.assertNotIn("[your line]", prompt)

    def test_rewrite_prompt_includes_prior_takes_and_context(self):
        other = {**self.record, "id": "u1", "text": "another turn"}
        attempts = {"u0": [{"text": "same words", "takes_seconds": [2.0]}]}
        with patch.object(speech, "create_translator") as factory:
            client = factory.return_value
            client.return_value = "Short."
            row = speech.retry_translation_one(self.record, attempts=attempts, conversation=[other, self.record],
                                               config=self.args, output=self.output, version=2)
        prompt = client.call_args.args[0]
        self.assertIn("another turn", prompt)
        self.assertIn("same words", prompt)
        self.assertIn("2.0", prompt)
        self.assertEqual(row["target_text"], "Short.")
        self.assertEqual(row["translation_history"][-1]["review"], "duration_rewrite")

    def test_short_speech_resamples_and_rebuilds_the_selected_take(self):
        self.backend.durations["same words"] = 1.
        self.backend.durations[("same words", self.args.seed)] = .45
        row, = speech.fit_dialogue([self.record], self.references, self.args, self.output)
        self.assertEqual(row["selected_take"], 2)
        self.assertEqual(row["target_text"], self.record["target_text"])
        self.assertNotEqual(row["tts_seed"], self.args.seed)
        self.assertEqual(speech.placement(row)[1], 1.)
        Path(row["tts_raw_path"]).write_bytes(b"corrupt")
        rebuilt, = speech.restore_fitted_audio([row], self.references, self.args, self.output)
        self.assertEqual(rebuilt["tts_seed"], row["tts_seed"])
        self.assertFalse(rebuilt["tts_reused"])
        self.assertEqual(len(self.backend.calls), 2)
        self.assertAlmostEqual(sf.info(rebuilt["tts_raw_path"]).duration, row["tts_duration"])

    def test_unclear_source_keeps_the_translation_and_flags_the_segment(self):
        item = self.initial()
        issue = {"id": "u0", "segment_index": 0, "reason": "source_unclear"}
        with patch("stages.speech.review.create_translator") as factory:
            factory.return_value.return_value = json.dumps({"edits": [], "source_issues": [issue]})
            rows, summary = speech.review_fitted_dialogue([item], self.references, {}, self.args, self.output)
        self.assertEqual(rows, [item])
        self.assertEqual(summary["source_issues"], [issue])
        self.assertEqual(summary["changed_ids"], [])
        self.assertEqual(len(self.backend.calls), 1)

    def test_unchanged_translation_stops_and_resumes(self):
        with patch.object(speech, "create_translator") as factory:
            client = factory.return_value
            client.return_value = "same words"
            row, = speech.fit_dialogue([self.record], self.references, self.args, self.output)
            resumed, = speech.fit_dialogue([row], self.references, self.args, self.output)
        self.assertEqual(row["duration_attempts"][1]["reused_version"], 1)
        self.assertEqual(row["timing_fallback"], "speed_up")
        self.assertEqual(resumed, row)
        client.assert_called_once()
        self.assertEqual(len(self.backend.calls), 1)

    def test_changed_text_without_duration_gain_keeps_previous(self):
        self.backend.durations["Longer."] = 2.5
        with patch.object(speech, "create_translator") as factory:
            factory.return_value.return_value = "Longer."
            row, = speech.fit_dialogue([self.record], self.references, self.args, self.output,
                                        tts_takes=1, translation_versions=2)
        self.assertEqual(row["selected_version"], 1)
        self.assertEqual(row["target_text"], "same words")
        self.assertEqual(row["duration_attempts"][1]["text"], "Longer.")
        self.assertEqual(len(self.backend.calls), 2)

    def test_run_revalidates_completed_audio_on_resume(self):
        self.backend.durations["same words"] = 1.
        self.args.output_dir = str(self.output / "speech")
        self.args.plan = str(self.output / "plan.json")
        self.args.speech_source = str(self.output / "source.wav")
        Path(self.args.plan).write_text(json.dumps({"frames": 48, "fps": 24}))
        sf.write(self.args.speech_source, np.ones(96000, dtype=np.float32) * .1, 48000, subtype="FLOAT")

        with (
            patch.object(speech, "speaking_windows", side_effect=lambda *_: [self.record]),
            patch.object(speech, "voice_references", return_value=self.references),
            patch("stages.speech.review.create_translator") as factory,
        ):
            factory.return_value.return_value = '{"edits": [], "source_issues": []}'
            original = speech.run_stage(**vars(self.args))
            item = original["utterances"][0]
            path = Path(item["tts_raw_path"])
            samples, rate = sf.read(path)
            speech.run_stage(**vars(self.args))
            self.assertEqual(len(self.backend.calls), 1)
            path.write_bytes(b"corrupt")
            Path(item["tts_generated_path"]).unlink()
            with patch.object(speech, "analyze_scene") as analyze:
                recovered = speech.run_stage(**vars(self.args))
                analyze.assert_not_called()
        audio, recovered_rate = sf.read(path)
        self.assertEqual(recovered_rate, rate)
        np.testing.assert_array_equal(audio, samples)
        self.assertEqual(len(self.backend.calls), 2)
        self.assertFalse(recovered["utterances"][0]["tts_reused"])
        factory.return_value.assert_called_once()

    def test_interrupted_fit_reuses_measured_audio_and_rewrite_on_resume(self):
        self.backend.durations["Short."] = 1.5
        with patch.object(speech, "create_translator") as factory:
            client = factory.return_value
            client.side_effect = ["Short.", ConnectionError("interrupted"), "Short."]
            with self.assertRaisesRegex(ConnectionError, "interrupted"):
                speech.fit_dialogue([self.record], self.references, self.args, self.output)
            self.assertEqual(len(self.backend.calls), 2)
            row, = speech.fit_dialogue([self.record], self.references, self.args, self.output)
        self.assertEqual(client.call_count, 3)
        self.assertEqual(row["selected_version"], 2)
        self.assertEqual(row["duration_attempts"][2]["reused_version"], 2)
        self.assertEqual(len(self.backend.calls), 2)

    def test_improvement_continues_until_unchanged(self):
        self.backend.durations["Short."] = 1.5
        with patch.object(speech, "create_translator") as factory:
            client = factory.return_value
            client.return_value = "Short."
            row, = speech.fit_dialogue([self.record], self.references, self.args, self.output)
        self.assertEqual(row["target_text"], "Short.")
        self.assertEqual(row["duration_attempts"][-1]["reused_version"], 2)
        self.assertEqual(client.call_count, 2)
        self.assertEqual(len(self.backend.calls), 2)


class SpeechAPITests(unittest.TestCase):
    def setUp(self):
        stream = io.BytesIO()
        sf.write(stream, np.ones(2400, dtype=np.float32) * .1, 24000, format="WAV", subtype="FLOAT")
        audio, self.received = stream.getvalue(), []
        received = self.received
        _, self.review_system = dialogue_review_prompts({"target_language": "en", "dialogue": []})
        review_system = self.review_system

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, self.headers.get("Authorization"), payload))
                self.send_response(200)
                self.end_headers()
                if self.path.endswith("/chat/completions"):
                    review = payload["messages"][0]["content"] == review_system
                    limited = payload["messages"][1]["content"] == "truncated request"
                    self.wfile.write(json.dumps({"choices": [{
                        "finish_reason": "length" if limited else "stop",
                        "message": {"content": '{"edits": [], "source_issues": []}' if review else "translation"},
                    }]}).encode())
                else:
                    self.wfile.write(audio)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        environment = patch.dict(os.environ, {"TEST_LLM_KEY": "test-llm", "TEST_TTS_KEY": "test-tts",
                                              "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request_translation(self, model, backend="openai_compatible", options=None):
        client = Translator(self.url, model, "TEST_LLM_KEY", backend, options)
        try:
            self.assertEqual(client("prompt"), "translation")
        finally:
            client.close()
        path, authorization, payload = self.received[-1]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(authorization, "Bearer test-llm")
        self.assertEqual(payload["model"], model)
        self.assertEqual(payload["messages"][-1], {"role": "user", "content": "prompt"})
        self.assertIs(payload["stream"], False)
        return payload

    def test_separate_api_auth_and_preset_voice_wav(self):
        payload = self.request_translation("remote-llm")
        self.assertEqual(set(payload), {"model", "messages", "stream"})
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "tts.wav"
            request = Path(temporary) / "request.json"
            args = SimpleNamespace(tts_model="remote-tts", tts_url=self.url,
                                   tts_voice="voice-a", tts_api_key_env="TEST_TTS_KEY")
            request.write_text(json.dumps({"rows": [{"text": "hello", "path": str(output)}]}))
            backend = APISpeechModel(args)
            backend.generate(request)
            waveform, rate = sf.read(output)
            self.assertEqual(rate, 24000)
            self.assertEqual(len(waveform), 2400)
            self.assertNotIn("test-tts", json.dumps(backend.identity))
        self.assertEqual(self.received[1][1], "Bearer test-tts")
        self.assertEqual(self.received[1][2]["voice"], "voice-a")
        self.assertEqual(self.received[1][2]["response_format"], "wav")

    def test_translation_and_review_both_reject_truncated_responses(self):
        client = Translator(self.url, "remote-llm", "TEST_LLM_KEY", "openai_compatible")
        self.addCleanup(client.close)
        with self.assertRaisesRegex(RuntimeError, "did not finish: length"):
            client("truncated request")
        with self.assertRaisesRegex(RuntimeError, "did not finish: length"):
            client("truncated request", system=self.review_system)

    def test_deepseek_thinking_options_are_sent_in_request_body(self):
        options = {"thinking": {"type": "disabled"}, "max_tokens": 2048}
        payload = self.request_translation("deepseek-chat", options=options)
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertEqual(payload["max_tokens"], 2048)
        self.assertEqual(set(payload), {"model", "messages", "stream", "thinking", "max_tokens"})
        self.assertEqual(options, {"thinking": {"type": "disabled"}, "max_tokens": 2048})

    def test_gpt_reasoning_options_do_not_include_legacy_parameters(self):
        payload = self.request_translation("gpt-5", options={
            "reasoning_effort": "low", "max_completion_tokens": 2048,
        })
        self.assertEqual(payload["reasoning_effort"], "low")
        self.assertEqual(payload["max_completion_tokens"], 2048)
        self.assertEqual(set(payload), {"model", "messages", "stream", "reasoning_effort",
                                       "max_completion_tokens"})

    def test_local_translation_defaults_are_preserved(self):
        for backend in ("lightllm", "vllm"):
            with self.subTest(backend=backend):
                payload = self.request_translation("local-model", backend=backend)
                self.assertEqual(payload["temperature"], 0)
                self.assertEqual(payload["max_tokens"], 1024)
                self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})
                self.assertNotIn("reasoning_effort", payload)
                self.assertNotIn("max_completion_tokens", payload)

    def test_speech_stage_passes_options_to_api_and_records_them_for_resume(self):
        options = {"thinking": {"type": "disabled"}, "max_tokens": 2048}
        record = {"id": "u0", "speaker_id": "speaker", "text": "source", "start": 0., "end": .5,
                  "window_start": 0., "window_end": 1., "status": "pending", "human_speech": True}
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source, plan, output = directory / "source.wav", directory / "plan.json", directory / "speech"
            sf.write(source, np.zeros(48000, dtype=np.float32), 48000, subtype="FLOAT")
            plan.write_text(json.dumps({"frames": 24, "fps": 24}))
            settings = {"plan": str(plan), "speech_source": str(source), "output_dir": str(output),
                        "source_language": "zh", "target_language": "en", "tts_model": "fixture",
                        "translation_url": self.url, "translation_model": "deepseek-chat",
                        "translation_backend": "openai_compatible", "translation_api_key_env": "TEST_LLM_KEY",
                        "translation_options": options}
            backend = FakeSpeechModel()
            backend.durations["translation"] = .5
            with (
                patch.object(speech, "create_speech_model", return_value=backend),
                patch.object(speech, "speaking_windows", return_value=[record]),
                patch.object(speech, "voice_references", return_value={"speaker": {"rms": .1}}),
            ):
                result = speech.run_stage(**settings)
                self.assertEqual(result["utterances"][0]["target_text"], "translation")
                self.assertEqual(result["utterances"][0]["translation_review"], "initial_translation")
                self.assertEqual(result["translation_review"]["reviewed_ids"], ["u0"])
                self.assertEqual(len(self.received), 2)
                self.assertEqual(self.received[1][2]["messages"][0]["content"], self.review_system)
                for _, _, payload in self.received:
                    self.assertEqual(payload["thinking"], options["thinking"])
                    self.assertEqual(payload["max_tokens"], 2048)
                    self.assertNotIn("temperature", payload)
                saved = json.loads((output / "request.json").read_text())
                self.assertEqual(saved["backends"]["translation_options"], options)
                with self.assertRaisesRegex(ValueError, "another request"):
                    speech.run_stage(**{**settings, "translation_options": {"max_tokens": 4096}})
                self.assertEqual(len(self.received), 2)


if __name__ == "__main__":
    unittest.main()
