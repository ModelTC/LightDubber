"""MediaPipe landmarks and the LightX2V lip-sync service adapter."""

from contextlib import closing
from pathlib import Path
from uuid import uuid4

import requests

from runtime.utils import read_json, write_json

from runtime.clients import LipSync
from runtime.models import get
from stages.lipsync.pool import TBDubPool
from stages.lipsync.utils import load_source_frames, write_crop_video


def load_landmarker(path, options=None):
    from mediapipe.tasks import python
    from mediapipe.tasks.python import vision

    path = Path(path).resolve()
    options = options or vision.FaceLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=str(path), delegate=python.BaseOptions.Delegate.CPU), num_faces=1)
    return get(("mediapipe_landmarker", str(path), "cpu"), lambda: vision.FaceLandmarker.create_from_options(options))


class TBDubModel:
    def __init__(self, pool, stop_event):
        self.pool = pool
        self.stop_event = stop_event

    def generate(self, frames, audio_path, directory):
        source = directory / "input.mp4"
        generated = directory / "generated.mp4"
        receipt = directory / "task.json"
        status = directory / "status.json"
        pool = self.pool
        task_id = uuid4().hex
        if receipt.is_file():
            task = read_json(receipt)
            state = read_json(status) if status.is_file() else {}
            if state.get("status") != "completed" or state.get("task_id") != task["task_id"] or not generated.is_file():
                if "server_url" not in task:
                    raise ValueError(f"Cannot resume {receipt}: missing the TBDub worker URL for task {task['task_id']}")
                owner = task["server_url"]
                with closing(LipSync(owner)) as client:
                    state = client.status(task["task_id"])
                    if state is not None and state["status"] not in {"completed", "failed", "cancelled", "canceled", "stopped"}:
                        state = client.wait(task["task_id"])
                    if state is not None:
                        write_json(status, state)
            if state and state["status"] == "completed" and generated.is_file():
                return load_source_frames(generated, len(frames)), task["task_id"]
            if state is None:
                # The process may have exited between recording the submission and
                # receiving the POST response. Resubmit the same ID to its owner.
                pool = TBDubPool([owner])
                task_id = task["task_id"]

        write_crop_video(frames, source)
        payload = {"task": "v2v", "seed": 42, "task_id": task_id, "video_path": str(source),
                   "audio_path": str(audio_path), "num_frames": len(frames), "size": [512, 512],
                   "save_result_path": str(generated)}
        with pool.acquire(stop_event=self.stop_event) as url, closing(LipSync(url)) as client:
            print(f"TBDub {directory.name} → {url} · {task_id}", flush=True)
            write_json(receipt, {"server_url": url, "task_id": task_id})
            try:
                response = client.submit(payload)
            except requests.HTTPError as error:
                # LightX2V rejects duplicate IDs with HTTP 503. An earlier POST
                # may have reached this same worker between the lookup and submit.
                if error.response is None or error.response.status_code != 503 or client.status(task_id) is None:
                    raise
            else:
                task_id = response["task_id"]
                write_json(receipt, {**response, "server_url": url})
            write_json(status, client.wait(task_id))
        return load_source_frames(generated, len(frames)), task_id
