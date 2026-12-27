"""Regression coverage for the stage-owned SAM audio processor and imports."""

import fcntl
import os
import subprocess
import tempfile
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import torch

from runtime import models
from stages.separation.model import SAMSession
from stages.separation.models.sam_audio.processor import SAMAudioProcessor


class SeparationTests(unittest.TestCase):
    def test_model_import_does_not_need_vendor_editable_packages(self):
        code = """
import importlib.abc
import sys
class BlockVendorImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'sam_audio', 'dacvae', 'core'}:
            raise ImportError('Legacy vendor import: ' + fullname)
sys.meta_path.insert(0, BlockVendorImports())
from stages.separation.models.sam_audio import SAMAudio, SAMAudioProcessor
"""
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_separation_waits_for_renderer(self):
        sam = SimpleNamespace(transformer=torch.nn.Identity())
        with tempfile.NamedTemporaryFile() as lock, patch.dict(os.environ, DUB_VRAM_LOCK=lock.name), \
                patch("fcntl.flock", side_effect=[BlockingIOError, None]) as acquire, \
                patch("time.sleep") as wait, patch.object(torch.cuda, "synchronize"), patch.object(torch.cuda, "empty_cache"):
            with models.sam_device(sam, "cuda:0"):
                wait.assert_called_once_with(0.1)
                self.assertEqual(acquire.call_args.args[1], fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_failed_separation_restores_asr_and_releases_renderer(self):
        moves = []

        def module(name):
            return SimpleNamespace(to=lambda device, **kw: moves.append((name, device)))

        asr = SimpleNamespace(model=SimpleNamespace(audio_tower=module("encoder")))
        loaded = {("qwen3_asr",): (asr, None), ("qwen3_aligner",): (module("aligner"), None)}
        sam = SimpleNamespace(transformer=module("sam"))
        with tempfile.NamedTemporaryFile() as lock, patch.dict(os.environ, DUB_VRAM_LOCK=lock.name), \
                patch.object(models, "_models", loaded), patch.object(torch.cuda, "synchronize"), \
                patch.object(torch.cuda, "empty_cache"):
            with self.assertRaisesRegex(RuntimeError, "failed"):
                with models.sam_device(sam, "cuda:0"):
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    raise RuntimeError("failed")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(moves, [("encoder", "cpu"), ("aligner", "cpu"), ("sam", "cuda:0"),
                                 ("sam", "cpu"), ("encoder", "cuda:0"), ("aligner", "cuda:0")])

    def test_stereo_and_dual_mono_windows_keep_their_seeds_and_channels(self):
        batches = []

        def separate(batch, seeds):
            batches.append(seeds)
            target = [audio[0] + seed for audio, seed in zip(batch.audios, seeds, strict=True)]
            return SimpleNamespace(target=target, residual=[-x for x in target])

        processor = SAMAudioProcessor(4, 48000)
        with patch("stages.separation.model.load_sam", return_value=(SimpleNamespace(separate=separate), processor)):
            session = SAMSession(None, None, "cpu")
        session.batch_size = 2
        left = np.arange(16, dtype=np.float32)
        stereo = np.stack([left, left + 1], axis=1)
        mono = np.stack([left, left], axis=1)
        requests = [(stereo, 41, None), (mono, 43, [("+", 0, .1)]),
                    (mono, 45, None), (mono[:5], 47, None), (stereo, 49, [])]
        outputs = session.separate_many(requests, "speech")
        self.assertEqual(batches, [[41, 41], [43, 45], [47]])
        for (audio, seed, _), (target, residual) in zip(requests[:-1], outputs[:-1], strict=True):
            np.testing.assert_array_equal(target, audio + seed)
            np.testing.assert_array_equal(residual, -(audio + seed))
        np.testing.assert_array_equal(outputs[-1][0], np.zeros_like(stereo))
        np.testing.assert_array_equal(outputs[-1][1], stereo)

    def test_anchor_indices_and_padding_keep_audio_timeline(self):
        processor = SAMAudioProcessor(1920, 48000)
        first = torch.linspace(-.5, .5, 96000).repeat(2, 1)
        second = torch.ones(1, 48001)
        batch = processor(audios=[first, second], descriptions=['speech', 'speech'],
                          anchors=[[('+', .5, 1.5)], []]).to('cpu')
        self.assertEqual(batch.sizes.tolist(), [50., 26.])
        self.assertEqual(batch.wav_sizes.tolist(), [96000, 48001])
        self.assertTrue(torch.equal(batch.audios[0, 0], first[0]))
        self.assertEqual(batch.anchor_ids.tolist(), [[0, 3, 1], [0, 3, 3]])
        self.assertTrue(torch.all(batch.anchor_alignment[0, 13:38] == 2))
        self.assertTrue(torch.all(batch.anchor_alignment[1, :26] == 0))
        self.assertTrue(torch.all(batch.anchor_alignment[1, 26:] == 1))
        self.assertEqual(batch.audio_pad_mask.sum(dim=1).tolist(), [50, 26])


if __name__ == '__main__':
    unittest.main()
