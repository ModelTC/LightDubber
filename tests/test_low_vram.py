import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from runtime.execution import FunctionCall
from runtime.scheduler import StageClient
from runtime.staged import StagedPool
from scripts.serve import fp8_config


class LowVramTests(unittest.TestCase):
    @patch.dict(os.environ, LIGHTX2V_PATH=".")
    @patch("runtime.staged.start_models")
    @patch("runtime.staged.StagePool")
    def test_only_one_group_is_live(self, engines, start):
        pool = StagedPool({}, "config.json", 0, Path("."))
        asr, sam, tts = Mock(), Mock(), Mock()
        engines.side_effect = [asr, sam, tts]
        for module in ("recognition.run", "speakers.run", "separation.run"):
            pool.call("python", FunctionCall("stages." + module, "run_stage", {}))
        self.assertEqual(asr.call.call_count, 2)
        asr.close.assert_called_once()
        pool.activate("translation")
        sam.close.assert_called_once()
        pool.activate("translation")
        start.assert_called_once()
        self.assertEqual(start.call_args.args[3], [])
        pool.call("python", FunctionCall("stages.speech.model", "qwen_worker", {}))
        start.side_effect = RuntimeError("renderer unavailable")
        with self.assertRaisesRegex(RuntimeError, "renderer unavailable"):
            pool.activate("render")
        tts.close.assert_called_once()
        self.assertIsNone(pool.active)
        self.assertEqual(pool.phase, "idle")

    @patch.dict(os.environ, DUB_STAGED="1")
    @patch("runtime.scheduler.execute_stage", side_effect=RuntimeError("failed"))
    @patch.object(StageClient, "activate")
    def test_render_failure_releases_gpu(self, activate, execute):
        with tempfile.TemporaryDirectory() as directory, self.assertRaisesRegex(RuntimeError, "failed"):
            request = FunctionCall("stages.lipsync.run", "run_stage", {})
            StageClient("test").execute("python", request, Path(directory) / "render.log", {})
        self.assertEqual(activate.call_args_list, [call("render"), call("idle")])

    @patch.dict(os.environ, DUB_STAGED="1")
    @patch("runtime.scheduler.execute_stage")
    @patch.object(StageClient, "activate")
    def test_studio_keeps_translation_until_synthesis(self, activate, execute):
        with tempfile.TemporaryDirectory() as directory:
            client = StageClient("test")
            log = Path(directory) / "speech.log"
            client.execute("python", FunctionCall("workflow.speech", "translate_stage", {}), log, {})
            activate.assert_not_called()
            client.execute("python", FunctionCall("workflow.speech", "synthesize_stage", {}), log, {})
            activate.assert_called_once_with("idle")

    def test_startup_failure_preserves_service_error(self):
        with patch.object(StageClient, "call", return_value=Mock(returncode=1, stderr="translation startup timed out")):
            with self.assertRaisesRegex(RuntimeError, "translation startup timed out"):
                StageClient("test").activate("translation")

    def test_fp8_conversion_and_cache(self):
        import torch
        from safetensors.torch import load_file, save_file
        from scripts.tbdub_fp8 import convert

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            run.mkdir()
            source = root / "tbdub_student.safetensors"
            data = {"out.weight": torch.tensor([[0., 0.], [-2., 1.]]).bfloat16(),
                    "norm.weight": torch.ones(2), "conv.weight": torch.ones(1, 1, 2, 2)}
            save_file(data, source)
            with patch("scripts.serve.subprocess.run", side_effect=lambda args, **kw: convert(*args[-2:])) as build:
                config = json.loads(fp8_config(run, "python", root).read_text())
                fp8_config(run, "python", root)
                build.assert_called_once()
            self.assertEqual(config["dit_quant_scheme"], "fp8-triton")
            weights = load_file(config["dit_quantized_ckpt"])
            self.assertEqual(weights["out.weight"].dtype, torch.float8_e4m3fn)
            restored = weights["out.weight"].float() * weights["out.weight_scale"]
            torch.testing.assert_close(restored, data["out.weight"].float())
            for key in ("norm.weight", "conv.weight"):
                torch.testing.assert_close(weights[key], data[key])


if __name__ == "__main__":
    unittest.main()
