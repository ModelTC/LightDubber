"""Shared resident GPU stages; video orchestration never owns an analysis GPU."""

import argparse
from concurrent.futures import Future, ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import queue
import select
import socket
import socketserver
import struct
import subprocess
import threading
import time

from runtime.config import ROOT, load_config
from runtime.execution import FunctionCall
from runtime.job import execute_stage
from runtime.processes import StagePool, completed_call

# Only model-owning operations acquire a device. Translation, HTTP lip-sync,
# video encoding, and speech fitting run in independent CPU processes.
GPU_CALLS = {
    ("stages.recognition.run", "run_stage"),
    ("stages.recognition.boundaries", "run_stage"),
    ("stages.recognition.diarization", "run_stage"),
    ("stages.speakers.run", "run_stage"),
    ("stages.speakers.identity", "run_stage"),
    ("stages.separation.run", "run_stage"),
    ("stages.separation.run", "refine_stage"),
    ("stages.speech.model", "qwen_worker"),
    ("stages.speech.run", "assemble_worker"),
}


def socket_name(directory):
    digest = hashlib.sha256(str(Path(directory).resolve()).encode()).hexdigest()[:20]
    return f"lightdubber-{os.getuid()}-{digest}"


def connected(connection):
    readable, _, _ = select.select([connection], [], [], 0)
    try:
        return not readable or bool(connection.recv(1, socket.MSG_PEEK))
    except ConnectionResetError:
        return False


class StageClient:
    def __init__(self, name, log_path=None):
        self.name = name
        self.log_path = log_path

    def call(self, python, call, capture=False, check=True):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.connect("\0" + self.name)
            request = {"python": str(python), "call": call.payload(), "capture": capture,
                       "log": str(self.log_path or os.environ["DUB_STAGE_LOG"])}
            connection.sendall((json.dumps(request) + "\n").encode())
            with connection.makefile("r") as stream:
                line = stream.readline()
        if not line:
            raise RuntimeError("Shared model scheduler exited during inference")
        return completed_call(python, call, json.loads(line), check)

    def activate(self, phase):
        request = FunctionCall("runtime.scheduler", "activate", {"phase": phase})
        result = self.call("", request, check=False)
        if result.returncode:
            raise RuntimeError(result.stderr or f"Cannot switch GPU to {phase}")

    def __call__(self, python, call, capture, check):
        if (call.module, call.function) in GPU_CALLS:
            return self.call(python, call, capture, check)
        from runtime.environment import native_environment
        return subprocess.run([python, "-m", "runtime.execution"], input=json.dumps(call.payload()),
                              text=True, capture_output=capture, check=check, cwd=ROOT,
                              env=native_environment(python, dict(os.environ)))

    def execute(self, python, call, log_path, environment):
        log_path = Path(log_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if (call.module, call.function) in GPU_CALLS:
            StageClient(self.name, log_path).call(python, call)
        else:
            # Studio splits translation and TTS. Let the pool park the translator
            # at the handoff. RunQueue also unloads on early exit or cancellation.
            staged = os.getenv("DUB_STAGED") == "1" and (
                call.module in ("stages.speech.run", "stages.lipsync.run")
                or (call.module, call.function) == ("workflow.speech", "synthesize_stage")
            )
            client = StageClient(self.name, log_path)
            try:
                if staged and call.module == "stages.lipsync.run":
                    client.activate("render")
                execute_stage(python, call, log_path,
                              {**environment, "CUDA_VISIBLE_DEVICES": "", "DUB_STAGE_SOCKET": self.name,
                               "DUB_STAGE_LOG": str(log_path)})
            finally:
                if staged:
                    client.activate("idle")


class ModelRequest(socketserver.StreamRequestHandler):
    def handle(self):
        request = json.loads(self.rfile.readline())
        call = FunctionCall(**request["call"])
        activation = (os.getenv("DUB_STAGED") == "1" and
                      (call.module, call.function) == ("runtime.scheduler", "activate"))
        if not activation and (call.module, call.function) not in GPU_CALLS:
            raise ValueError("Operation is not a GPU stage")
        future = Future()
        self.server.pending.put((request, future, self.connection, time.perf_counter()))
        result = future.result()
        try:
            self.wfile.write((json.dumps(result) + "\n").encode())
        except (BrokenPipeError, ConnectionResetError):
            pass  # Canceling one video does not terminate another video's model.


class ModelServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, name, pools):
        super().__init__("\0" + name, ModelRequest)
        self.pending = queue.Queue()
        self.pools = pools
        self.threads = []
        for gpu, pool in pools.items():
            thread = threading.Thread(target=self.consume, args=(gpu, pool), daemon=True)
            thread.start()
            self.threads.append(thread)

    def verify_request(self, request, client_address):
        _, uid, _ = struct.unpack("3i", request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        return uid == os.getuid()

    def consume(self, gpu, pool):
        while True:
            item = self.pending.get()
            if item is None:
                return
            request, future, connection, submitted = item
            started = time.perf_counter()
            if not connected(connection):
                future.set_result({"returncode": 1, "stderr": "Video canceled before GPU execution"})
                continue
            call = FunctionCall(**request["call"])
            pool.current_log = Path(request["log"])
            pool.current_log.parent.mkdir(parents=True, exist_ok=True)
            try:
                result = pool.call(request["python"], call, request["capture"], check=False)
                response = {"returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
            except Exception as error:
                response = {"returncode": 1, "stderr": str(error)}
            elapsed = time.perf_counter() - started
            with pool.current_log.open("a") as log:
                print(json.dumps({"scheduler": "shared_gpu", "gpu": gpu, "operation": f"{call.module}.{call.function}",
                                  "queue_seconds": started - submitted, "execution_seconds": elapsed,
                                  "returncode": response["returncode"]}), file=log)
            future.set_result(response)

    def close(self):
        for _ in self.threads:
            self.pending.put(None)
        for thread in self.threads:
            thread.join()
        self.server_close()
        for pool in self.pools.values():
            pool.close()


def start_pool(config, config_path, log_directory, gpu, warmup=True):
    if os.getenv("DUB_STAGED") == "1":
        from runtime.staged import StagedPool
        return StagedPool(config, config_path, gpu, log_directory / f"gpu{gpu}")
    return StagePool(config, config_path, gpu, log_directory / f"gpu{gpu}", warmup=warmup)


def run(config_path, gpus, directory, name):
    config = load_config(config_path)
    # Engine stdout is its structured IPC channel; loading logs stay on stderr.
    with ThreadPoolExecutor(max_workers=len(gpus)) as executor:
        futures = {gpu: executor.submit(start_pool, config, config_path, directory, gpu) for gpu in gpus}
        pools = {gpu: future.result() for gpu, future in futures.items()}
    server = ModelServer(name, pools)
    print(json.dumps({"type": "ready", "models": {gpu: pool.loaded for gpu, pool in pools.items()}}), flush=True)
    try:
        server.serve_forever()
    finally:
        server.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--gpus", required=True)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--socket", required=True)
    args = parser.parse_args()
    run(args.config, [int(item) for item in args.gpus.split(",")], args.directory, args.socket)
