"""Regression tests for packing independent LoCoNet windows."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from stages.speakers.active_speaker import MAX_WINDOW_FRAMES, ScoreWindow, context_pixels_batch, window_batches
from stages.speakers.models.loconet.model import LoCoNetEncoder


class TemporalStem(nn.Module):
    def forward(self, frames):
        signal = frames.mean((1, 2, 3, 4)).reshape(1, 1, -1)
        filtered = F.conv1d(signal, torch.ones(1, 1, 5), padding=2)
        return filtered.reshape(-1, 1, 1).expand(-1, 1, 512)


class ChannelsLastAudio(nn.Module):
    def forward(self, x):
        samples = x.shape[0]
        values = torch.arange(samples * 3 * 8 * 4, dtype=x.dtype).reshape(samples, 3, 8, 4)
        return values.contiguous(memory_format=torch.channels_last)


class LoCoNetBatchTests(unittest.TestCase):
    def test_packed_mixed_lengths_preserve_temporal_boundaries(self):
        model = LoCoNetEncoder.__new__(LoCoNetEncoder)
        nn.Module.__init__(model)
        model.visualFrontend = TemporalStem()
        windows = [torch.full((3, length, 8, 8), value) for length, value in ((2, 1.), (5, 253.), (4, 36.))]
        packed = model.forward_visual_windows(windows)
        for window, result in zip(windows, packed):
            torch.testing.assert_close(result, model.forward_visual_windows([window])[0])

    def test_channels_last_audio_preserves_batch_order(self):
        model = LoCoNetEncoder.__new__(LoCoNetEncoder)
        nn.Module.__init__(model)
        model.audioEncoder = ChannelsLastAudio()
        model.audio_pool = nn.AdaptiveAvgPool1d(1)
        audio = torch.zeros(2, 1, 16, 4)
        expected = model.audioEncoder(audio).mean(-1)[:, :, :4].transpose(1, 2)
        torch.testing.assert_close(model.forward_audio_frontend(audio), expected)

    def test_packed_frame_limit_includes_temporal_padding(self):
        lengths = [1, 7, 10, 25, 98, 250, 250, 499, 500]
        windows = [ScoreWindow({}, 0, n, 0, [], np.arange(n)) for n in reversed(lengths)]
        grouped = list(window_batches(windows))
        self.assertEqual([len(w.frames) for group in grouped for w in group], lengths)
        for group in grouped:
            self.assertLessEqual(len(group), 4)
            frames = 3 * sum(len(w.frames) for w in group) + 2 * (len(group) - 1)
            self.assertLessEqual(frames, 3 * MAX_WINDOW_FRAMES)

    def test_shared_jpeg_and_gaps_are_specific_to_target(self):
        a = {"id": "a", "frames": [0, 1, 2], "bboxes": [[0, 0, 4, 4]] * 3}
        b = {"id": "b", "frames": [0, 2], "bboxes": [[4, 0, 8, 4]] * 2}
        image = np.zeros((4, 8, 3), np.uint8)
        image[:, :4] = 200
        image[:, 4:] = 100
        groups = [([a, b, b], np.arange(3)), ([b, a, a], np.arange(3))]
        with ThreadPoolExecutor(2) as executor, patch.object(cv2, "imread", return_value=image) as read:
            first, second = context_pixels_batch(groups, Path("/frames"), executor)
        self.assertEqual(read.call_count, 3)
        self.assertTrue((first[0] == 200).all())
        self.assertTrue((first[1:, 1] == 0).all())
        self.assertTrue((first[1:, 2] == 100).all())
        self.assertTrue((second[0] == 100).all())
        self.assertTrue((second[1:] == 200).all())
