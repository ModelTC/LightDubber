import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pyloudnorm as pyln

from stages.postprocess.audio import match_translated_dialogue_level, mix_components, mix_dialogue, translated_source_spans, unsafe_retained_dialogue
from stages.postprocess.utils import SAMPLE_RATE, read_stereo, write_audio


class DubbingAudioPreservationTests(unittest.TestCase):
    def test_one_peak_does_not_turn_down_other_dialogue_or_background(self):
        rate = SAMPLE_RATE
        time = np.arange(2 * rate) / rate
        background = np.column_stack((.03 * np.sin(2 * np.pi * 90 * time),
                                      .02 * np.sin(2 * np.pi * 120 * time))).astype(np.float32)
        speech = np.zeros_like(background)
        speech[rate:3 * rate // 2] = .2
        speech[rate // 4] = (1.5, .75)
        mixed, _ = mix_components(background, speech)
        self.assertLessEqual(float(np.abs(mixed).max()), .980001)
        # A loud transient must not change another line or a distant quiet bed.
        np.testing.assert_allclose(mixed[rate:3 * rate // 2],
                                   (background + speech)[rate:3 * rate // 2], atol=1e-7)
        np.testing.assert_allclose(mixed[3 * rate // 2:], background[3 * rate // 2:], atol=1e-7)

    def test_limiter_links_stereo_and_preserves_short_clip_edges(self):
        for samples in (48, 4800):
            with self.subTest(samples=samples):
                speech = np.zeros((samples, 2), dtype=np.float32)
                speech[0] = (1.5, -.75)
                speech[-1] = (-1.5, .75)
                mixed, _ = mix_components(np.zeros_like(speech), speech)
                self.assertEqual(mixed.shape, speech.shape)
                np.testing.assert_array_equal(np.flatnonzero(mixed[:, 0]), [0, samples - 1])
                np.testing.assert_allclose(mixed[:, 1], -.5 * mixed[:, 0], atol=1e-7)
                self.assertLessEqual(float(np.abs(mixed).max()), .980001)

    def test_unlimited_mix_is_transparent_including_silence(self):
        for level in (0., .2):
            speech = np.full((480, 2), level, dtype=np.float32)
            mixed, _ = mix_components(speech, speech)
            np.testing.assert_array_equal(mixed, speech + speech)

    def test_sustained_overload_remains_finite_and_bounded(self):
        speech = np.full((SAMPLE_RATE, 2), 1.5, dtype=np.float32)
        mixed, _ = mix_components(np.zeros_like(speech), speech)
        self.assertTrue(np.isfinite(mixed).all())
        self.assertGreater(float(mixed.min()), .97)
        self.assertLessEqual(float(mixed.max()), .980001)

    def test_source_matching_survives_final_mix_peak_protection(self):
        rate = SAMPLE_RATE
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            background = np.full((2 * rate, 2), .02, dtype=np.float32)
            background[rate // 3] = .95
            speech, reference = np.zeros_like(background), np.zeros_like(background)
            rows = []
            for index, (start, end) in enumerate(((.25, .5), (1.25, 1.5))):
                speech[round(start * rate):round(end * rate)] = .1
                reference[round(start * rate):round(end * rate)] = .18
                rows.append({"id": str(index), "status": "translated", "target_text": "fixture",
                             "start": start, "end": end, "source_interval": {"start": start, "end": end}})
            for name, audio in (("original", background + reference), ("background", background),
                                ("speech", speech), ("reference", reference)):
                write_audio(root / f"{name}.wav", audio, "FLOAT")
            source, dialogue = root / "source.json", root / "dialogue.json"
            source.write_text(json.dumps({"duration": 2, "source_video": "fixture.mp4", "metadata": {},
                                         "source_mix_path": str(root / "original.wav"),
                                         "source_background_path": str(root / "background.wav"),
                                         "source_speech_path": str(root / "reference.wav")}))
            dialogue.write_text(json.dumps({"duration": 2, "audio_policy": "complete_dialogue",
                                           "target_speech_path": str(root / "speech.wav"), "utterances": rows}))
            result = mix_dialogue(source, dialogue, root / "mix", 2)
            mixed = read_stereo(result["mixed_audio_path"])
            # The second line must retain its source-matched voice + bed, even
            # though the first line contains an over-ceiling background hit.
            np.testing.assert_allclose(mixed[round(1.25 * rate):round(1.5 * rate)], .2, atol=1 / 32768)
            self.assertLessEqual(float(np.abs(mixed).max()), .980001)
            levels = result["metadata"]["dialogue_level_match"]["utterances"]
            self.assertAlmostEqual(levels[1]["delivered_error_db"], 0., places=5)
            self.assertGreater(result["metadata"]["mix_gain"]["peak_control"]["max_reduction_db"], 0.)
            # A resume returns the exact completed mix, not a second pass.
            self.assertEqual(mix_dialogue(source, dialogue, root / "mix", 2), result)

    def test_mix_restores_original_only_in_confirmed_target_language_intervals(self):
        rate = SAMPLE_RATE
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = np.full((2 * rate, 2), .25, dtype=np.float32)
            background = np.full_like(original, .05)
            speech = np.zeros_like(original)
            speech[rate // 4:rate // 2] = .1
            for name, wave in (("original", original), ("background", background), ("speech", speech)):
                write_audio(root / f"{name}.wav", wave, "FLOAT")

            source_path, dialogue_path = root / "source.json", root / "dialogue.json"
            source_path.write_text(json.dumps({
                "duration": 2, "source_video": "source.mp4", "source_mix_path": str(root / "original.wav"),
                "source_background_path": str(root / "background.wav"), "metadata": {},
            }))
            dialogue_path.write_text(json.dumps({
                "duration": 2, "audio_policy": "complete_dialogue", "target_speech_path": str(root / "speech.wav"),
                "utterances": [
                    {"id": "translation", "status": "translated", "target_text": "你好",
                     "start": .25, "end": .5, "source_interval": {"start": .3, "end": .6}},
                    {"id": "retained", "status": "preserve_original", "requires_translation": False,
                     "reason": "source_already_in_target_language", "source_interval": {"start": 1.5, "end": 1.8}},
                ],
            }))
            result = mix_dialogue(source_path, dialogue_path, root / "mix", 2)
            retained = read_stereo(result["source_background_path"])
            # Old mixing restored original speech in any gap in the ASR plan.
            np.testing.assert_array_equal(retained[:int(1.5 * rate)], background[:int(1.5 * rate)])
            np.testing.assert_array_equal(retained[int(1.8 * rate):], background[int(1.8 * rate):])
            np.testing.assert_array_equal(retained[int(1.65 * rate)], original[int(1.65 * rate)])
            self.assertEqual(retained[int(1.5 * rate), 0], background[0, 0])
            self.assertGreater(retained[int(1.52 * rate), 0], background[0, 0])
            self.assertLess(retained[int(1.52 * rate), 0], original[0, 0])
            mixed = read_stereo(result["mixed_audio_path"])
            self.assertAlmostEqual(mixed[int(.28 * rate), 0], .15, places=4)
            self.assertEqual(result["metadata"]["background_balance"]["min_gain_db"], 0.)
            actual_speech = read_stereo(result["target_speech_path"])
            np.testing.assert_array_equal(actual_speech, speech)

    def test_word_timings_allow_retaining_confirmed_dialogue_in_a_shared_pause(self):
        rows = [{"source_interval": {"start": .1, "end": .9},
                 "words": [{"start": .1, "end": .25}, {"start": .75, "end": .9}]}]
        target = np.zeros((1000, 2), dtype=np.float32)
        target[100:280] = .2
        target[680:900] = .2
        protected = translated_source_spans(rows, 1000, 1000)
        self.assertEqual(protected, [(100, 250), (750, 900)])
        retained = [{"id": "original", "source_interval": {"start": .4, "end": .6}}]
        self.assertEqual(unsafe_retained_dialogue(target, retained, protected, 1000), [])

    def test_overlap_and_silent_reference_are_not_guessed(self):
        voice = np.full((1000, 2), .1, dtype=np.float32)
        reference = np.full_like(voice, .2)
        rows = [{"id": str(i), "start": start, "end": end,
                 "source_interval": {"start": start, "end": end}}
                for i, (start, end) in enumerate(((.1, .5), (.4, .8)))]
        adjusted, levels = match_translated_dialogue_level(voice, reference, rows, rate=1000)
        np.testing.assert_array_equal(adjusted, voice)
        self.assertEqual(levels, [])
        adjusted, levels = match_translated_dialogue_level(voice, np.zeros_like(voice), rows[:1], rate=1000)
        np.testing.assert_array_equal(adjusted, voice)
        self.assertEqual(levels, [])

    def test_short_lines_match_the_full_upward_or_downward_loudness_difference(self):
        rate = SAMPLE_RATE
        rows = [{"id": "short", "start": .02, "end": .025,
                 "source_interval": {"start": .01, "end": .015}}]
        for source_level, target_level in ((.1, .05), (.05, .1), (.4, .01), (.01, .4)):
            with self.subTest(source=source_level, target=target_level):
                voice, reference = np.zeros((rate, 2), dtype=np.float32), np.zeros((rate, 2), dtype=np.float32)
                tone = np.sin(2 * np.pi * 1000 * np.arange(round(.005 * rate)) / rate)[:, None]
                voice[round(.02 * rate):round(.025 * rate)] = target_level * tone
                reference[round(.01 * rate):round(.015 * rate)] = source_level * tone
                adjusted, levels = match_translated_dialogue_level(voice, reference, rows, rate=rate)
                expected_db = 20 * np.log10(source_level / target_level)
                np.testing.assert_allclose(adjusted, voice * 10 ** (expected_db / 20), atol=1e-7)
                self.assertAlmostEqual(levels[0]["requested_gain_db"], 20 * np.log10(source_level / target_level), places=5)
                self.assertEqual(levels[0]["measurement"], "k_weighted_short_window")

    def test_quiet_valid_speech_is_not_stopped_by_a_fixed_gain_ceiling(self):
        rate = SAMPLE_RATE
        tone = np.repeat(np.sin(2 * np.pi * 1000 * np.arange(rate) / rate)[:, None], 2, axis=1).astype(np.float32)
        rows = [{"id": "line", "start": 0., "end": 1., "source_interval": {"start": 0., "end": 1.}}]
        target, reference = .01 * tone, .08 * tone
        calibrated, levels = match_translated_dialogue_level(target, reference, rows)
        self.assertGreater(levels[0]["gain_db"], 6.)
        self.assertAlmostEqual(levels[0]["gain_db"], levels[0]["requested_gain_db"], places=6)
        np.testing.assert_allclose(calibrated, reference, atol=1e-7)
        # Invalid loudness is still not a request to amplify silence or noise.
        for invalid in (np.zeros_like(target), target * 1e-6):
            unchanged, gains = match_translated_dialogue_level(invalid, reference, rows)
            np.testing.assert_array_equal(unchanged, invalid)
            self.assertEqual(gains, [])

    def test_large_loudness_gain_and_local_peak_control_do_not_attenuate_remote_speech(self):
        rate = SAMPLE_RATE
        tone = np.repeat(np.sin(2 * np.pi * 1000 * np.arange(rate) / rate)[:, None], 2, axis=1).astype(np.float32)
        rows = [{"id": "line", "start": 0., "end": 1., "source_interval": {"start": 0., "end": 1.}}]
        target, reference = .01 * tone, .08 * tone
        target[rate // 4] = (.3, -.15)
        calibrated, levels = match_translated_dialogue_level(target, reference, rows)
        self.assertGreater(levels[0]["gain_db"], 6.)
        background = np.full_like(target, .02)
        mixed, metadata = mix_components(background, calibrated)
        self.assertGreater(metadata["peak_before_gain"], .98)
        self.assertLessEqual(float(np.abs(mixed).max()), .980001)
        np.testing.assert_allclose(mixed[rate // 2:], (background + calibrated)[rate // 2:], atol=1e-7)

    def test_equal_rms_bass_heavy_speech_needs_perceptual_level_compensation(self):
        rate = SAMPLE_RATE
        time = np.arange(rate) / rate
        reference = np.repeat((.02 * np.sin(2 * np.pi * 1000 * time))[:, None], 2, axis=1).astype(np.float32)
        target = np.repeat((.02 * np.sin(2 * np.pi * 100 * time))[:, None], 2, axis=1).astype(np.float32)
        rows = [{"id": "line", "start": 0., "end": 1., "source_interval": {"start": 0., "end": 1.}}]
        self.assertAlmostEqual(float(np.mean(reference ** 2)), float(np.mean(target ** 2)), places=9)
        calibrated, levels = match_translated_dialogue_level(target, reference, rows)
        self.assertGreater(levels[0]["gain_db"], 1.)
        meter = pyln.Meter(rate)
        self.assertAlmostEqual(meter.integrated_loudness(calibrated), meter.integrated_loudness(reference), places=5)
        self.assertEqual(levels[0]["measurement"], "bs1770_integrated")

    def test_short_window_handles_fractional_sample_time_roundoff(self):
        rate, samples = SAMPLE_RATE, 95
        tone = np.repeat((.05 * np.sin(2 * np.pi * 1000 * np.arange(samples) / rate))[:, None], 2, axis=1).astype(np.float32)
        rows = [{"id": "short", "start": 0., "end": samples / rate,
                 "source_interval": {"start": 0., "end": samples / rate}}]
        calibrated, levels = match_translated_dialogue_level(tone, tone * 1.5, rows)
        np.testing.assert_allclose(calibrated, tone * 1.5, atol=1e-7)
        self.assertEqual(levels[0]["measurement"], "k_weighted_short_window")

    def test_quiet_reference_and_long_pauses_do_not_create_a_gain_spike(self):
        rate = SAMPLE_RATE
        tone = np.repeat((.05 * np.sin(2 * np.pi * 1000 * np.arange(rate) / rate))[:, None], 2, axis=1).astype(np.float32)
        rows = [{"id": "line", "start": 0., "end": 4., "source_interval": {"start": 0., "end": 4.}}]
        reference, target = np.zeros((4 * rate, 2), dtype=np.float32), np.zeros((4 * rate, 2), dtype=np.float32)
        reference[rate // 2:3 * rate // 2], target[2 * rate:3 * rate] = tone, tone
        calibrated, levels = match_translated_dialogue_level(target, reference, rows)
        self.assertAlmostEqual(levels[0]["gain_db"], 0., delta=.25)
        np.testing.assert_array_equal(calibrated[:2 * rate], target[:2 * rate])
        calibrated, levels = match_translated_dialogue_level(target, reference * 1e-6, rows)
        self.assertEqual(levels, [])
        np.testing.assert_array_equal(calibrated, target)

    def test_quiet_synthesis_matches_source_and_leaves_quiet_gaps_untouched(self):
        rate = SAMPLE_RATE
        voice = np.zeros((2 * rate, 2), dtype=np.float32)
        tone = np.sin(2 * np.pi * 1000 * np.arange(rate // 2) / rate)[:, None]
        voice[rate // 2:rate] = .02 * tone
        reference = np.zeros_like(voice)
        reference[rate // 10:6 * rate // 10] = .035 * tone
        rows = [{"id": "line", "start": .5, "end": 1., "source_interval": {"start": .1, "end": .6}}]
        calibrated, levels = match_translated_dialogue_level(voice, reference, rows)
        np.testing.assert_allclose(calibrated[rate // 2:rate], np.repeat(.035 * tone, 2, axis=1), atol=1e-7)
        np.testing.assert_array_equal(calibrated[:rate // 2], voice[:rate // 2])
        np.testing.assert_array_equal(calibrated[rate:], voice[rate:])
        self.assertGreater(levels[0]["gain_db"], 0.)

    def test_original_dialogue_is_rejected_if_it_overlaps_translation(self):
        target = np.zeros((100, 2), dtype=np.float32)
        target[70:80] = .2
        rows = [
            {"id": "translated-window", "source_interval": {"start": .2, "end": .4}},
            {"id": "audible-target", "source_interval": {"start": .7, "end": .8}},
        ]
        unsafe = unsafe_retained_dialogue(target, rows, [(25, 35)], 100)
        self.assertEqual([item["reason"] for item in unsafe],
                         ["overlaps_translated_dialogue", "overlaps_target_waveform"])
