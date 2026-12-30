import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import serve, serve_gpu
from scripts.services import Services, exclusive_data
from stages.checkpoints import FP8_MANIFEST, FP8_WEIGHTS
from web.store import Settings


class GpuLaunchTests(unittest.TestCase):
    def test_torchrun_can_reap_ranks_after_its_30_second_timeout(self):
        child = Mock(pid=123)
        services = Services(Path("."), {})
        services.children["tbdub"] = child
        sent = []
        seconds = iter(range(100))

        def signal_group(pid, sig):
            self.assertEqual(pid, child.pid)
            if sig == 0:
                return child.poll.call_count <= 30
            sent.append(sig)
            return True

        with patch("scripts.services.time.monotonic", side_effect=lambda: next(seconds)), \
                patch("scripts.services.time.sleep"), patch("scripts.services.signal_group", side_effect=signal_group):
            services.close()
        self.assertEqual(sent, [signal.SIGTERM])
        self.assertEqual(child.poll.call_count, 31)
        child.wait.assert_called_once_with()

    def test_rejects_three_ranks_before_starting_models(self):
        launch = subprocess.run([sys.executable, "-m", "scripts.serve_gpu", "--sp-gpus", "0,1,2"],
                                cwd=serve_gpu.ROOT, capture_output=True, text=True)
        self.assertEqual(launch.returncode, 2)
        self.assertIn("2, 4 or 8 GPUs", launch.stderr)

    def test_lightx2v_http_requires_a_loopback_address(self):
        with patch.dict(os.environ, {"TRANSLATION_URL": "https://translation.example.test/v1",
                                     "LIGHTX2V_BASE_URL": "http://127.0.0.1:8081"}):
            settings = serve.api_settings(translation_model="test")
            self.assertEqual(settings["tts_url"], "http://127.0.0.1:8081")
        with patch.dict(os.environ, {"TRANSLATION_URL": "https://translation.example.test/v1",
                                     "LIGHTX2V_BASE_URL": "http://studio.example.test:8081"}):
            with self.assertRaisesRegex(ValueError, "LightX2V HTTP is allowed only on loopback"):
                serve.api_settings(translation_model="test")

    def test_worker_and_renderer_device_assignment(self):
        for option, ids, backend, overrides, jobs, low_vram in (
            ("--gpu", "2", "qwen3tts", {}, 4, True),
            ("--sp-gpus", "7,6,5,4,3,2,1,0", "qwen3tts", {}, 4, False),
            ("--gpu", "0", "lightx2v", {}, 4, True),
            ("--gpu", "2", "lightx2v", {"DUB_JOBS_PER_GPU": "2", "DUB_LOW_VRAM": "0"}, 2, False),
        ):
            with self.subTest(ids=ids, backend=backend), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                template = json.loads((serve_gpu.ROOT / "config.example.json").read_text())
                for name in ("asr_model", "alignment_model", "diar_model", "sam_audio_model", "tts_model"):
                    if name == "tts_model" and backend == "lightx2v":
                        continue
                    model = root / Path(template[name]).name
                    model.mkdir()
                    (model / FP8_WEIGHTS).touch()
                    (model / FP8_MANIFEST).touch()
                environment = dict(PATH=os.environ["PATH"], DUB_RUN_ROOT=tmp, DUB_FP8_DIR=tmp, DUB_PYTHON=sys.executable,
                                   TTS_PYTHON=sys.executable, TOKENHUB_API_KEY="test", DUB_PORT_BASE="18320",
                                   TBDUB_PORT_BASE="18441", LIGHTX2V_API_KEY="test-studio",
                                   LIGHTX2V_BASE_URL="https://studio.example.test")
                if backend == "lightx2v":
                    environment["TTS_PYTHON"] = str(root / "no-local-tts")
                environment.update(overrides)
                group = ids.split(",")
                data_root = root / "gpu-workers"
                with patch.dict(os.environ, environment, clear=True), patch.object(sys, "argv", ["serve_gpu", option, ids, "--tts-backend", backend]), \
                        patch.object(serve_gpu, "check_ports"), patch.object(serve_gpu, "Services") as services, \
                        patch.object(serve_gpu, "start_models") as renderer:
                    def assert_group_locked():
                        for gpu in group:
                            with self.assertRaises(RuntimeError), exclusive_data(data_root / f"gpu{gpu}" / "data"):
                                pass

                    services.return_value.wait.side_effect = assert_group_locked
                    previous_umask = os.umask(0o077)
                    try:
                        serve_gpu.main()
                    finally:
                        os.umask(previous_umask)

                shared = services.call_args.args[1]
                env = services.return_value.start.call_args.kwargs["env"]
                with patch.dict(os.environ, {**shared, **env}, clear=True):
                    settings = Settings()
                self.assertEqual(settings.gpus, (int(group[0]),))
                self.assertEqual(settings.jobs_per_gpu, jobs)
                expected = str(settings.config.with_name("vram.lock")) if low_vram else None
                self.assertEqual(shared.get("DUB_VRAM_LOCK"), expected)
                settings = json.loads(Path(env["DUB_CONFIG"]).read_text())
                self.assertEqual(settings["tts_backend"], backend)
                self.assertNotIn("LIGHTX2V_API_KEY", settings)
                if backend == "lightx2v":
                    self.assertEqual(env["LIGHTX2V_API_KEY"], "test-studio")
                    self.assertEqual(settings["tts_url"], "https://studio.example.test")
                    self.assertNotIn("tts_model", settings)
                else:
                    self.assertNotIn("LIGHTX2V_API_KEY", env)
                port = 18441 + 2 * int(group[0])
                self.assertEqual(renderer.call_args.args[3], [(ids, port, port + 1)])
                config = renderer.call_args.kwargs["tbdub_config"]
                settings = json.loads(config.read_text())
                self.assertEqual(settings["dit_quant_scheme"], "fp8-triton")
                self.assertEqual(settings["tbdub_projection_scheme"], "fp8-triton")
                if len(group) > 1:
                    self.assertEqual(settings["parallel"]["seq_p_size"], len(group))
                else:
                    self.assertNotIn("parallel", settings)

                shell_env = dict(os.environ, GPU_ID=ids, PYTHON_BIN="echo", LIGHTX2V_PATH=str(root),
                                 MODEL_PATH=tmp, CONFIG_PATH=str(config))
                command = subprocess.check_output(["bash", serve_gpu.ROOT / "scripts/serve_lipsync.sh"],
                                                  env=shell_env, text=True).split()
                self.assertEqual(command.count("lightx2v.server"), 1)
                self.assertEqual("torch.distributed.run" in command, len(group) > 1)
                if len(group) > 1:
                    self.assertIn(f"--nproc_per_node={len(group)}", command)
