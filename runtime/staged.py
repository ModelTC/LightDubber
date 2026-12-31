"""One local job at a time. Only the current phase owns CUDA processes."""

import os
import subprocess
from pathlib import Path

from runtime.processes import StagePool
from scripts.serve import replicas, start_models
from scripts.services import Services


class StagedPool:
    def __init__(self, config, config_path, gpu, directory):
        self.config, self.path, self.gpu = config, Path(config_path), gpu
        self.directory = directory
        self.current_log = None
        self.loaded = []
        self.phase = "idle"
        self.active = None

    def close(self):
        if self.active:
            self.active.close()
            self.active = None
        self.phase = "idle"

    def activate(self, phase):
        if phase == self.phase:
            return
        self.close()
        if phase == "idle":
            return
        if phase in ("translation", "render"):
            self.active = Services(self.path.parent, dict(os.environ), shared_group=True)
            try:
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
