"""GPU run queue. Each immutable run owns its process group and logs."""

import json
import logging
import os
import signal
import subprocess
import threading
import time

from runtime.config import ROOT
from runtime.environment import native_environment
from runtime.scheduler import StageClient
from runtime.utils import write_json


class RunQueue:
    def __init__(self, store, worker):
        self.store = store
        self.config_path = worker.settings.config
        self.socket = worker.model_socket
        self.stop = worker.stop
        self.wakeup = worker.wakeup
        self.lock = threading.Lock()
        self.processes = {}

    def claim(self, db, gpu, before):
        row = db.execute(
            "SELECT * FROM workflow_runs WHERE status='queued' AND created_at<=? ORDER BY created_at LIMIT 1",
            (before,),
        ).fetchone()
        if row:
            db.execute("UPDATE workflow_runs SET status='running',gpu=?,updated_at=? WHERE id=?",
                       (gpu, time.time(), row["id"]))
        return row

    def run(self, row):
        directory = self.store.run_directory(row["workflow_id"], row["id"])
        try:
            request_path = directory / "request.json"
            request = json.loads(request_path.read_text())
            python = request["config"]["python"]
            with self.lock:
                with self.store.uploads.connection() as db:
                    status = db.execute(
                        "SELECT status FROM workflow_runs WHERE id=?", (row["id"],)
                    ).fetchone()[0]
                if status != "running" or self.stop.is_set():
                    if status in {"running", "canceling"}:
                        self.finish(row["id"], "canceled")
                    return
                with (directory / "worker.log").open("ab") as log:
                    process = subprocess.Popen(
                        [python, "-m", "studio.worker", "--request", str(request_path)],
                        cwd=ROOT,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                        env=native_environment(
                            python, {**os.environ, "CUDA_VISIBLE_DEVICES": "", "DUB_STAGE_SOCKET": self.socket, "PYTHONUNBUFFERED": "1"}
                        ),
                    )
                self.processes[row["id"]] = process
            cancel_deadline = None
            while True:
                try:
                    process.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    if self.run_status(row["id"]) == "canceling":
                        cancel_deadline = cancel_deadline or time.monotonic() + 10
                        if time.monotonic() >= cancel_deadline:
                            self.signal_group(process, signal.SIGKILL)
            if self.run_status(row["id"]) == "canceling":
                # The main worker may exit before resident model processes do.
                self.signal_group(process, signal.SIGKILL)
                self.finish(row["id"], "canceled")
            else:
                result_path = directory / "result.json"
                result = json.loads(result_path.read_text()) if result_path.is_file() else {}
                status = "succeeded" if process.returncode == 0 and result.get("status") == "succeeded" else "failed"
                if status == "failed" and not (directory / "failure.json").exists():
                    write_json(directory / "failure.json", {"error": result.get("error") or "Worker exited without a successful result"})
                self.finish(row["id"], status)
        except Exception as error:
            self.finish(row["id"], "failed")
            try:
                write_json(directory / "failure.json", {"error": str(error)})
            except OSError:
                logging.exception("Could not save failure details for Studio run %s", row["id"])
        finally:
            with self.lock:
                self.processes.pop(row["id"], None)
            if os.getenv("DUB_STAGED") == "1" and not self.stop.is_set():
                # A canceled worker may have exited in the middle of a GPU stage.
                StageClient(self.socket, directory / "worker.log").activate("idle")

    def finish(self, run_id, status):
        with self.store.uploads.connection(write=True) as db:
            db.execute(
                "UPDATE workflow_runs SET status=CASE WHEN status='canceling' THEN 'canceled' ELSE ? END,"
                "updated_at=? WHERE id=? AND status IN ('running','canceling')",
                (status, time.time(), run_id),
            )

    def run_status(self, run_id):
        with self.store.uploads.connection() as db:
            return db.execute("SELECT status FROM workflow_runs WHERE id=?", (run_id,)).fetchone()[0]

    @staticmethod
    def signal_group(process, sig):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass

    def cancel(self, run_id):
        with self.lock:
            with self.store.uploads.connection(write=True) as db:
                db.execute(
                    "UPDATE workflow_runs SET status=CASE WHEN status='running' THEN 'canceling' ELSE 'canceled' END,"
                    "updated_at=? WHERE id=? AND status IN ('preparing','queued','running')",
                    (time.time(), run_id),
                )
            process = self.processes.get(run_id)
            if process is not None and process.poll() is None:
                self.signal_group(process, signal.SIGTERM)

    def close(self):
        self.stop.set()
        self.wakeup.set()
        with self.lock:
            active = list(self.processes.items())
        for run_id, process in active:
            self.cancel(run_id)
        for run_id, process in active:
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.signal_group(process, signal.SIGKILL)
                process.wait(timeout=5)
