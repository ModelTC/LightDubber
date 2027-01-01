"""One local job at a time. Only the current phase owns CUDA processes."""

import os
import secrets
import subprocess
import sys
from urllib.request import Request
from urllib.parse import urlsplit
from pathlib import Path

from runtime.processes import StagePool
from runtime.progress import loading
from scripts.serve import replicas, start_models
from scripts.services import LOCAL_HTTP, Services


def can_park():
    """Leave room for the 9B BF16 weights in RAM and for the TTS worker."""
    if os.getenv("DUB_REUSE_TRANSLATOR", "1") == "0":
        return False
    try:
        info = Path("/proc/meminfo").read_text().split("MemAvailable:")[1]
        free = int(info.split()[0]) * 1024
        for prefix, limit, usage in (("/sys/fs/cgroup", "memory.max", "memory.current"),
                                     ("/sys/fs/cgroup/memory", "memory.limit_in_bytes", "memory.usage_in_bytes")):
            root = Path(prefix)
            if (root / limit).exists():
                value = (root / limit).read_text().strip()
                if value.isdigit():
                    free = min(free, int(value) - int((root / usage).read_text()))
        return free >= 32 * 1024**3
    except (OSError, IndexError, ValueError):
        return False


class StagedPool:
    def __init__(self, config, config_path, gpu, directory):
        self.config, self.path, self.gpu = config, Path(config_path), gpu
        self.directory = directory
        self.current_log = None
        self.loaded = []
        self.phase = "idle"
        self.active = None
        self.parked = None
        self.reuse = config.get("translation_backend") == "vllm" and can_park()

    def _switch(self, action):
        token = self.active.env.get("DUB_SLEEP_TOKEN")
        if not token:
            return False
        port = urlsplit(self.config["translation_url"]).port
        request = Request(f"http://127.0.0.1:{port}/_lightdubber/{action}",
                          headers={"X-Dub-Token": token}, method="POST")
        try:
            self.active.check("translation")
            with LOCAL_HTTP.open(request, timeout=60) as response:
                return response.status == 204
        except (OSError, RuntimeError):
            print(f"Cannot {action} vLLM. Falling back to separate processes.", file=sys.stderr)
            self.reuse = False
            return False

    def close(self):
        if self.parked:
            self.parked.close()
            self.parked = None
        if self.active:
            self.active.close()
            self.active = None
        self.phase = "idle"

    def activate(self, phase):
        if phase == self.phase:
            return
        # Keep CPU weights only across the translation/TTS handoff in this task.
        if self.phase == "translation" and phase == "speech" and self._switch("sleep"):
            self.parked, self.active = self.active, None
        elif self.parked and phase == "translation":
            self.active.close()
            self.active, self.parked = self.parked, None
            if self._switch("wake"):
                self.phase = phase
                return
            self.close()
        else:
            self.close()
        if phase == "idle":
            return
        if phase in ("translation", "render"):
            self.active = Services(self.path.parent, dict(os.environ), shared_group=True)
            if self.current_log:
                self.active.env["DUB_STAGE_LOG"] = str(self.current_log)
            if phase == "translation" and self.reuse:
                self.active.env["DUB_SLEEP_TOKEN"] = secrets.token_hex(32)
            try:
                with loading("load_" + phase, self.current_log):
                    start_models(self.active, self.config, "local" if phase == "translation" else None,
                                 replicas() if phase == "render" else [], Path(os.environ["LIGHTX2V_PATH"]),
                                 float(os.environ.get("STARTUP_TIMEOUT", "1800")))
            except BaseException:
                self.close()
                raise
        else:
            self.active = StagePool(self.config, self.path, self.gpu, self.directory, warmup=False)
        self.phase = phase

    def call(self, python, call, capture=False, check=True):
        if call.module == "runtime.scheduler":
            phase = call.parameters["phase"]
            if phase not in ("translation", "render", "idle"):
                raise ValueError(f"Unknown service phase: {phase}")
            self.activate(phase)
            return subprocess.CompletedProcess([], 0)
        if call.module.startswith("stages.speech."):
            self.activate("speech")
        elif call.module == "stages.separation.run":
            self.activate("separation")
        else:
            self.activate("analysis")
        self.active.current_log = self.current_log
        return self.active.call(python, call, capture, check)
