import unittest

import numpy as np
from PIL import Image

from stages.lipsync.geometry import paste_video_back
from stages.postprocess.run import blend_patches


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
            full_patches.append((np.asarray(full), box, box, .8))
            region_patches.append((np.asarray(region), box, box, .8))
        np.testing.assert_array_equal(blend_patches(source, full_patches), blend_patches(source, region_patches))
