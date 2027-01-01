import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from stages.lipsync.geometry import paste_video_delta


class AdaptivePasteTest(unittest.TestCase):
    def test_preserve_source_and_interpolate_changes(self):
        frame = Image.new("RGB", (640, 640), (90, 90, 90))
        box = (64, 64, 576, 576)
        ref = np.full((5, 512, 512, 3), 114, np.uint8)
        generated = ref.copy()
        generated[:, 240:272, 240:272] = 144
        weights = np.zeros((2, 32, 32), np.float32)
        weights[1, 14:18, 14:18] = 1
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "generated.paste.npz"
            np.savez(path, reference=ref, weights=weights)
            inputs = (generated, [frame] * 5, [box] * 5, path)
            full = paste_video_delta(*inputs)
            regions = paste_video_delta(*inputs, regions_only=True)
            for output, region in zip(full, regions):
                np.testing.assert_array_equal(output.crop(box), region)
                self.assertEqual(output.getpixel((12, 12)), (90, 90, 90))
                self.assertEqual(region.getpixel((100, 100)), (90, 90, 90))
            self.assertEqual([im.getpixel((256, 256))[0] for im in regions], [120, 120, 123, 129, 135])

    def test_mismatched_reference_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "generated.paste.npz"
            np.savez(path, reference=np.zeros((1, 512, 512, 3), np.uint8), weights=np.zeros((1, 32, 32)))
            with self.assertRaisesRegex(ValueError, "timeline"):
                paste_video_delta([], [], [], path)
