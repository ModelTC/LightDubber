import json
import shutil
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import av
import cv2
import numpy as np

from stages.prepare.run import run_stage as prepare
from stages.prepare.utils import probe
from stages.postprocess.run import compose, index_jobs, model_timeline_frames, native_delta


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def timestamps(path):
    with av.open(str(path)) as container:
        return [frame.pts * frame.time_base for frame in container.decode(video=0)]


def fixture(root, rate="30", *, vfr=False, rotate=False, seconds=1, audio_seconds=1.4, max_side=0):
    source, audio = root / "original.mp4", root / "target.wav"
    base = root / "encoded.mp4" if rotate else source
    args = ["-f", "lavfi", "-i", f"testsrc2=s=160x96:r={rate}:d={seconds}"]
    if vfr:
        args += ["-vf", "setpts=PTS+gte(N\,10)*0.2/TB", "-vsync", "vfr"]
    ffmpeg(*args, "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", base)
    if rotate:
        ffmpeg("-i", base, "-c", "copy", "-metadata:s:v:0", "rotate=90", source)
        if not any(row.get("rotation") == 90 for row in probe(source)["streams"][0].get("side_data_list", [])):
            # FFmpeg 8 moved display rotation from output metadata to an input option.
            ffmpeg("-display_rotation:v:0", "90", "-i", base, "-c", "copy", source)
        assert any(row.get("rotation") == 90 for row in probe(source)["streams"][0].get("side_data_list", []))
    ffmpeg("-f", "lavfi", "-i", f"sine=frequency=440:duration={audio_seconds}", audio)
    prepared = prepare(video=source, work_dir=root / "work", video_only=True, target_audio=audio, max_side=max_side)
    working = prepared["working_video"]
    info = next(row for row in prepared["working"]["streams"] if row["codec_type"] == "video")
    count = int(info["nb_frames"])
    timeline = {"source_video": working, "target_audio_path": str(audio), "fps": 25, "frames": count}
    return source, audio, timeline


