"""The public entry point must work before a model environment exists."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.configure import ROOT
from scripts.weights import check_weights


class QuickstartTests(unittest.TestCase):
    def test_digest_detects_corruption_even_if_length_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "weights.json"
            manifest.write_text('{"weights": [3, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"]}')
            with patch("scripts.weights.CHECKSUMS", manifest):
                self.assertEqual(check_weights(root), ["weights"])
                (root / "weights").write_bytes(b"abc")
                self.assertEqual(check_weights(root, verify=True), [])
                (root / "weights").write_bytes(b"bad")
                self.assertTrue(check_weights(root, verify=True))

    def run_cli(self, *args, **env):
        return subprocess.run([sys.executable, str(ROOT / "lightdubber"), *args],
                              env={"PATH": os.environ["PATH"], **env},
                              cwd=tempfile.gettempdir(), capture_output=True, text=True)

    def test_help_does_not_install(self):
        for command in ([], ["setup"], ["start"], ["check"], ["translate"], ["lipsync"]):
            with self.subTest(command=command):
                result = self.run_cli(*command, "--help")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("studio", result.stdout.lower())

    def test_missing_runtime_explains_how_to_install(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.run_cli("start", DUB_RUNTIME=directory, MODEL_DIR=directory)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("./lightdubber setup", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_invalid_device_and_ui_fail_before_download(self):
        for option in (["--gpu", "-1"], ["--gpu", "0,2"], ["--ui", "other"],
                       ["--backend", "cloud", "--ui", "studio"], ["--backend", "cloud", "--download"],
                       ["--low-vram", "--backend", "api"]):
            result = self.run_cli("start", *option)
            self.assertEqual(result.returncode, 2, result.stderr)

    def test_cpu_workbench_needs_only_the_web_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            python = Path(tmp) / "cloud/bin/python"
            python.parent.mkdir(parents=True)
            python.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n")
            python.chmod(0o700)
            (python.parent / "ffprobe").symlink_to(python)
            result = self.run_cli("start", "--backend", "cloud", DUB_RUNTIME=tmp, MODEL_DIR=tmp,
                                  PATH=str(python.parent) + os.pathsep + os.environ["PATH"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("web.cloud:create_app", result.stdout)
            self.assertNotIn("torch", result.stdout)

    def test_lipsync_precision(self):
        import runpy
        cli = runpy.run_path(str(ROOT / "lightdubber"))
        for args, expected in (([], "bf16"), (["--low-vram"], "fp8"),
                               (["--low-vram", "--ui", "studio"], "fp8"),
                               (["--low-vram", "--lipsync-precision", "bf16"], "bf16"),
                               (["--lipsync-precision", "fp8"], "fp8")):
            with self.subTest(args=args), patch("sys.argv", ["lightdubber", "start", *args]):
                self.assertEqual(cli["arguments"]().lipsync_precision, expected)

    def test_video_and_audio_are_not_output_paths(self):
        for options in (["translate", "shot.mp4", "--to", "en", "--output", "shot.mp4"],
                        ["translate", "shot.mp4", "--to", "../en"],
                        ["lipsync", "shot.mp4", "--audio", "voice.mp4", "--output", "voice.mp4"]):
            result = self.run_cli(*options)
            self.assertEqual(result.returncode, 2, result.stderr)

    def test_submit_matches_workbench_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            python = Path(tmp) / "main/bin/python"
            python.parent.mkdir(parents=True)
            python.write_text("""#!/bin/sh
printf '%s\\n' "$@"
while [ "$#" -gt 0 ] && [ "$1" != "--receipt" ]; do shift; done
[ "$#" -ge 2 ] || exit 1
echo '{"result":{"lipsync_report":{"rendered":[{"start":0,"end":1}],"audio_only":[]}}}' > "$2"
""")
            python.chmod(0o755)
            shot = str(Path(tmp) / "shot.mp4")
            result = self.run_cli("lipsync", shot, "--audio", "voice.wav", DUB_RUNTIME=tmp)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--target-audio\nvoice.wav", result.stdout)
            self.assertIn("shot.lipsync.mp4", result.stdout)
            self.assertNotIn("--target-language", result.stdout)
            self.assertTrue(Path(tmp, "shot.lipsync.json").is_file())
            result = self.run_cli("translate", shot, "--to", "en", "--no-sync-lips", DUB_RUNTIME=tmp)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("shot.en.mp4", result.stdout)
            self.assertIn("--no-sync-lips", result.stdout)

    def test_check_offline(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.run_cli("check", DUB_RUNTIME=directory, MODEL_DIR=directory)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("tbdub", result.stderr)
            self.assertIn("Qwen3.5-9B", result.stderr)
            result = self.run_cli("check", "--backend", "api", DUB_RUNTIME=directory, MODEL_DIR=directory)
            self.assertNotIn("Qwen3.5-9B", result.stderr)
            self.assertNotIn("Qwen3-TTS", result.stderr)
            self.assertIn("tbdub", result.stderr)
