"""One video orchestrator; model execution is scheduled across the shared GPU pool."""

import argparse
import hashlib
import json
import os
import traceback
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from runtime.pipeline import run as run_pipeline

from runtime.processes import Channel
from runtime.scheduler import StageClient


def run(config_path, gpu):
    channel = Channel()
    config_path = Path(config_path).absolute()
    signature = hashlib.sha256(config_path.read_bytes()).hexdigest()
    pool = StageClient(os.environ["DUB_STAGE_SOCKET"])
    staged = os.getenv("DUB_STAGED") == "1"
    if staged:
        # A canceled job may have lost its worker before it could unload.
        pool.log_path = config_path.parent / "scheduler.log"
        pool.activate("idle")
    channel.send({"type": "ready"})
    while True:
        try:
            request = channel.receive()
        except EOFError:
            break
        output = Path(request["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        with (output.parent / "pipeline.log").open("a") as log, redirect_stdout(log), redirect_stderr(log):
            try:
                if hashlib.sha256(config_path.read_bytes()).hexdigest() != signature:
                    raise RuntimeError("Resident model configuration changed; restart the service")
                inputs = output.parent / "dubbing-input"
                external = request.get("dubbing_input") == "soundtrack"
                if request.get("dubbing_input") and not inputs.is_dir() and not (output.parent / "finish-only").is_file():
                    raise RuntimeError("Missing dubbing inputs")
                arguments = SimpleNamespace(source=request["source"], output=str(output), config=str(config_path),
                    source_filename=request.get("source_filename"), keep_final_only=request.get("keep_final_only", False),
                    gpu=request.get("gpu", gpu), source_language=request["source_language"], target_language=request["target_language"],
                    dubbing_input=request.get("dubbing_input"), soundtrack=inputs / "soundtrack.wav" if external else None,
                    subtitles=inputs / "subtitles.jsonl" if external else None,
                    sync_lips=request.get("sync_lips", True), output_type=request.get("output_type", "video"),
                    input_subtitles=request.get("input_subtitles"), export_audio=request.get("export_audio", False),
                    reviewed=request.get("reviewed", False),
                    target_audio=request.get("target_audio"), output_mode=request.get("output_mode", "dubbing"), resume=request["resume"], analysis_plan=None,
                    source_audio_manifest=None, dialogue=None, merge_speaker_turns=None)
                run_pipeline(arguments, execute=pool.execute)
                result = {"type": "done", "id": request["id"], "ok": True}
            except Exception as error:
                traceback.print_exc()
                result = {"type": "done", "id": request["id"], "ok": False, "error": str(error)}
            finally:
                if staged:
                    pool.activate("idle")
        channel.send(result)



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--gpu", type=int, required=True)
    args = parser.parse_args()
    run(args.config, args.gpu)