def rendered(root, timeline):
    cap = cv2.VideoCapture(timeline["source_video"])
    directory = root / "regions"
    directory.mkdir()
    records = []
    index = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        box = [20, 20, 44, 44]
        patch = frame[20:44, 20:44].copy()
        patch[5:19, 5:19, 1] = np.minimum(patch[5:19, 5:19, 1].astype(int) + 20, 255)
        cv2.imwrite(str(directory / f"{index:06d}.png"), patch)
        records.append({"frame": index, "bbox": box})
        index += 1
    cap.release()
    job = {"id": "face", "action": "lipsync", "start_frame": 0, "end_frame": index,
           "edit_start_frame": 0, "edit_end_frame": index, "drive_guard_seconds": 0,
           "source_interval": {"start": 0, "end": index / 25},
           "target_interval": {"start": 0, "end": index / 25}}
    plan = {**timeline, "jobs": [job]}
    manifest = {**timeline, "status": "complete", "jobs": [
        {**job, "status": "complete", "frames_rendered": index,
         "roi_records": records, "frame_directory": str(directory), "regions_only": True}]}
    return plan, manifest


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class NativeCompositionTests(unittest.TestCase):
    def test_standalone_pasteback_includes_pauses_only_inside_bound_face_window(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, _, timeline = fixture(root)
            plan, manifest = rendered(root, timeline)
            plan["jobs"][0].update(edit_start_frame=2, edit_end_frame=19, source_interval=None,
                                   target_speech_intervals=[{"start": 0.2, "end": 0.4}])
            self.assertEqual([i for i, patches in enumerate(index_jobs(plan, manifest)) if patches],
                             list(range(5, 10)))
            plan["output_mode"] = "lipsync"
            self.assertEqual([i for i, patches in enumerate(index_jobs(plan, manifest)) if patches],
                             list(range(2, 19)))

    def test_explicit_lipsync_mode_keeps_legacy_plan_face_through_pauses(self):
        from stages.postprocess.run import load_patches
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, timeline = fixture(root)
            plan, manifest = rendered(root, timeline)
            plan["jobs"][0].update(source_interval=None,
                                   target_speech_intervals=[{"start": .2, "end": .4}])
            with patch("stages.postprocess.run.load_patches", wraps=load_patches) as loader:
                result = compose(plan, manifest, root / "full-window.mp4",
                                 original_video=source, output_mode="lipsync")
                used = {Path(call.args[0][0][0]).name for call in loader.call_args_list}
                self.assertIn("000003.png", used, "The generated face must not disappear during a pause")
                self.assertEqual(result["output_mode"], "lipsync")
            with patch("stages.postprocess.run.load_patches", wraps=load_patches) as loader:
                compose(plan, manifest, root / "speech-only.mp4", original_video=source, output_mode="dubbing")
                used = {Path(call.args[0][0][0]).name for call in loader.call_args_list}
                self.assertNotIn("000003.png", used, "Dubbing keeps its original speech-only edit windows")
            with self.assertRaises(ValueError):
                compose({**plan, "output_mode": "dubbing"}, manifest, root / "invalid.mp4",
                        original_video=source, output_mode="lipsync")
            with self.assertRaises(ValueError):
                compose(plan, manifest, root / "speech-only.mp4", original_video=source, output_mode="lipsync")

    def test_model_timeline_flush_keeps_actual_last_frame_with_a_start_offset(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "offset.mp4"
            ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x96:r=25:d=1",
                   "-c:v", "libx264", "-output_ts_offset", "0.023", source)
            with av.open(str(source)) as container:
                original = list(container.decode(video=0))
            self.assertGreater(original[0].pts, 0)
            with av.open(str(source)) as container:
                frames = list(model_timeline_frames(container, container.streams.video[0], Fraction(25), 25))
            self.assertEqual(len(frames), 25)
            self.assertEqual(frames[-1][1], Fraction(24, 25))
            np.testing.assert_array_equal(frames[-1][0].to_ndarray(format="bgr24"),
                                          original[-1].to_ndarray(format="bgr24"))
            with av.open(str(source)) as container:
                with self.assertRaisesRegex(ValueError, "cannot fill model timeline"):
                    list(model_timeline_frames(container, container.streams.video[0], Fraction(25), 26))

    def test_video_offset_from_audio_keeps_every_prepared_frame_aligned(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "offset-with-audio.mp4"
            ffmpeg("-itsoffset", "0.031", "-f", "lavfi", "-i",
                   "testsrc2=s=160x96:r=24000/1001:d=4", "-f", "lavfi", "-i",
                   "sine=frequency=440:duration=4.1", "-map", "0:v:0", "-map", "1:a:0",
                   "-vf", r"setpts=PTS+gte(N\,20)*0.01/TB",
                   "-c:v", "libx264", "-crf", "0", "-fps_mode", "passthrough",
                   "-enc_time_base", "1:12288", "-video_track_timescale", "12288",
                   "-c:a", "aac", source)
            with av.open(str(source)) as container:
                self.assertGreater(container.streams.video[0].start_time, 0)
                self.assertEqual(container.start_time, 0)
            prepared = prepare(video=source, work_dir=root / "work")
            cap = cv2.VideoCapture(str(prepared["working_video"]))
            expected = []
            while True:
                valid, frame = cap.read()
                if not valid:
                    break
                expected.append(frame)
            cap.release()
            with av.open(str(source)) as container:
                actual = list(model_timeline_frames(container, container.streams.video[0],
                                                    Fraction(25), len(expected)))
            self.assertEqual(len(actual), len(expected))
            for index, ((frame, stamp, _), reference) in enumerate(zip(actual, expected)):
                np.testing.assert_array_equal(frame.to_ndarray(format="bgr24"), reference,
                                              err_msg=f"Source and inference differ at frame {index}")
                self.assertEqual(stamp, Fraction(index, 25))

    def test_delta_preserves_untouched_pixels_and_works_at_original_resolution(self):
        rng = np.random.default_rng(4)
        working = rng.integers(20, 200, (24, 32, 3), dtype=np.uint8)
        edited = working.copy()
        edited[8:16, 12:20] += 10
        delta = native_delta(working, edited, working.shape)
        np.testing.assert_array_equal(delta[:8], 0)
        np.testing.assert_array_equal(delta[8:16, 12:20], 10)
        scaled = native_delta(working, edited, (48, 64, 3))
        self.assertEqual(scaled.shape, (48, 64, 3))
        np.testing.assert_array_equal(scaled[:12], 0)

    def test_cfr_fractional_vfr_and_rotation_use_the_model_clock(self):
        for rate, vfr, rotate in [("25", False, False), ("30", False, False),
                                   ("30000/1001", False, False), ("30", True, False),
                                   ("30", False, True)]:
            with self.subTest(rate=rate, vfr=vfr, rotate=rotate), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source, _, timeline = fixture(root, rate, vfr=vfr, rotate=rotate)
                plan, manifest = rendered(root, timeline)
                out = root / "final.mp4"
                result = compose(plan, manifest, out, original_video=source)
                limit = Fraction(timeline["frames"], 25)
                expected = [Fraction(i, 25) for i in range(timeline["frames"])]
                actual = timestamps(out)
                self.assertEqual(len(actual), len(expected))
                for a, b in zip(actual, expected):
                    self.assertLess(abs(float(a - b)), 1e-4)
                work = cv2.VideoCapture(timeline["source_video"])
                reference = []
                while True:
                    ok, frame = work.read()
                    if not ok:
                        break
                    reference.append(frame)
                work.release()
                final = cv2.VideoCapture(str(out))
                for index in range(len(expected)):
                    valid, frame = final.read()
                    self.assertTrue(valid)
                    self.assertEqual(frame.shape, reference[index].shape)
                    distances = [np.mean((frame[:, 75:].astype(float) - reference[i][:, 75:]) ** 2)
                                 for i in range(max(0,index-1),min(len(reference),index+2))]
                    expected_error = np.mean((frame[:, 75:].astype(float) - reference[index][:, 75:]) ** 2)
                    self.assertLessEqual(expected_error, min(distances) + 1e-9,
                                         "Each output must use the corresponding 25fps source frame")
                final.release()
                self.assertEqual(result["frame_rate"], "25")
                self.assertEqual(result["timeline_policy"], "model_25fps")
                self.assertEqual(result["frames"], len(expected))
                # Cached results are valid only for identical original/plan/render inputs.
                self.assertEqual(compose(plan, manifest, out, original_video=source), result)
                changed = {**plan, "target_audio_path": "changed.wav"}
                with self.assertRaises(ValueError):
                    compose(changed, manifest, out, original_video=source)

    def test_smaller_model_working_video_does_not_reduce_output_dimensions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, timeline = fixture(root, max_side=80)
            plan, manifest = rendered(root, timeline)
            output = root / "native.mp4"
            compose(plan, manifest, output, original_video=source)
            info = probe(output)["streams"][0]
            self.assertEqual((info["width"], info["height"]), (160, 96))

    def test_shorter_audio_uses_exact_model_clock_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, timeline = fixture(root, seconds=2, audio_seconds=.64)
            plan, manifest = rendered(root, timeline)
            out = root / "final.mp4"
            result = compose(plan, manifest, out, original_video=source)
            stream = next(row for row in probe(out)["streams"] if row["codec_type"] == "video")
            self.assertEqual(Fraction(stream["avg_frame_rate"]), 25)
            self.assertEqual(result["duration"], .64)
            self.assertEqual(result["frames"], 16)

    def test_full_audio_only_does_not_reencode_video(self):
        for rate, seconds in [('30', 1), ('24', 1.1)]:
            with self.subTest(rate=rate), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source, _, timeline = fixture(root, rate=rate, seconds=seconds)
                plan = {**timeline, "jobs": []}
                result = compose(plan, {**timeline, "status": "complete", "jobs": []},
                                 root / "final.mp4", original_video=source)
                self.assertTrue(result["video_stream_copied"])
                def hashes(path):
                    result = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v",
                        "-show_packets", "-show_data_hash", "sha256", "-show_entries", "packet=data_hash",
                        "-of", "json", str(path)])
                    return [row["data_hash"] for row in json.loads(result)["packets"]]
                self.assertEqual(hashes(source), hashes(root / "final.mp4"))


if __name__ == "__main__":
    unittest.main()
