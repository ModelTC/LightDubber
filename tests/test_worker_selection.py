import json
import os
from pathlib import Path
import tempfile
import socket
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import unittest
from unittest.mock import Mock, patch

from scripts.dub_video import choose_worker, dub_video


class WorkerSelectionTests(unittest.TestCase):
    def setUp(self):
        self.base = 40000 + os.getpid() % 10000
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, DUB_PORT_BASE=str(self.base),
                                            DUB_GPUS="0,1,2,3,4,5,6,7"))
        self.status = {f"http://127.0.0.1:{self.base + i}": {"status": "ok", "busy_workers": 0}
                       for i in range(8)}
        session = self.stack.enter_context(patch("scripts.dub_video.requests.Session"))
        session.return_value.__enter__.return_value.get.side_effect = (
            lambda url, **kw: Mock(json=lambda: self.status[url.removesuffix("/healthz")]))

    def claim(self):
        return self.stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))

    def test_eight_clients_claim_distinct_workers_and_ninth_reuses_freed_port(self):
        claims = [self.claim() for _ in range(8)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            assigned = list(pool.map(choose_worker, claims))
        self.assertEqual(set(assigned), set(self.status))
        ninth = self.claim()
        with self.assertRaises(TimeoutError):
            choose_worker(ninth, timeout=0)
        claims[3].close()
        self.assertEqual(choose_worker(ninth, timeout=0), assigned[3])

    def test_one_gpu_reserves_each_slot_until_released(self):
        url = next(iter(self.status))
        self.status[url]["total_workers"] = 4
        with patch.dict(os.environ, DUB_GPUS="0"):
            claims = [self.claim() for _ in range(4)]
            for claim in claims:
                self.assertEqual(choose_worker(claim, timeout=0), url)
            waiting = self.claim()
            with self.assertRaises(TimeoutError):
                choose_worker(waiting, timeout=0)
            claims[1].close()
            self.assertEqual(choose_worker(waiting, timeout=0), url)
            self.status[url]["busy_workers"] = 4
            waiting.close()
            with self.assertRaises(TimeoutError):
                choose_worker(self.claim(), timeout=0)

    def test_skips_warming_and_busy_workers(self):
        urls = list(self.status)
        for url in urls[:-1]:
            self.status[url]["status"] = "warming"
        self.status[urls[-1]]["busy_workers"] = 1
        with self.assertRaises(TimeoutError):
            choose_worker(self.claim(), timeout=0)
        self.status[urls[-1]]["busy_workers"] = 0
        self.assertEqual(choose_worker(self.claim(), timeout=0), urls[-1])
        self.status[urls[-1]]["status"] = "warming"
        with self.assertRaisesRegex(RuntimeError, "No ready"):
            choose_worker(self.claim(), timeout=0)


class ReceiptTests(unittest.TestCase):
    def test_only_explicit_retry_after_terminal_failure_starts_another_job(self):
        for status, attempt, restart in [
            ("canceled", 0, False), ("canceled", 1, True), ("failed", 1, True), ("running", 1, False),
        ]:
            with self.subTest(status=status, attempt=attempt), tempfile.TemporaryDirectory() as tmp:
                receipt = Path(tmp) / "job.json"
                receipt.write_text(json.dumps({"request_id": "r", "job_id": "old", "cookie": "a"}))
                with patch("scripts.dub_video.requests.Session") as session:
                    client = session.return_value.__enter__.return_value
                    client.cookies = {"dub_session": "a"}
                    client.headers = {}

                    def request(method, url, **kwargs):
                        if url.endswith("/bootstrap"):
                            client.cookies.setdefault("dub_session", "b")
                            data = {"csrf_token": "csrf", "languages": [{"code": "en"}]}
                        elif url.endswith("/jobs/old"):
                            data = {"id": "old", "status": status, "error": "stopped",
                                    "stage": "translate", "stage_label": "translate", "progress": 5}
                        else:
                            self.assertEqual((method, url), ("POST", "http://test/api/uploads"))
                            raise RuntimeError("fresh upload")
                        return Mock(status_code=200, json=lambda: data)

                    client.request.side_effect = request
                    with self.assertRaisesRegex((RuntimeError, TimeoutError), "fresh upload" if restart else "old"):
                        dub_video(receipt, "en", Path(tmp) / "out.mp4", api="http://test", timeout=0,
                                  receipt=receipt, request_id="r", attempt=attempt)
                    state = json.loads(receipt.read_text())
                    self.assertEqual(state.get("job_id"), None if restart else "old")
                    self.assertEqual(state["cookie"], "b" if restart else "a")
