import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from runtime.utils import read_json, write_json
from stages.lipsync.speaker_binding import bind_replacement
from stages.lipsync.standalone import active_frames, visible_windows, run_stage
from stages.postprocess.run import index_jobs
from stages.prepare.run import run_stage as prepare_video
from stages.speakers.identity import normalize_tracks


class StandalonePlanTests(unittest.TestCase):
    def test_inference_crosses_pauses_but_stops_at_missing_faces_ambiguity_and_cuts(self):
        def track(name, frames):
            return {"id": name, "frames": frames, "bboxes": [[0, 0, 32, 32]] * len(frames)}
        vision = {"fps": 25, "frames": 8,
                  "tracks": [track("first", [0, 1, 2, 3, 5]), track("second", [5]), track("after_cut", [6, 7])]}
        windows = list(visible_windows(vision, [True, True, False, True, True, True, True, True]))
        self.assertEqual([(a, b) for a, b, _, _ in windows], [(0, 4), (6, 8)])
        self.assertEqual(windows[0][3], [{"start": 0, "end": .08}, {"start": .12, "end": .16}])
        self.assertFalse(active_frames(np.zeros(640 * 8, dtype="<i2")).any())

    def test_only_confirmed_face_can_resolve_competing_track(self):
        def track(name):
            return {"id": name, "frames": [0, 1], "bboxes": [[0, 0, 32, 32]] * 2}
        vision = {"fps": 25, "frames": 2, "video_path": "video.mp4",
                  "tracks": [track("speaker"), track("competing")]}
        for confirmed, expected in [({"speaker"}, [(0, 2)]), ({"speaker", "competing"}, []), (set(), [])]:
            with self.subTest(confirmed=confirmed), patch(
                "stages.lipsync.standalone.confirm_ambiguous_tracks", return_value=confirmed
            ):
                windows = visible_windows(vision, [True, True], "landmarker.task")
                self.assertEqual([(start, end) for start, end, _, _ in windows], expected)

    def test_drives_keep_pause_audio_and_plan_selects_full_window_pasteback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, vision, plan = root / "source.wav", root / "vision.json", root / "plan.json"
            samples = np.arange(6 * 640, dtype="<i2")
            with wave.open(str(source), "wb") as speech:
                speech.setparams((1, 2, 16000, len(samples), "NONE", "not compressed"))
                speech.writeframes(samples.tobytes())
            write_json(vision, {"fps": 25, "frames": 6, "video_path": "video.mp4",
                                "tracks": [{"id": "face", "frames": list(range(6)),
                                            "bboxes": [[0, 0, 32, 32]] * 6}]})
            with patch("stages.lipsync.standalone.active_frames", return_value=[True, True, False, False, True, True]):
                run_stage(vision=vision, audio=source, output=plan)
            planned = read_json(plan)
            self.assertEqual(planned["output_mode"], "lipsync")
            self.assertFalse(planned["timed"])
            (job,) = planned["jobs"]
            self.assertEqual(job["target_speech_intervals"],
                             [{"start": 0, "end": .08}, {"start": .16, "end": .24}])
            with wave.open(job["drive_audio_path"]) as drive:
                np.testing.assert_array_equal(np.frombuffer(drive.readframes(drive.getnframes()), dtype="<i2"), samples)

    def test_continuous_inference_remains_bounded(self):
        frames = 380
        vision = {"fps": 25, "frames": frames,
                  "tracks": [{"id": "face", "frames": list(range(frames)), "bboxes": [[0, 0, 32, 32]] * frames}]}
        self.assertEqual([(a, b) for a, b, _, _ in visible_windows(vision, [True] * frames)],
                         [(0, 375), (375, 380)])

    def test_binds_renumbered_voices_across_shots_and_ignores_poster(self):
        def track(key, first, last, active):
            frames = list(range(first, last))
            return {"id": key, "shot_id": "second" if first == 50 else "first", "frames": frames,
                    "bboxes": [[0, 0, 32, 32]] * len(frames), "confidence": [.9] * len(frames),
                    "asd_scores": [2 if f in active else -2 for f in frames]}

        def turn(speaker, start, end):
            return {"speaker_id": speaker, "start": start, "end": end}

        vision = {"fps": 25, "frames": 100, "video_path": "video.mp4",
                  "shots": [{"id": "first", "start_frame": 0, "end_frame": 50},
                            {"id": "second", "start_frame": 50, "end_frame": 100}],
                  "tracks": [track("a1", 0, 50, range(25)), track("b", 0, 50, range(25, 50)),
                             track("poster", 10, 50, ()), track("a2", 50, 100, range(50, 75))]}
        # During A's speech, a missed detection leaves B and the poster visible.
        first_track = vision["tracks"][0]
        for field in ("frames", "bboxes", "confidence", "asd_scores"):
            del first_track[field][14:20]
        identity = {"track_to_person": {"a1": "a", "a2": "a", "b": "b", "poster": "poster"},
                    "tracks": vision["tracks"]}
        diarization = {"source": [turn("speaker_0", 0, 1), turn("speaker_1", 1, 2),
                                  turn("speaker_0", 2, 3)],
                       "target": [turn("speaker_1", 0, 1), turn("speaker_0", 1, 2),
                                  turn("speaker_1", 2, 4), turn("speaker_0", 3.2, 3.4)]}
        labels, bindings, _ = bind_replacement(vision, identity, diarization)
        self.assertEqual(bindings, {"speaker_1": "a", "speaker_0": "b"})
        self.assertIsNone(labels[82])

        merged = {"source": [turn("same", 0, 2)],
                  "target": [turn("line1", 0, 1), turn("line2", 1, 2)]}
        labels, people, _ = bind_replacement(vision, identity, merged)
        self.assertEqual([people.get(label) for label in labels], ["a"] * 25 + ["b"] * 25 + [None] * 50)
        self.assertEqual(bind_replacement(vision, identity, merged, timed=True)[1],
                         {"line1": "a", "line2": "b"})

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, value in (("vision", vision), ("identity", identity), ("diarization", diarization)):
                write_json(root / f"{name}.json", value)
            samples = np.ones(100 * 640, dtype="<i2") * 400
            with wave.open(str(root / "audio.wav"), "wb") as audio:
                audio.setparams((1, 2, 16000, len(samples), "NONE", "not compressed"))
                audio.writeframes(samples.tobytes())
            with patch("stages.lipsync.standalone.active_frames", return_value=[True] * 100):
                run_stage(vision=root / "vision.json", audio=root / "audio.wav", output=root / "plan.json",
                          identity=root / "identity.json", diarization=root / "diarization.json")
            plan = read_json(root / "plan.json")
            self.assertEqual([job["person_id"] for job in plan["jobs"]], ["a", "a", "b"])
            first_a, second_a, b = plan["jobs"]
            self.assertEqual(first_a["target_speech_intervals"], [{"start": 0.0, "end": 1.0}])
            self.assertEqual([record["frame"] for record in first_a["roi_records"] if not record["observed"]],
                             list(range(14, 20)))
            self.assertEqual(second_a["target_speech_intervals"],
                             [{"start": 2.0, "end": 3.2}, {"start": 3.4, "end": 4.0}])
            self.assertEqual(b["target_speech_intervals"], [{"start": 1.0, "end": 2.0}])
            self.assertEqual(plan["speaker_binding"]["skipped_speech_frames"], 5)
            # Both faces are visible. Only the speaker gets a patch, never the listener or the overlap.
            rendered = [dict(job, status="complete", frame_directory=job["person_id"],
                             frames_rendered=job["end_frame"] - job["start_frame"]) for job in plan["jobs"]]
            edits = index_jobs(plan, dict(plan, status="complete", jobs=rendered))
            self.assertEqual([[patch[0].parent.name for patch in frame] for frame in edits],
                             [["a"]] * 25 + [["b"]] * 25 + [["a"]] * 30 + [[]] * 5 + [["a"]] * 15)
            with wave.open(first_a["drive_audio_path"]) as audio:
                drive = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
            np.testing.assert_array_equal(drive[:25 * 640], samples[:25 * 640])
            self.assertFalse(drive[25 * 640:].any())

            # A pause within a subtitle can split one voice into two detected turns.
            write_json(root / "diarization.json", {"source": [turn("s", 1, 1.4), turn("s", 1.44, 2)]})
            run_stage(vision=root / "vision.json", audio=root / "audio.wav", output=root / "plan.json",
                      identity=root / "identity.json", diarization=root / "diarization.json",
                      cues=[{"start": 1, "end": 2, "text": "One line."}])
            plan = read_json(root / "plan.json")
            self.assertEqual([job["person_id"] for job in plan["jobs"]], ["b"])
            self.assertEqual(plan["speaker_binding"]["skipped_speech_frames"], 0)

    def test_unmatched_voice_follows_active_faces_by_shot_and_turn(self):
        vision = {"fps": 25, "frames": 100,
                  "shots": [{"start_frame": 0, "end_frame": 25}, {"start_frame": 25, "end_frame": 100}],
                  "tracks": [{"id": "a", "frames": list(range(100)),
                              "asd_scores": [2] * 25 + [-2] * 30 + [2] * 45},
                             {"id": "b", "frames": list(range(100)),
                              "asd_scores": [-2] * 25 + [2] * 30 + [-2] * 20 + [2] * 25}]}
        identity = {"track_to_person": {"a": "left", "b": "right"}, "tracks": vision["tracks"]}
        turns = {"source": [{"speaker_id": "s", "start": 0, "end": 4}],
                 "target": [{"speaker_id": "t", "start": 0, "end": 2},
                            {"speaker_id": "t", "start": 2.2, "end": 3},
                            {"speaker_id": "t", "start": 3.2, "end": 4}]}
        labels, people, report = bind_replacement(vision, identity, turns)
        self.assertEqual([people.get(label) for label in labels],
                         ["left"] * 25 + ["right"] * 25 + [None] * 5 + ["left"] * 20 + [None] * 25)
        self.assertEqual(report["unmatched_target_speakers"], [])
        # The same frame evidence must not rescue overlapping voices or a sub-threshold fragment.
        turns["target"] = [{"speaker_id": "t", "start": 0, "end": 1},
                           {"speaker_id": "other", "start": .28, "end": 1}]
        labels, people, report = bind_replacement(vision, identity, turns)
        self.assertEqual(people, {})
        self.assertEqual(report["unmatched_target_speakers"], ["other", "t"])
        # A supplied cue spanning two different faces stays ambiguous.
        turns["target"] = [{"speaker_id": "cue", "start": 0, "end": 2}]
        self.assertEqual(bind_replacement(vision, identity, turns, timed=True)[1], {})

    def test_longer_subtitle_can_cover_one_complete_short_turn(self):
        frames = list(range(50))
        a = {"id": "a", "frames": frames, "asd_scores": [-1] * 17 + [2] * 14 + [-1] * 19}
        b = {"id": "b", "frames": frames, "asd_scores": [-2] * 50}
        vision = {"fps": 25, "frames": 50, "tracks": [a, b],
                  "shots": [{"start_frame": 0, "end_frame": 50}]}
        identity = {"track_to_person": {"a": "left", "b": "right"}, "tracks": [a, b]}
        source = {"speaker_id": "s", "start": .68, "end": 1.24}
        cue = {"speaker_id": "t", "start": .36, "end": 1.60}
        turns = {"source": [source], "target": [cue]}

        def match():
            return bind_replacement(vision, identity, turns, timed=True)[1]

        self.assertEqual(match(), {"t": "left"})
        self.assertEqual(bind_replacement(vision, identity, turns)[1], {})
        turns["source"].append({"speaker_id": "other", "start": .4, "end": .6})
        self.assertEqual(match(), {})
        turns["source"].pop()
        turns["target"].append({"speaker_id": "other", "start": 1.52, "end": 1.6})
        self.assertEqual(match(), {})
        turns["target"].pop()
        cue["end"] = 1.96
        self.assertEqual(match(), {})
        cue["end"] = 1.60
        b["asd_scores"][38] = 1
        self.assertEqual(match(), {})
        b["asd_scores"][38] = -2
        a["asd_scores"][12] = None
        self.assertEqual(match(), {})
        a["asd_scores"][12] = -1
        vision["shots"] = [{"start_frame": 0, "end_frame": 32}, {"start_frame": 32, "end_frame": 50}]
        self.assertEqual(match(), {})

    def test_untimed_short_reply_needs_an_independent_voice_and_face_match(self):
        frames = list(range(130))
        left = {"id": "a", "frames": frames, "asd_scores": [-2] * len(frames)}
        right = {"id": "b", "frames": frames, "asd_scores": [-2] * len(frames)}
        left["asd_scores"][0:15] = left["asd_scores"][87:102] = [2] * 15
        right["asd_scores"][40:55] = [2] * 15
        shots = [{"start_frame": a, "end_frame": b} for a, b in [(0, 40), (40, 80), (80, 130)]]
        vision = {"fps": 25, "frames": len(frames), "tracks": [left, right], "shots": shots}
        identity = {"track_to_person": {"a": "left", "b": "right"}, "tracks": [left, right]}

        def turn(speaker, start, end):
            return {"speaker_id": speaker, "start": start / 25, "end": end / 25}

        source = [turn("a", 0, 15), turn("b", 40, 55), turn("a", 87, 102)]
        target = [turn("dub", 0, 15), turn("dub", 40, 55), turn("dub", 80, 113)]

        def reply(frame=90):
            labels, people, _ = bind_replacement(vision, identity, {"source": source, "target": target})
            return people.get(labels[frame])

        self.assertEqual(reply(), "left")
        target[0]["speaker_id"] = "different"
        self.assertIsNone(reply())
        target[0]["speaker_id"] = "dub"
        right["asd_scores"][104] = 1
        self.assertIsNone(reply())
        right["asd_scores"][104] = -2
        target.append(turn("dub", 113, 118))
        self.assertIsNone(reply())
        target.pop()
        target[-1]["end"] = 114 / 25
        self.assertIsNone(reply())
        target[-1]["end"] = 113 / 25
        shots[-1:] = [{"start_frame": 80, "end_frame": 111}, {"start_frame": 111, "end_frame": 130}]
        self.assertIsNone(reply())
        shots[-2]["end_frame"] = shots[-1]["start_frame"] = 108
        self.assertEqual(reply(), "left")
        self.assertIsNone(reply(109))

    def test_target_with_conflicting_timing_is_left_unbound(self):
        from stages.lipsync.speaker_binding import replacement_people

        source = ["first"] * 25 + ["second"] * 25
        both = {"first": "person_a", "second": "person_b"}
        self.assertEqual(replacement_people(source, ["one_voice"] * 50, both, 25), {})
        self.assertEqual(replacement_people(source, [None] * 15 + ["new"] * 35, both, 25), {})

    def test_silent_source_keeps_first_person_across_cuts_and_never_switches(self):
        def track(name, shot, start, end):
            return {"id": name, "shot_id": shot, "frames": list(range(start, end)),
                    "bboxes": [[0, 0, 32, 32]] * (end - start), "confidence": [.9] * (end - start)}

        vision = {"frames": 75, "fps": 25, "video_path": "video.mp4",
                  "shots": [{"id": "intro", "start_frame": 0, "end_frame": 25},
                            {"id": "pair", "start_frame": 25, "end_frame": 50},
                            {"id": "other", "start_frame": 50, "end_frame": 75}],
                  "tracks": [track("a1", "intro", 5, 25), track("a2", "pair", 25, 50),
                             track("b1", "pair", 25, 50), track("b2", "other", 50, 75)]}
        identity = {"track_to_person": {"a1": "a", "a2": "a", "b1": "b", "b2": "b"}}
        self.assertEqual(normalize_tracks(vision)[0]["asd_scores"], [None] * 20)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            vision_path, identity_path, diarization_path = (root / name for name in
                                                              ("vision.json", "identity.json", "diarization.json"))
            audio_path = root / "audio.wav"
            with wave.open(str(audio_path), "wb") as audio:
                audio.setparams((1, 2, 16000, 75 * 640, "NONE", "not compressed"))
                audio.writeframes(np.full(75 * 640, 400, dtype="<i2").tobytes())
            write_json(identity_path, identity)
            write_json(vision_path, vision)
            with patch("stages.lipsync.standalone.active_frames", return_value=[True] * 75):
                # A video can lack an audio track entirely.
                plan_path = root / "plan.json"
                run_stage(vision=vision_path, audio=audio_path, output=plan_path, identity=identity_path)
                plan = read_json(plan_path)
                self.assertFalse(plan["timed"])
                self.assertEqual(plan["speaker_binding"], {"mode": "first_visible_person", "person_id": "a",
                                                           "unmatched_target_speakers": [], "skipped_speech_frames": 30})
                self.assertEqual([(job["person_id"], job["start_frame"], job["end_frame"]) for job in plan["jobs"]],
                                 [("a", 5, 25), ("a", 25, 50)])

                # Original speech later in the video must keep the dialogue route active.
                write_json(diarization_path, {"source": [{"speaker_id": "s", "start": 4.0, "end": 5.0}],
                                              "target": []})
                run_stage(vision=vision_path, audio=audio_path, output=plan_path,
                          identity=identity_path, diarization=diarization_path)
                self.assertEqual(read_json(plan_path)["speaker_binding"]["mode"], "timeline_speaker_binding")
                self.assertEqual(read_json(plan_path)["jobs"], [])

                # Simultaneous entrances are ambiguous even if a solo shot follows.
                vision["tracks"].append(track("b0", "intro", 6, 25))
                identity["track_to_person"]["b0"] = "b"
                write_json(identity_path, identity)
                write_json(vision_path, vision)
                write_json(diarization_path, {"source": [], "target": []})
                run_stage(vision=vision_path, audio=audio_path, output=plan_path,
                          identity=identity_path, diarization=diarization_path)
                self.assertEqual(read_json(plan_path)["speaker_binding"]["mode"], "speaker_selection_required")
                self.assertEqual(read_json(plan_path)["jobs"], [])

    def test_muted_video_and_target_audio_stop_at_shorter_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video, audio = root / "muted.mp4", root / "audio.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=64x64:rate=25",
                            "-t", "1", "-an", str(video)], check=True)
            for duration, frames in ((0.6, 15), (1.0, 25), (2.0, 25)):
                with self.subTest(duration=duration):
                    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220",
                                    "-t", str(duration), str(audio)], check=True)
                    prepared = prepare_video(video=video, work_dir=root / f"work-{duration}",
                                             video_only=True, target_audio=audio)
                    track = prepared["working"]["streams"][0]
                    self.assertEqual(int(track["nb_frames"]), frames)
                    vision, plan = root / "vision.json", root / "render_plan.json"
                    write_json(vision, {"frames": frames, "fps": 25, "video_path": prepared["working_video"], "tracks": []})
                    run_stage(vision=vision, audio=audio, output=plan)
                    saved = read_json(plan)
                    self.assertEqual(saved["jobs"], [])
                    self.assertEqual(saved["frames"], frames)
                    audio_duration = float(subprocess.check_output([
                        "ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", saved["target_audio_path"],
                    ]))
                    self.assertAlmostEqual(audio_duration, frames / 25)
