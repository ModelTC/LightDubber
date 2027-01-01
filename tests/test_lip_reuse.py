import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.weights import manifest
from stages.lipsync.reuse import remember, render_profile, reuse, segment_key


class LipReuseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.drive = self.root / "speech.wav"
        self.drive.write_bytes(b"take one")
        self.job = {"start_frame": 5, "end_frame": 7, "person_id": "A",
                    "roi_records": [{"frame": i, "bbox": [1, 2, 3, 4]} for i in (5, 6)],
                    "drive_audio_path": str(self.drive)}

    def test_inputs_include_source_speech_identity_face_window_and_renderer(self):
        video = self.root / "clip.mp4"
        video.write_bytes(b"original")
        plan = {"source_video": video, "frames": 25}
        request = {"renderer": "test", "server_url": "local"}
        for name in manifest():
            if name.startswith("tbdub/"):
                (self.root / name).parent.mkdir(exist_ok=True, parents=True)
                (self.root / name).write_bytes(b"model")
        with patch.dict(os.environ, MODEL_DIR=str(self.root), LIGHTX2V_PATH=str(self.root),
                        DUB_FP8_LIPSYNC="1", DUB_KEEP_FINAL_ONLY="0"):
            profile = render_profile(plan, request)
            self.assertTrue(profile)
            for key, value in (("renderer", "v2"), ("server_url", "other")):
                self.assertNotEqual(profile, render_profile(plan, {**request, key: value}))
            video.write_bytes(b"changed!")
            self.assertNotEqual(profile, render_profile(plan, request))
            video.write_bytes(b"original")
            self.assertEqual(profile, render_profile(plan, request))
            with patch.dict(os.environ, DUB_FP8_LIPSYNC="0"):
                self.assertNotEqual(profile, render_profile(plan, request))
            (self.root / "tbdub/tbdub_student.safetensors").write_bytes(b"new model")
            self.assertNotEqual(profile, render_profile(plan, request))
            del os.environ["DUB_FP8_LIPSYNC"]
            self.assertIsNone(render_profile(plan, request))
        first = segment_key(profile, self.job)
        for change in ({"person_id": "B"}, {"start_frame": 4}, {"end_frame": 8}, {"roi_records": []}):
            self.assertNotEqual(first, segment_key(profile, {**self.job, **change}))
        self.drive.write_bytes(b"take two")
        self.assertNotEqual(first, segment_key(profile, self.job))

    def test_same_project_only_and_every_frame_must_match(self):
        output, cache = self.root / "original", self.root / "cache"
        output.mkdir()
        for i in range(2):
            (output / f"{i:06d}.png").write_bytes(b"patch")
        job = {**self.job, "segment_key": segment_key("test", self.job)}
        remember(cache, {**job, "frame_directory": str(output), "task_id": "test", "status": "complete",
                         "frames_rendered": 2, "regions_only": False})
        self.assertIsNone(reuse(self.root / "other", job))
        self.assertIsNone(reuse(cache, {**job, "segment_key": "../cache/" + job["segment_key"]}))
        saved = reuse(cache, {**job, "id": "new"})
        self.assertEqual(saved["id"], "new")
        first = Path(saved["frame_directory"]) / "000000.png"
        self.assertTrue(first.samefile(output / first.name))
        (output / first.name).unlink()
        self.assertTrue(reuse(cache, job))
        first.write_bytes(b"other")
        self.assertIsNone(reuse(cache, job))
        first.unlink()
        self.assertIsNone(reuse(cache, job))
