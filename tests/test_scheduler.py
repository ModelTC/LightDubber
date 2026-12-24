import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runtime.execution import FunctionCall
from runtime.scheduler import GPU_CALLS, StageClient


class SchedulerRoutingTests(unittest.TestCase):
    def test_dialogue_boundary_verification_uses_resident_gpu(self):
        call = FunctionCall("stages.recognition.boundaries", "run_stage", {})
        self.assertIn((call.module, call.function), GPU_CALLS)
        client = StageClient("test-scheduler")
        with tempfile.TemporaryDirectory() as directory, patch.object(StageClient, "call") as gpu, patch("runtime.scheduler.execute_stage") as cpu:
            client.execute("python", call, Path(directory) / "source_timing.log", {"CUDA_VISIBLE_DEVICES": "0"})
            gpu.assert_called_once_with("python", call)
            cpu.assert_not_called()

    def test_nested_boundary_verification_also_uses_resident_gpu(self):
        call = FunctionCall("stages.recognition.boundaries", "run_stage", {})
        self.assertIn((call.module, call.function), GPU_CALLS)
        client = StageClient("test-scheduler")
        with patch.object(StageClient, "call") as gpu, patch("runtime.scheduler.subprocess.run") as cpu:
            client("python", call, capture=True, check=False)
            gpu.assert_called_once_with("python", call, True, False)
            cpu.assert_not_called()

    def test_standalone_diarization_uses_resident_gpu_instead_of_cpu_subprocess(self):
        call = FunctionCall("stages.recognition.diarization", "run_stage", {"device": "cuda:0"})
        self.assertIn((call.module, call.function), GPU_CALLS)
        client = StageClient("test-scheduler")
        with tempfile.TemporaryDirectory() as directory, patch.object(StageClient, "call") as gpu, patch("runtime.scheduler.execute_stage") as cpu:
            client.execute("python", call, Path(directory) / "diarization.log", {"CUDA_VISIBLE_DEVICES": "0"})
            gpu.assert_called_once_with("python", call)
            cpu.assert_not_called()

    def test_cpu_stage_still_has_no_gpu(self):
        client = StageClient("test-scheduler")
        call = FunctionCall("stages.postprocess.run", "run_stage", {})
        with tempfile.TemporaryDirectory() as directory, patch("runtime.scheduler.execute_stage") as cpu:
            client.execute("python", call, Path(directory) / "compose.log", {"CUDA_VISIBLE_DEVICES": "0"})
            self.assertEqual(cpu.call_args.args[-1]["CUDA_VISIBLE_DEVICES"], "")


if __name__ == "__main__":
    unittest.main()
