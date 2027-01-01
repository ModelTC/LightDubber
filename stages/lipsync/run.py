"""Send lossless face crops to LightX2V; feather and paste returned crops locally."""

import fcntl
import hashlib
import json
import os
import wave
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Event

from runtime.progress import publish
from runtime.utils import write_json
from stages.lipsync.model import TBDubModel
from stages.lipsync.reuse import remember, render_profile, reuse, segment_key
from stages.lipsync.pool import TBDubPool
from stages.lipsync.utils import model_boxes, load_source_frames

from stages.lipsync.geometry import (
    blend_crop_video_with_ref,
    crop_and_resize_frames,
    paste_video_back,
    paste_video_delta,
)


def restore_manifest(plan, path, request):
    if path.exists():
        manifest = json.loads(path.read_text())
        previous = manifest["request"]
        previous_urls = TBDubPool(previous["server_url"]).urls
        requested_urls = TBDubPool(request["server_url"]).urls
        if (previous["plan_sha256"] != request["plan_sha256"] or previous["renderer"] != request["renderer"]
                or not set(previous_urls).intersection(requested_urls)):
            raise ValueError("Render checkpoint belongs to another plan or model path")
        manifest["request"] = request
        return manifest
    return {"status": "running", "request": request, "source_video": plan["source_video"],
            "target_audio_path": plan["target_audio_path"], "fps": 25, "frames": plan["frames"], "jobs": []}


def completed_result(result):
    if result["status"] == "audio_only":
        return True
    directory = Path(result["frame_directory"])
    return (result["status"] == "complete" and
            result["frames_rendered"] == result["end_frame"] - result["start_frame"] and
            all((directory / f"{index:06d}.png").is_file() for index in range(result["frames_rendered"])))


def render_job(job, frames, client, output):
    first, last = job["start_frame"], job["end_frame"]
    boxes = model_boxes(job, *frames[0].size)
    with wave.open(job["drive_audio_path"]) as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getnframes()) != (16000, 1, (last - first) * 640):
            raise ValueError(f"Driving audio does not match model frames: {job['id']}")
    directory = output / job["id"]
    directory.mkdir(parents=True, exist_ok=True)
    crops = crop_and_resize_frames(frames, boxes)
    generated, task_id = client.generate(crops, job["drive_audio_path"], directory)
    if any(frame.size != (512, 512) for frame in generated):
        raise ValueError("TBDub returned a different crop size")
    regions_only = os.environ.get("DUB_KEEP_FINAL_ONLY") == "1"
    if os.environ.get("DUB_ADAPTIVE_PASTE") == "1":
        pasted = paste_video_delta(generated, frames, boxes, directory / "generated.paste.npz", regions_only=regions_only)
    else:
        generated = blend_crop_video_with_ref(generated, crops, 1)
        pasted = paste_video_back(generated, frames, boxes, regions_only=regions_only)
    for index, frame in enumerate(pasted):
        frame.save(directory / f"{index:06d}.png", compress_level=1)
    records = [{**record, "bbox": box} for record, box in zip(job["roi_records"], boxes)]
    return {**job, "roi_records": records, "status": "complete", "frames_rendered": len(pasted),
            "task_id": task_id, "frame_directory": str(directory), "regions_only": regions_only}


def render_segment(job, plan, client, output, stop):
    if stop.is_set():
        raise CancelledError()
    try:
        print(f"Rendering {job['id']} [{job['start_frame']}, {job['end_frame']})", flush=True)
        frames = load_source_frames(plan["source_video"], plan["frames"], job["start_frame"], job["end_frame"])
        return render_job(job, frames, client, output)
    except Exception:
        stop.set()
        raise


def run_stage(*, plan, output_dir, server_url, cache=None):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    # Two callers resuming the same directory share its receipts and checkpoint.
    with (output / ".render.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        render_plan(plan, output, TBDubPool(server_url), cache)


def render_plan(plan, output, pool, cache=None):
    plan_bytes = Path(plan).read_bytes()
    plan = json.loads(plan_bytes)
    if plan["fps"] != 25:
        raise ValueError("TBDub requires a shared 25 FPS timeline")
    manifest_path = output / "render_manifest.json"
    renderer = "lightx2v_tbdub_adaptive_v1" if os.environ.get("DUB_ADAPTIVE_PASTE") == "1" else "lightx2v_tbdub_v1"
    request = {"plan_sha256": hashlib.sha256(plan_bytes).hexdigest(),
               "server_url": list(pool.urls) if len(pool.urls) > 1 else pool.urls[0], "renderer": renderer}
    manifest = restore_manifest(plan, manifest_path, request)
    finished = {job["id"]: job for job in manifest["jobs"] if completed_result(job)}
    jobs = plan["jobs"]
    if len({job["id"] for job in jobs}) != len(jobs):
        raise ValueError("Lip-sync jobs must have unique IDs within a render plan")
    pending = []
    profile = render_profile(plan, request)
    for job in jobs:
        if job["id"] in finished:
            print(f"Retaining rendered {job['id']}", flush=True)
        elif job["action"] == "audio_only":
            finished[job["id"]] = {**job, "status": "audio_only", "frame_directory": None}
        else:
            job.pop("segment_key", None)
            if profile:
                job["segment_key"] = segment_key(profile, job)
            if retained := reuse(cache, job):
                finished[job["id"]] = retained
                print(f"Reusing unchanged lip sync {job['id']}", flush=True)
            else:
                pending.append(job)
    manifest.update(status="running", jobs=[finished[j["id"]] for j in jobs if j["id"] in finished])
    manifest.pop("error", None)
    write_json(manifest_path, manifest)
    if pending:
        total = sum(job["action"] != "audio_only" for job in jobs)
        completed = total - len(pending)
        publish("render", completed, total)
        stop = Event()
        client = TBDubModel(pool, stop)
        error = None
        with ThreadPoolExecutor(max_workers=min(len(pool.urls), len(pending))) as workers:
            futures = [workers.submit(render_segment, job, plan, client, output, stop) for job in pending]
            try:
                for future in as_completed(futures):
                    try:
                        result = future.result()
                    except CancelledError:
                        continue
                    except Exception as exc:
                        error = error or exc
                        continue
                    finished[result["id"]] = result
                    remember(cache, result)
                    manifest["jobs"] = [finished[j["id"]] for j in jobs if j["id"] in finished]
                    write_json(manifest_path, manifest)
                    completed += 1
                    publish("render", completed, total)
                    if result["regions_only"]:
                        for name in ("input.mp4", "generated.mp4", "generated.paste.npz"):
                            (Path(result["frame_directory"]) / name).unlink(missing_ok=True)
            finally:
                stop.set()
        if error is not None:
            manifest.update(status="failed", error=str(error))
            write_json(manifest_path, manifest)
            raise error
    manifest["status"] = "complete"
    write_json(manifest_path, manifest)
