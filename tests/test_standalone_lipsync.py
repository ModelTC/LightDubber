import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from runtime.utils import read_json, write_json
from stages.lipsync.standalone import active_frames, visible_windows, run_stage
from stages.prepare.run import run_stage as prepare_video


class StandalonePlanTests(unittest.TestCase):
    def test_edit_windows_stop_at_silence_missing_faces_ambiguity_and_cuts(self):
        def track(name, frames):
            return {"id": name, "frames": frames, "bboxes": [[0, 0, 32, 32]] * len(frames)}
        vision = {"fps": 25, "frames": 8,
                  "tracks": [track("first", [0, 1, 2, 4, 5]), track("second", [5]), track("after_cut", [6, 7])]}
        windows = visible_windows(vision, [True, True, False, True, True, True, True, True])
        self.assertEqual([(a, b) for a, b, _ in windows], [(0, 2), (4, 5), (6, 8)])
        self.assertFalse(active_frames(np.zeros(640 * 8, dtype="<i2")).any())

    def test_muted_video_uses_supplied_soundtrack_and_checks_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video, audio = root / "muted.mp4", root / "audio.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=64x64:rate=25",
                            "-t", "1", "-an", str(video)], check=True)
            prepared = prepare_video(video=video, work_dir=root / "work", video_only=True)
            vision, plan = root / "vision.json", root / "render_plan.json"
            write_json(vision, {"frames": 25, "fps": 25, "video_path": prepared["working_video"], "tracks": []})
            for duration in (0.9, 2.0):
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220",
                                "-t", str(duration), str(audio)], check=True)
                if duration == 2.0:
                    with self.assertRaisesRegex(ValueError, "duration"):
                        run_stage(vision=vision, audio=audio, output=plan)
                else:
                    run_stage(vision=vision, audio=audio, output=plan)
                    saved = read_json(plan)
                    self.assertEqual(saved["jobs"], [])
                    self.assertTrue(Path(saved["target_audio_path"]).is_file())
