"""Stage execution, artifacts and resume validation."""

import json
import os
import re
import subprocess
from time import perf_counter
from pathlib import Path

from runtime.config import ROOT, normalize_config
from runtime.progress import publish
from runtime.environment import native_environment
from runtime.paths import JobInputs, JobPaths
from runtime.utils import file_signature, read_json, write_json


def execute_stage(python, call, log_path, env):
    with log_path.open("a") as log:
        subprocess.run([str(python), "-m", "runtime.execution"], input=json.dumps(call.payload()), text=True,
                       cwd=ROOT, env=native_environment(python, env),
                       stdout=log, stderr=subprocess.STDOUT, check=True)


class Job:
    def __init__(self, args, config, execute=None):
        self.inputs = JobInputs.from_args(args)
        self.paths = JobPaths(Path(args.output).resolve())
        source, output = self.inputs.source, self.paths.root
        request = {"schema_version": 4, "source": file_signature(source), "config": config,
                   **{name: file_signature(value) if value else None
                      for name in ("analysis_plan", "source_audio_manifest", "dialogue")
                      for value in (getattr(self.inputs, name),)}}
        if config.get("output_mode") == "lipsync":
            request["target_audio"] = file_signature(Path(args.target_audio).resolve())
        if getattr(args, "soundtrack", None):
            request["soundtrack"] = file_signature(Path(args.soundtrack))
            request["subtitles"] = file_signature(Path(args.subtitles))
        state_path = self.paths.state
        if state_path.exists():
            state = read_json(state_path)
            previous = {**state["request"], "config": normalize_config(state["request"]["config"])}
            if not args.resume or previous != request:
                raise ValueError("Existing output belongs to another request; choose a new directory")
        else:
            if output.exists() and any(output.iterdir()):
                raise FileExistsError(output)
            output.mkdir(parents=True, exist_ok=True)
            state = {"request": request, "status": "running", "completed": []}
            write_json(state_path, state)
        self.paths.logs.mkdir(exist_ok=True)
        self.source, self.output = source, output
        self.state, self.state_path = state, state_path
        self.config = config
        self.resume = args.resume
        self.execute = execute or execute_stage

    def stage(self, name, python, call, expected, gpu=False):
        state, state_path = self.state, self.state_path
        expected = Path(expected)
        if self.resume and name not in state["completed"] and expected.is_file():
            try:
                artifact = read_json(expected)
            except json.JSONDecodeError:
                artifact = {"status": "incomplete"}
            if artifact.get("status", "complete") == "complete":
                state["completed"].append(name)
                write_json(state_path, state)
            elif artifact.get("status") == "incomplete":
                index = 1
                archived = expected.with_name(f"{expected.stem}.incomplete.{index}{expected.suffix}")
                while archived.exists():
                    index += 1
                    archived = expected.with_name(f"{expected.stem}.incomplete.{index}{expected.suffix}")
                expected.rename(archived)
        if name in state["completed"]:
            if not expected.is_file():
                raise FileNotFoundError(f"Completed stage lost its output: {expected}")
            print(f"Retaining {name}", flush=True)
            return
        log = self.paths.stage_log(name)
        state.update(status="running", stage=name, stage_log=str(log.relative_to(self.output)))
        write_json(state_path, state)
        env = {**os.environ, "CUDA_VISIBLE_DEVICES": str(self.config["gpu"]) if gpu else "",
               "OMP_NUM_THREADS": "8", "OPENBLAS_NUM_THREADS": "8", "TOKENIZERS_PARALLELISM": "false"}
        log.parent.mkdir(parents=True, exist_ok=True)
        env["DUB_STAGE_LOG"] = str(log)
        publish(name, log=log)
        print(f"Running {name}: {log}", flush=True)
        started = perf_counter()
        try:
            self.execute(python, call, log, env)
        except subprocess.CalledProcessError as error:
            summary = f"Stage {name} exited with status {error.returncode}."
            if isinstance(error.stderr, str):
                status = re.search(r"returned HTTP ([45][0-9]{2})\b|^([45][0-9]{2}) (?:Client|Server) Error:",
                                   error.stderr)
                if status:
                    summary += f" Upstream HTTP status {status[1] or status[2]}."
            with log.open("a") as stream:
                print(summary, file=stream)
            raise RuntimeError(f"{summary} See {log}") from error
        if not expected.is_file():
            raise RuntimeError(f"Stage did not create its output: {expected}")
        state.setdefault("stage_seconds", {})[name] = round(perf_counter() - started, 3)
        state["completed"].append(name)
        write_json(state_path, state)
