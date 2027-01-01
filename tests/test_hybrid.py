import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts.hybrid import cloud_request, download, run
from scripts.platform_api import Client, probe
from stages.postprocess.subtitles import read_subtitles, write_jsonl


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.video = root / "episode.mp4"
        self.video.write_bytes(b"episode")
        self.media = {"input_video": self.video}
        self.receipt = root / "episode.task.json"
        with patch.dict(os.environ, LIGHTX2V_API_KEY="test"):
            self.client = Client("https://api.example.org")
        self.client.quote = Mock(return_value=20)
        self.client.call = Mock()
        self.complete = {"task_id": "one", "status": "SUCCEED"}

    @patch("scripts.platform_api.subprocess.run")
    def test_quote_uses_av_timeline_without_container_padding(self, run):
        data = {"format": {"duration": "30.093"}, "streams": [
            {"codec_type": "video", "duration": "30.066667", "width": 1280, "height": 720},
            {"codec_type": "audio", "duration": "30.045011"},
        ]}
        run.return_value.stdout = json.dumps(data)
        self.assertEqual(probe(self.video, "v")["duration_seconds"], 30.066667)
        del data["streams"][1]["duration"]
        run.return_value.stdout = json.dumps(data)
        self.assertEqual(probe(self.video, "v")["duration_seconds"], 30.093)

    def test_no_confirmation_no_upload(self):
        with self.assertRaisesRegex(ValueError, "--yes"):
            self.client.run({}, self.media, self.receipt)
        self.client.call.assert_not_called()
        self.assertFalse(self.receipt.exists())

    def test_lost_submission_response_recovers_original_id(self):
        self.client.call.side_effect = [TimeoutError(), self.complete, self.complete]
        with self.assertRaises(TimeoutError):
            self.client.run({}, self.media, self.receipt, yes=True)
        state = json.loads(self.receipt.read_text())
        self.assertEqual(set(state), {"api_url", "digest", "key", "quoted_credits"})
        self.assertEqual(self.client.run({}, self.media, self.receipt), self.complete)
        submit, recover, query = self.client.call.call_args_list
        self.assertEqual(submit.args[0], "task/submit")
        self.assertEqual(submit.kwargs["key"], state["key"])
        self.assertEqual(recover.kwargs, {"dub_request_id": state["key"]})
        self.assertEqual(query.kwargs, {"task_id": "one"})
        self.video.write_bytes(b"different")
        with self.assertRaisesRegex(ValueError, "Inputs changed"):
            self.client.run({}, self.media, self.receipt, yes=True)

    def test_unknown_submission_never_resubmits(self):
        self.client.call.side_effect = [TimeoutError(), {"task_id": None}]
        with self.assertRaises(TimeoutError):
            self.client.run({}, self.media, self.receipt, yes=True)
        with self.assertRaisesRegex(RuntimeError, "unconfirmed"):
            self.client.run({}, self.media, self.receipt, yes=True)
        self.assertEqual([c.args[0] for c in self.client.call.call_args_list], ["task/submit", "task/query"])

    def cloud_video(self, report):
        outputs = {"video": "dubbed", "lipsync_report": json.dumps(report)}
        self.client.call.return_value = {**self.complete, "outputs": outputs}
        self.client.download = Mock(side_effect=lambda data, path, **kwargs: path.write_text(data))

    def test_local_dub_receipt_only_resumes_the_same_language(self):
        import sys

        args = SimpleNamespace(command="translate", video=self.video, to="en", dub="local", lipsync="api",
                               output=self.video.with_name("dub.mp4"), receipt=None, api_url=None,
                               quote=False, retry_failed=False, yes=True)

        def dub(args, *_, **kwargs):
            args.output.with_suffix(".wav").write_bytes(b"English mix")
            write_jsonl(args.output.with_suffix(".jsonl"), [{"start": 0, "end": 1, "text": "Hello"}])
            return True

        self.cloud_video({"rendered": [{}], "audio_only": []})
        with patch("scripts.hybrid.Client", return_value=self.client), patch("scripts.hybrid.local", side_effect=dub) as local:
            run(args, sys.executable, 18320)
            args.yes = False
            run(args, None, 18320)
            args.to, args.yes = "ja", True
            with self.assertRaisesRegex(ValueError, "language"):
                run(args, None, 18320)
        local.assert_called_once()
        self.assertEqual(self.client.download.call_count, 2)
        self.assertNotIn("local_target", self.client.call.call_args_list[0].args[1])
        self.assertEqual([c.args[0] for c in self.client.call.call_args_list], ["task/submit", "task/query", "task/query"])

    def test_untagged_receipt_cannot_confirm_a_local_translation(self):
        self.client.call.return_value = self.complete
        self.client.run({}, self.media, self.receipt, yes=True)
        self.client.call.reset_mock()
        with self.assertRaisesRegex(ValueError, "language"):
            self.client.run({}, self.media, self.receipt, local_target="en", yes=True)
        self.client.call.assert_not_called()

    def test_retry_requires_explicit_confirmation_and_reuses_id(self):
        error = {"task_id": "one", "status": "FAILED"}
        self.client.call.side_effect = [error, error, error, {}, self.complete]
        with self.assertRaisesRegex(RuntimeError, "FAILED"):
            self.client.run({}, self.media, self.receipt, yes=True)
        self.assertEqual(self.client.run({}, self.media, self.receipt, yes=True, retry_failed=True), self.complete)
        calls = self.client.call.call_args_list
        self.assertEqual([c.args[0] for c in calls].count("task/submit"), 1)
        self.assertEqual(calls[-2].args, ("task/resume", {"task_id": "one"}))

    def test_cancel_stays_on_issuing_server(self):
        self.receipt.write_text(json.dumps({"api_url": "https://other.example.org", "task_id": "one"}))
        with self.assertRaisesRegex(ValueError, "address"):
            self.client.cancel(self.receipt)
        self.client.call.assert_not_called()
        self.receipt.write_text(json.dumps({"api_url": self.client.base, "task_id": "one"}))
        self.client.cancel(self.receipt)
        self.client.call.assert_called_once_with("task/cancel", {"task_id": "one"})

    @patch("scripts.platform_api.time.sleep")
    def test_query_survives_restart_but_submit_timeout_requires_recovery(self, sleep):
        from io import BytesIO
        request = Client.call
        self.client.http.open = Mock(side_effect=[ConnectionRefusedError(), BytesIO(b'{"status": "RUNNING"}'), TimeoutError()])
        self.assertEqual(request(self.client, "task/query", task_id="one")["status"], "RUNNING")
        with self.assertRaises(TimeoutError):
            request(self.client, "task/submit", {}, key="one")
        self.assertEqual(self.client.http.open.call_count, 3)

    def test_download_is_signed_without_authorization_and_atomic(self):
        target = self.video.with_suffix(".wav")
        target.write_bytes(b"original")
        with self.assertRaises(ValueError):
            self.client.download({"url": "https://other.example.org/mix"}, target)
        from io import BytesIO
        response = BytesIO(b"short")
        response.headers = {"Content-Length": "128"}
        self.client.http.open = Mock(return_value=response)
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            self.client.download({"url": "./assets/task/result?name=audio"}, target)
        self.assertEqual(target.read_bytes(), b"original")
        self.assertEqual(self.client.http.open.call_args.args, (self.client.base + "/assets/task/result?name=audio",))

    @patch("scripts.platform_api.time.sleep")
    def test_interrupted_download_resumes_at_first_missing_byte(self, _):
        from io import BytesIO
        from urllib.error import HTTPError
        first = BytesIO(b"abc")
        first.headers = {"Content-Length": "6", "Accept-Ranges": "bytes"}
        second = BytesIO(b"def")
        second.headers = {"Content-Range": "bytes 3-5/6"}
        second.status = 206
        self.client.http.open = Mock(side_effect=[first, HTTPError("", 500, "", {}, BytesIO()), second])
        self.client.download({"url": "/assets/task/result?name=video"}, self.video)
        self.assertEqual(self.video.read_bytes(), b"abcdef")
        request = self.client.http.open.call_args.args[0]
        self.assertEqual(request.headers, {"Range": "bytes=3-5"})

    def test_large_download_validates_all_ranges_before_replacing_file(self):
        from io import BytesIO

        data = b"12345678" * 300000 + b"x"

        def open_part(request, timeout):
            if isinstance(request, str):
                response = BytesIO()
                response.headers = {"Content-Length": str(len(data)), "Accept-Ranges": "bytes"}
            else:
                left, right = map(int, request.headers["Range"].split("=")[1].split("-"))
                response = BytesIO(data[left:right + 1])
                response.status = 206
                response.headers = {"Content-Range": f"bytes {left}-{right}/{len(data)}"}
            return response

        self.client.http.open = open_part
        self.client.download({"url": "/assets/task/result?name=video"}, self.video)
        self.assertEqual(self.video.read_bytes(), data)

    @patch("scripts.platform_api.time.sleep")
    def test_refresh_only_downloads_from_the_original_task(self, _):
        from io import BytesIO
        from urllib.error import HTTPError

        args = SimpleNamespace(command="translate", video=self.video, to="en", dub="seed", lipsync="off",
                               include=[], output_type="video", dubbing_config=None, custom_subtitle=None,
                               output=self.video.with_name("result.mp4"), receipt=self.receipt, api_url=None,
                               quote=False, retry_failed=False, yes=True)
        url = "/assets/task/result?name=video&version="
        def result(version):
            return dict(self.complete, outputs={"video": {"url": url + version}})

        self.client.call.side_effect = [self.complete, result("old"), result("new")]
        response = BytesIO(b"finished")
        response.headers = {"Content-Length": "8"}
        self.client.http.open = Mock(side_effect=[HTTPError("", 401, "", {}, BytesIO()), response])
        with patch("scripts.hybrid.Client", return_value=self.client):
            run(args, None, None)
        calls = self.client.call.call_args_list
        self.assertEqual([c.args[0] for c in calls], ["task/submit", "task/query", "task/query"])
        self.assertEqual(calls[-1].kwargs, {"task_id": "one"})
        self.assertEqual(self.client.http.open.call_args.args, (self.client.base + url + "new",))
        self.assertEqual(args.output.read_bytes(), b"finished")

        args.output.unlink()
        args.yes = False
        self.client.call.reset_mock()
        self.client.call.side_effect = [result("old"), result("new")]
        self.client.http.open = Mock(side_effect=TimeoutError)
        with patch("scripts.hybrid.Client", return_value=self.client), self.assertRaisesRegex(RuntimeError, "Incomplete"):
            run(args, None, None)
        self.assertEqual([c.args[0] for c in self.client.call.call_args_list], ["task/query", "task/query"])
        self.assertFalse(args.output.exists())

    def test_next_invocation_keeps_complete_ranges_and_files(self):
        from io import BytesIO
        data = b"abcdef" * 400000
        fetches = []

        def fetch(request, timeout):
            if isinstance(request, str):
                response = BytesIO()
                response.headers = {"Content-Length": str(len(data)), "Accept-Ranges": "bytes"}
                return response
            left, right = map(int, request.headers["Range"][6:].split("-"))
            fetches.append(left)
            response = BytesIO(data[left:100] if left == 0 else data[left:right + 1])
            response.headers = {"Content-Range": f"bytes {left}-{right}/{len(data)}"}
            response.status = 206
            return response

        self.receipt.write_text(json.dumps({"task_id": "one"}))
        task = {"outputs": {"video": {"url": "/assets/task/result?name=video"}}}
        self.client.http.open = fetch
        with patch.dict(os.environ, XDG_STATE_HOME=str(self.video.parent)):
            with self.assertRaisesRegex(RuntimeError, "Incomplete"):
                download(self.client, task, {}, self.video, self.receipt)
            self.assertEqual(self.video.read_bytes(), b"episode")
            completed = set(fetches) - {0}
            fetches.clear()
            download(self.client, task, {}, self.video, self.receipt)
            self.assertIn(100, fetches)
            self.assertTrue(completed.isdisjoint(fetches))
            self.assertEqual(self.video.read_bytes(), data)
            self.client.http.open = Mock(side_effect=AssertionError("unexpected download"))
            download(self.client, task, {}, self.video, self.receipt)
            self.assertNotIn("url", self.receipt.read_text())

    def test_hosted_and_mixed_delivery(self):
        args = SimpleNamespace(command="translate", to="en", dub="seed", output_type="video",
                               lipsync="api", include=["audio"], custom_subtitle=None, dubbing_config=None)
        hosted = cloud_request(args)
        self.assertEqual(hosted["model_cls"], "SeedAudioDub")
        self.assertEqual(hosted["output_type"], "video")
        self.assertTrue(hosted["sync_lips"])
        args.lipsync = "local"
        args.include.append("lipsync_report")
        mixed = cloud_request(args)
        self.assertEqual(mixed["output_type"], "audio")
        self.assertFalse(mixed["sync_lips"])
        self.assertIn("subtitles.jsonl", mixed["include"])
        self.assertNotIn("lipsync_report", mixed["include"])
        args.dub = "lightdubber-api"
        self.assertEqual(cloud_request(args)["model_cls"], "LightDubber")
        args.dub, args.lipsync = "local", "api"
        self.assertEqual(cloud_request(args)["task"], "s2v")

    def test_srt_jsonl_preserve_seconds_and_text(self):
        file = self.video.with_suffix(".srt")
        file.write_bytes("\ufeff1\r\n00:00:00,050 --> 00:00:02,000\r\nHello\r\nthere".encode())
        rows = read_subtitles(file)
        self.assertEqual(rows, [{"start": 0.05, "end": 2, "text": "Hello\nthere"}])
        target = self.video.with_suffix(".jsonl")
        write_jsonl(target, rows)
        self.assertEqual(read_subtitles(target), rows)
        write_jsonl(target, rows * 2)
        with self.assertRaisesRegex(ValueError, "cue 2"):
            read_subtitles(target)

    def test_cli_reports_empty_render_after_saving_the_dub(self):
        report = {"rendered": [], "audio_only": [{"start": 0, "end": 1}]}
        self.cloud_video(report)
        args = SimpleNamespace(command="lipsync", video=self.video, lipsync="api", audio=self.video.with_suffix(".wav"),
                               output=self.video.with_suffix(".lipsync.mp4"), receipt=None, api_url=None,
                               quote=False, retry_failed=False, yes=True)
        args.audio.write_bytes(b"mix")
        with patch("scripts.hybrid.Client", return_value=self.client):
            with self.assertRaisesRegex(RuntimeError, "No lip movement"):
                run(args, None, None)
        self.assertEqual(args.output.read_text(), "dubbed")
        self.assertEqual(json.loads(args.output.with_suffix(".json").read_text()), report)
