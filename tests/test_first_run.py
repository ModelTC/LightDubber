"""Small public-file fixtures. No network requests outside loopback."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import fetch_weights
from scripts.check_runtime import ROOT
from scripts.weights import manifest


class FirstRunTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.data = b"public-model" * 128
        self.files = {"a": (len(self.data), hashlib.sha256(self.data).hexdigest())}

    def test_uv_bootstrap_respects_package_index_and_hash(self):
        from io import BytesIO
        from scripts.bootstrap import install_uv, uv_url

        listing = b'<a href="../packages/uv.whl#sha256=1">uv</a>'
        with patch.dict(os.environ, UV_DEFAULT_INDEX="https://mirror.invalid/simple"), \
                patch("scripts.bootstrap.urlopen", return_value=BytesIO(listing)) as request:
            self.assertEqual(uv_url("uv.whl"), "https://mirror.invalid/simple/packages/uv.whl#sha256=1")
            request.assert_called_once_with("https://mirror.invalid/simple/uv/", timeout=20)

        with patch("scripts.bootstrap.platform.system", return_value="Linux"), \
                patch("scripts.bootstrap.platform.machine", return_value="x86_64"), \
                patch("scripts.bootstrap.uv_url", return_value="https://mirror.invalid/uv.whl"), \
                patch("scripts.bootstrap.urlopen", return_value=BytesIO(b"not a valid wheel")), \
                self.assertRaisesRegex(SystemExit, "SHA-256"), redirect_stdout(StringIO()):
            install_uv(self.directory, None)
        self.assertFalse((self.directory / "uv").exists())

    def test_progress_distinguishes_warmup_retry_and_quiet_periods(self):
        from runtime.progress import activity, loading, publish, snapshot
        log = self.directory / "speech.log"
        with patch("runtime.progress.time.time", return_value=100):
            publish("tts", 3, 8, log=log)
            with loading("load_tts", log):
                self.assertEqual(activity(log, "speech", 50, now=105)["kind"], "loading")
                with loading("retry", log):
                    self.assertEqual(activity(log, "speech", 50, now=105)["kind"], "retry")
            status = activity(log, "speech", 50, now=290)
            self.assertTrue(status["stale"])
            self.assertEqual(status["elapsed_seconds"], 240)
            self.assertIn("3/8", status["label"])
            self.assertEqual(activity(log, "speech", 110, now=111)["step"], "speech")
            with loading(log=log):
                publish("tts", 4, 8, log=log)
            self.assertEqual(snapshot(log)["done"], 4)

    def test_bad_progress_file_does_not_hide_a_real_error(self):
        from runtime.progress import activity, loading
        log = self.directory / "speech.log"
        for content in ["[]", "{", '{"step": "tts", "at": 100, "total": 8}']:
            log.with_suffix(".progress.json").write_text(content)
            self.assertEqual(activity(log, "speech", 0)["step"], "speech")
        with self.assertRaisesRegex(RuntimeError, "original"):
            with loading(log=self.directory / "missing" / "worker.log"):
                raise RuntimeError("original")

    def test_all_sources_and_language_profiles(self):
        for name in manifest():
            if not name.startswith("insightface/"):
                self.assertIn("://", fetch_weights.source(name, ""))
        self.assertIn("speech_tokenizer/config.json", fetch_weights.source(
            "Qwen3-TTS-12Hz-1.7B-Base/speech_tokenizer/config.json", ""))
        self.assertLess(manifest(False).keys(), manifest().keys())

    def test_file_repair_keeps_good_files(self):
        origin = self.directory / "origin"
        origin.mkdir()
        (origin / "a").write_bytes(self.data)
        target = self.directory / "a"
        target.write_bytes(b"x" * len(self.data))
        with redirect_stdout(StringIO()) as messages:
            fetch_weights.fetch(self.directory, self.files, mirror=str(origin))
            self.assertEqual(target.read_bytes(), self.data)
            before = target.stat()
            (origin / "a").unlink()
            fetch_weights.fetch(self.directory, self.files, mirror=str(origin))
        self.assertEqual(target.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertIn("1/1", messages.getvalue())
        self.assertIn("verified", messages.getvalue())

    def test_resume_when_range_is_supported_or_ignored(self):
        calls, data = [], self.data

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append(self.headers.get("Range"))
                partial = len(calls) == 1
                self.send_response(206 if partial else 200)
                if partial:
                    self.send_header("Content-Range", f"bytes 30-{len(data)-1}/{len(data)}")
                self.end_headers()
                self.wfile.write(data[30:] if partial else data)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for _ in range(2):
            (self.directory / "a.part").write_bytes(data[:30])
            with redirect_stdout(StringIO()):
                fetch_weights.fetch(self.directory, self.files, mirror=f"http://127.0.0.1:{server.server_port}")
            self.assertEqual((self.directory / "a").read_bytes(), data)
            (self.directory / "a").unlink()
        self.assertEqual(calls, ["bytes=30-", "bytes=30-"])

    def test_failed_repair_preserves_original(self):
        target = self.directory / "a"
        target.write_bytes(b"old")
        source = self.directory / "source"
        source.mkdir()
        (source / "a").write_bytes(b"x" * len(self.data))
        with self.assertRaisesRegex(RuntimeError, "a: SHA-256 mismatch"), redirect_stdout(StringIO()):
            fetch_weights.fetch(self.directory, self.files, mirror=str(source), retries=0)
        self.assertEqual(target.read_bytes(), b"old")
        self.assertFalse((self.directory / "a.part").exists())

    def test_probe_only_waives_known_metadata_errors_for_exercised_features(self):
        from scripts.check_runtime import Checks
        report = Checks(quiet=True)
        decord = "The package `decord` was built for a different platform"
        scene = "The package `scenedetect` requires `opencv-python`, but it's not installed"
        report.conflicts("main", f"Found 2 incompatibilities\n{scene}\n{decord}")
        report.conflicts("tbdub", f"Found 1 incompatibility\n{decord}")
        report.conflicts("tbdub", f"Found 1 incompatibility\n{scene}")
        report.conflicts("main", f"Found 2 incompatibilities\n{decord}\nUnknown conflict")
        self.assertEqual([row["status"] for row in report.rows], ["WARN", "WARN", "FAIL", "FAIL"])
        self.assertNotIn("opencv", report.rows[1]["detail"].lower())

    def test_unreadable_weight_reports_only_manifest_path(self):
        from scripts.weights import check_weights
        (self.directory / "a").write_bytes(self.data)
        with patch("scripts.weights.manifest", return_value=self.files), \
                patch("scripts.weights.sha256", side_effect=PermissionError("/private/directory")):
            self.assertEqual(check_weights(self.directory, verify=True), ["a (cannot read: PermissionError)"])

    def test_json_report_contains_no_user_data(self):
        env = dict(os.environ, MODEL_DIR=str(self.directory), DUB_RUNTIME=str(self.directory),
                   HTTPS_PROXY="https://me:secret@invalid", LIGHTX2V_API_KEY="secret")
        result = subprocess.run([sys.executable, "lightdubber", "check", "--json", "--models-only"],
                                cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(str(self.directory), result.stdout)
        self.assertNotIn("secret", result.stdout)
        self.assertIn("FAIL", [row["status"] for row in json.loads(result.stdout)])
        self.assertNotIn("Traceback", result.stderr)

    def test_bad_disk_setting_does_not_break_or_leak_into_json(self):
        env = dict(os.environ, DUB_MIN_FREE_GB="private-value")
        result = subprocess.run([sys.executable, "lightdubber", "check", "--preflight", "--json",
                                 "--offline", "--backend", "cloud"], cwd=ROOT, env=env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("private-value", result.stdout + result.stderr)
        failures = [row["detail"] for row in json.loads(result.stdout) if row["status"] == "FAIL"]
        self.assertTrue(any("DUB_MIN_FREE_GB" in text for text in failures))

    def test_offline_never_connects_for_models(self):
        import runpy
        cli = runpy.run_path(str(ROOT / "lightdubber"))
        with patch.object(sys, "argv", ["lightdubber", "setup", "--models-only", "--offline",
                                      "--mirror", "https://invalid"]), patch("scripts.fetch_weights.urlopen") as connect:
            with self.assertRaisesRegex(SystemExit, "local mirror"):
                cli["download"](self.directory, True, cli["arguments"]())
            connect.assert_not_called()
