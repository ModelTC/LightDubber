import unittest

import numpy as np
from PIL import Image

from stages.lipsync.geometry import paste_video_back
from stages.postprocess.run import blend_patches, index_jobs


class RenderStorageTest(unittest.TestCase):
    def test_region_files_preserve_composited_pixels(self):
        rng = np.random.default_rng(3)
        source = rng.integers(0, 256, (90, 120, 3), dtype=np.uint8)
        original = Image.fromarray(source)
        full_patches, region_patches = [], []
        for box in ((0, 8, 58, 64), (30, 19, 89, 90)):
            face = Image.fromarray(rng.integers(0, 256, (64, 64, 3), dtype=np.uint8))
            full = paste_video_back([face], [original], [box])[0]
            region = paste_video_back([face], [original], [box], regions_only=True)[0]
            np.testing.assert_array_equal(full.crop(box), region)
            full_patches.append((np.asarray(full), box, box))
            region_patches.append((np.asarray(region), box, box))
        np.testing.assert_array_equal(blend_patches(source, full_patches), blend_patches(source, region_patches))

    def test_indexes_only_speech_frames_without_a_time_fade(self):
        root = {"source_video": "source.mp4", "target_audio_path": "drive.wav", "fps": 25, "frames": 75}
        job = {
            "id": "face", "action": "tbdub", "start_frame": 15, "end_frame": 65,
            "edit_start_frame": 17, "edit_end_frame": 63, "drive_guard_seconds": 0,
            "source_interval": {"start": .8, "end": 1.28},
            "target_interval": {"start": 1.36, "end": 2.4},
        }
        rendered = {
            **job, "status": "complete", "frames_rendered": 50, "frame_directory": "patches",
            "roi_records": [{"frame": frame, "bbox": [0, 0, 20, 20]} for frame in range(15, 65)],
        }
        indexed = index_jobs({**root, "jobs": [job]}, {**root, "status": "complete", "jobs": [rendered]})
        self.assertEqual([i for i, patches in enumerate(indexed) if patches],
                         [*range(20, 32), *range(34, 60)])
        self.assertEqual(indexed[20][0][0].name, "000005.png")

    def test_single_pasted_face_is_used_at_full_strength(self):
        source = np.zeros((4, 4, 3), dtype=np.uint8)
        face = np.full((2, 2, 3), 200, dtype=np.uint8)
        box = (1, 1, 3, 3)
        actual = blend_patches(source, [(face, box, box)])
        expected = source.copy()
        expected[1:3, 1:3] = face
        np.testing.assert_array_equal(actual, expected)
