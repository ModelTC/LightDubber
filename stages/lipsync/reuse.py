"""Reuse verified mouth patches only inside a single editable project."""

import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from runtime.utils import file_signature, read_json, write_json
from scripts.weights import manifest, sha256
from stages.lipsync.utils import fingerprint


def render_profile(plan, request):
    # Only the managed service has a known model version and precision.
    precision = os.getenv("DUB_FP8_LIPSYNC")
    if precision not in ("0", "1") or os.getenv("DUB_KEEP_FINAL_ONLY") == "1":
        return None
    root = Path(__file__).resolve().parents[2]
    try:
        models = Path(os.environ["MODEL_DIR"])
        checkout = Path(os.environ["LIGHTX2V_PATH"]).resolve(strict=True)
        weights = [file_signature(models / name) for name in manifest() if name.startswith("tbdub/")]
        files = [Path(__file__).with_name(f"{name}.py") for name in ("model", "geometry", "run", "utils")]
        files += [root / "configs/tbdub_server.json", root / "scripts/tbdub_fp8.py"]
        return fingerprint([sha256(Path(plan["source_video"])), plan["frames"], request["server_url"],
                            request["renderer"], precision, str(checkout), weights, [sha256(f) for f in files]])
    except (KeyError, OSError):
        return None


def segment_key(profile, job):
    # The drive includes adjacent speech, silence and the whole model context window.
    return fingerprint([profile, job["start_frame"], job["end_frame"], job["roi_records"],
                        job.get("person_id"), sha256(Path(job["drive_audio_path"]))])


def remember(root, result):
    key = result.get("segment_key")
    if not root or not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key) or result.get("status") != "complete":
        return
    dest = Path(root) / key
    if dest.exists():
        return
    try:
        dest.parent.mkdir(exist_ok=True, parents=True)
        with TemporaryDirectory(dir=dest.parent) as tmp:
            manifest = {k: result[k] for k in ("roi_records", "task_id", "regions_only", "frames_rendered")}
            checksums = []
            for i in range(result["frames_rendered"]):
                frame = Path(tmp) / f"{i:06d}.png"
                source = Path(result["frame_directory"]) / frame.name
                if source.is_symlink():
                    return
                os.link(source, frame)
                checksums.append(sha256(frame))
            write_json(Path(tmp) / "frames.json", {**manifest, "checksums": checksums})
            Path(tmp).rename(dest)
    except OSError:
        # Cross-device links or an interrupted write cannot invalidate a finished take.
        return


def reuse(root, job):
    key = job.get("segment_key")
    if not root or not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
        return None
    directory = Path(root) / key
    if directory.is_symlink() or (directory / "frames.json").is_symlink():
        return None
    try:
        saved = read_json(directory / "frames.json")
        checksums = saved.pop("checksums")
        if len(checksums) != saved["frames_rendered"] or len(checksums) != job["end_frame"] - job["start_frame"]:
            return None
        for i, checksum in enumerate(checksums):
            frame = directory / f"{i:06d}.png"
            if frame.is_symlink() or sha256(frame) != checksum:
                return None
        if len(saved["roi_records"]) != len(checksums):
            return None
        return {**job, "roi_records": saved["roi_records"], "task_id": saved["task_id"],
                "regions_only": saved["regions_only"], "frames_rendered": len(checksums),
                "status": "complete", "frame_directory": str(directory)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
