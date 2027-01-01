import json
import tempfile
import unittest
import wave
from pathlib import Path

from stages.speech.soundtrack import bind_cues, run_stage


class SoundtrackBindingTest(unittest.TestCase):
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

    def test_long_translation_keeps_last_word_and_scales_both_audio_tracks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "audio").mkdir()
            plan, audio, subs = root / "plan.json", root / "mix.wav", root / "subs.jsonl"
            plan.write_text(json.dumps(dict(frames=2250, fps=25, utterances=[
                dict(id="line", start=89, end=90, speaker_id="A", human_speech=True, person_id="face")])))
            with wave.open(str(audio), "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", ""))
                wav.writeframes(bytes(90 * 16000 * 2) + b"\xff\x1f" * 7200)
            subs.write_text(json.dumps(dict(start=90, end=90.45, text="last")))
            run_stage(plan=plan, output_dir=root, source_language="zh", target_language="en",
                      audio=audio, subtitles=subs)
            result = json.loads((root / "speech/dialogue.json").read_text())
            cue, = result["subtitle_cues"]
            self.assertAlmostEqual(cue["start"], 90 / 1.005)
            self.assertAlmostEqual(cue["end"], 90)
            self.assertEqual(result["utterances"][0]["target_text"], "last")
            for name in ("drive.wav", "soundtrack.wav"):
                with wave.open(str(root / "speech" / name)) as wav:
                    self.assertEqual(wav.getnframes(), 90 * wav.getframerate())
                    wav.setpos(int(89.8 * wav.getframerate()))
                    self.assertTrue(any(wav.readframes(400)))

    def test_existing_mix_and_subtitles_keep_source_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "audio").mkdir()
            plan = root / "plan.json"
            plan.write_text(json.dumps(dict(frames=25, fps=25, utterances=[
                dict(id="line", start=0, end=1, speaker_id="A", human_speech=True, person_id="face")])))
            audio = root / "mix.wav"
            with wave.open(str(audio), "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", ""))
                wav.writeframes(bytes(32000))
            subs = root / "subs.jsonl"
            subs.write_text(json.dumps(dict(start=.2, end=.8, text="hello")))
            args = dict(plan=plan, output_dir=root, source_language="zh", target_language="en",
                        audio=audio, subtitles=subs)
            run_stage(**args)
            result = json.loads((root / "speech/dialogue.json").read_text())
            self.assertEqual(result["subtitle_cues"][0]["start"], .2)
            self.assertEqual(result["utterances"][0]["person_id"], "face")
            mix = json.loads((root / "audio/audio_mix.json").read_text())
            with wave.open(mix["mixed_audio_path"]) as wav:
                self.assertEqual((wav.getnchannels(), wav.getnframes()), (2, 48000))
            subs.write_text("")
            with self.assertRaisesRegex(ValueError, "No translation subtitles"):
                run_stage(**args)
            subs.write_text(json.dumps(dict(start=.2, end=2, text="hello")))
            with self.assertRaisesRegex(ValueError, "Invalid subtitle"):
                run_stage(**args)
            plan.write_text(json.dumps(dict(frames=50, fps=25, utterances=[])))
            with self.assertRaisesRegex(ValueError, "duration mismatch"):
                run_stage(**args)

    def test_only_composited_frames_count_as_rendered(self):
        from stages.postprocess.intervals import intervals, lip_report

        edited = intervals([False, True, True, False, False, True, False], 10)
        self.assertEqual(edited, [{"start": .1, "end": .3}, {"start": .5, "end": .6}])
        plan = {"frames": 7, "fps": 10, "jobs": [
            {"action": "audio_only", "reason": "unbound_speaker", "target_interval": {"start": .3, "end": .5}},
            {"action": "render", "target_interval": {"start": .5, "end": .7}},
        ]}
        report = lip_report({"duration": .7, "rendered": edited}, plan, [{"start": .1, "end": .7}])
        self.assertEqual(report["rendered"], edited)
        self.assertEqual(report["audio_only"], [
            {"start": .3, "end": .5, "reason": "unbound_speaker"},
            {"start": .6, "end": .7, "reason": "unmatched_speaker_or_face"},
        ])

    def test_track_gaps_distinguish_a_cut_from_a_gap_in_the_same_shot(self):
        from stages.postprocess.intervals import lip_report

        def gap(person, shot, start):
            return dict(action="audio_only", reason="missing_core_face_track", shot_id=shot, person_id=person,
                        utterance_id="1", target_interval={"start": start, "end": start + .1})

        plan = {"frames": 5, "fps": 10, "matching": {"accepted_replacement_ids": ["1"]}, "jobs": [
            gap("a", "first", 0), gap("a", "second", .1), gap("b", "second", .2),
            dict(action="tbdub", shot_id="second", person_id="a", utterance_ids=["1"]),
        ]}
        report = lip_report({"duration": .5, "frames": 5, "rendered": [{"start": .3, "end": .5}]}, plan, [])
        self.assertEqual([span.get("context") for span in report["audio_only"]], ["shot_change", "tracking_failed", None])
        self.assertTrue(all(span["reason"] == "missing_core_face_track" for span in report["audio_only"]))
        self.assertEqual(report["rendered_frames"], 2)
        self.assertEqual(report["lines"], {"dubbed": 1, "full": 0, "partial": 1})

    def test_audio_delivery_keeps_unmatched_voice_and_subtitles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan, audio, subs = root / "plan.json", root / "mix.wav", root / "subs.jsonl"
            plan.write_text(json.dumps(dict(frames=25, fps=25, utterances=[])))
            with wave.open(str(audio), "wb") as wav:
                wav.setparams((2, 2, 48000, 0, "NONE", ""))
                wav.writeframes(b"\x00\x04\x00\x08" * 48000)
            cue = dict(start=.2, end=.9, text="Off screen")
            subs.write_text(json.dumps(cue))
            run_stage(plan=plan, output_dir=root, source_language="zh", target_language="en",
                      audio=audio, subtitles=subs, audio_only=True)
            with wave.open(str(root / "speech/soundtrack.wav")) as mixed:
                self.assertEqual(mixed.readframes(48000), b"\x00\x04\x00\x08" * 48000)
            self.assertEqual(json.loads((root / "speech/dialogue.json").read_text())["subtitle_cues"], [cue])
