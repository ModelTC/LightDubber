"""按连续可见人物窗口贴回原生 ROI，保留窗口外原画，最终混音封装一次。"""

import hashlib
import json
import math
import os
import subprocess
from pathlib import Path

import cv2
import numpy as np

from stages.postprocess import COMPOSITION_POLICY


def speech_windows(job, fps):
    """Separate model context from the source/translated speech that needs editing."""
    first, last = job["edit_start_frame"], job["edit_end_frame"]
    guard = job["drive_guard_seconds"]
    source = job.get("source_speech_intervals") or [job["source_interval"]]
    target = job.get("target_speech_intervals") or [job["target_interval"]]
    # Use the same audio grid as the render plan to avoid adding a frame
    # at an exact boundary when a decimal timestamp rounds below its frame.
    windows = sorted((max(first, math.floor(round((item["start"] - guard) * 48000) * fps / 48000)),
                      min(last, math.ceil(round((item["end"] + guard) * 48000) * fps / 48000)))
                     for item in (*source, *target) if item is not None)
    merged = []
    for start, end in windows:
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def index_jobs(plan, manifest):
    if manifest["status"] != "complete":
        raise ValueError("Render is incomplete")
    if any(manifest[key] != plan[key] for key in ("source_video", "target_audio_path", "fps", "frames")):
        raise ValueError("Render and plan belong to different timelines")
    results = {job["id"]: job for job in manifest["jobs"]}
    indexed = [[] for _ in range(plan["frames"])]
    for job in plan["jobs"]:
        if job["action"] == "audio_only":
            continue
        result = results[job["id"]]
        first, last = job["start_frame"], job["end_frame"]
        edit_first, edit_last = job["edit_start_frame"], job["edit_end_frame"]
        if (result["status"] != "complete" or result["frames_rendered"] != last - first or
                (result["start_frame"], result["end_frame"]) != (first, last)):
            raise ValueError(f"Incomplete frames: {job['id']}")
        if not 0 <= first <= edit_first < edit_last <= last <= plan["frames"]:
            raise ValueError(f"Edit window is outside model window: {job['id']}")
        records = {row["frame"]: row for row in result["roi_records"]}
        for start, end in speech_windows(job, plan["fps"]):
            for frame in range(start, end):
                record = records[frame]
                box = record["bbox"]
                # PNG 的零点是模型窗口，不是最终贴回窗口。
                path = Path(result["frame_directory"]) / f"{frame - first:06d}.png"
                indexed[frame].append((path, box, record.get("face_bbox", box), result.get("regions_only", False)))
    return indexed


def blend_patches(source, patches):
    """原生结果已经羽化；只在实际改动重叠处按离各自人脸的距离分配增量。"""
    if not patches:
        return source
    if len(patches) == 1:
        pasted, (x1, y1, x2, y2), _ = patches[0]
        pixels = pasted[y1:y2, x1:x2] if pasted.shape == source.shape else pasted
        frame = source.copy()
        frame[y1:y2, x1:x2] = pixels
        return frame
    frame = source.astype(np.float32)
    height, width = source.shape[:2]
    total = np.zeros(source.shape, np.float32)
    priorities = np.zeros((height, width), np.float32)
    coverage = np.zeros((height, width), np.uint16)
    for pasted, box, face in patches:
        x1, y1, x2, y2 = box
        original = source[y1:y2, x1:x2].astype(np.float32)
        pixels = pasted[y1:y2, x1:x2] if pasted.shape == source.shape else pasted
        delta = pixels.astype(np.float32) - original
        changed = np.any(delta != 0, axis=2)
        region = frame[y1:y2, x1:x2]
        region[changed] = pixels[changed]
        fx1, fy1, fx2, fy2 = face
        x = (np.arange(x1, x2, dtype=np.float32) + .5 - (fx1 + fx2) / 2) / (fx2 - fx1)
        y = (np.arange(y1, y2, dtype=np.float32) + .5 - (fy1 + fy2) / 2) / (fy2 - fy1)
        priority = (1 + x[None, :] ** 2 + y[:, None] ** 2) ** -4 * changed
        total[y1:y2, x1:x2] += delta * priority[..., None]
        priorities[y1:y2, x1:x2] += priority
        coverage[y1:y2, x1:x2] += changed
    overlap = coverage > 1
    frame[overlap] = source[overlap] + total[overlap] / priorities[overlap, None]
    return np.clip(np.rint(frame), 0, 255).astype(np.uint8)


def compose(plan, manifest, output):
    audio_only = all(job["action"] == "audio_only" for job in plan["jobs"])
    policy = COMPOSITION_POLICY
    signature = hashlib.sha256(json.dumps({"plan": plan, "manifest": manifest}, sort_keys=True).encode()).hexdigest()
    if output.exists():
        saved = json.loads(output.with_suffix(".json").read_text())
        expected = {"composition_policy": policy, "composition_signature": signature,
                    "audio_only": audio_only, "source_video": plan["source_video"],
                    "audio": plan["target_audio_path"], "fps": plan["fps"], "frames": plan["frames"]}
        if any(saved.get(key) != value for key, value in expected.items()):
            raise ValueError("Existing composition belongs to another request")
        return saved
    indexed = index_jobs(plan, manifest)
    capture = cv2.VideoCapture(plan["source_video"])
    width, height = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) != plan["frames"] or abs(capture.get(cv2.CAP_PROP_FPS) - plan["fps"]) > 1e-3:
        capture.release()
        raise ValueError("Working video no longer matches the plan")
    fps, count = plan["fps"], plan["frames"]
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".partial.mp4")
    command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
               "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0", "-i", plan["target_audio_path"],
               "-map", "0:v:0", "-map", "1:a:0", "-frames:v", str(count), "-t", str(count / fps),
               "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-threads", "8", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(temporary)]
    written = 0
    overlap_frames = 0
    with output.with_suffix(".log").open("w") as log:
        copied = False
        if audio_only and os.getenv("DUB_KEEP_FINAL_ONLY") == "1":
            # This stream is already on the working-video timeline. Only the mix changes.
            copied = subprocess.run([
                "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", plan["source_video"], "-i", plan["target_audio_path"],
                "-map", "0:v:0", "-map", "1:a:0", "-t", str(count / fps), "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(temporary),
            ], stderr=log).returncode == 0
        if copied:
            capture.release()
            written, returncode = count, 0
        else:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log)
            try:
                while True:
                    valid, source = capture.read()
                    if not valid:
                        break
                    if written == count:
                        raise ValueError("Working video contains more frames than the plan")
                    patches = []
                    boxes = []
                    for path, box, face, regions_only in indexed[written]:
                        pasted = cv2.imread(str(path))
                        x1, y1, x2, y2 = box
                        expected_shape = (y2 - y1, x2 - x1, 3) if regions_only else source.shape
                        if pasted is None or pasted.shape != expected_shape:
                            raise ValueError(f"Missing/invalid native output: {path}")
                        if not 0 <= x1 < x2 <= width or not 0 <= y1 < y2 <= height:
                            raise ValueError(f"ROI outside frame: {path}")
                        if face[2] <= face[0] or face[3] <= face[1]:
                            raise ValueError(f"Empty face box: {path}")
                        patches.append((pasted, box, face))
                        boxes.append(box)
                    overlap_frames += any(max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])
                                          for index, a in enumerate(boxes) for b in boxes[index + 1:])
                    frame = blend_patches(source, patches)
                    process.stdin.write(memoryview(frame))
                    written += 1
            finally:
                capture.release()
                process.stdin.close()
                returncode = process.wait()
    if returncode or written != count:
        raise RuntimeError(f"Video encoding failed: returncode={returncode}, frames={written}/{count}")
    result = {"video": str(output), "source_video": plan["source_video"], "audio": plan["target_audio_path"],
              "fps": fps, "frames": count, "duration": count / fps, "audio_only": audio_only,
              "composition_policy": policy, "composition_signature": signature,
              "overlap_frames": overlap_frames}
    marker = output.with_suffix(".tmp")
    marker.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    marker.replace(output.with_suffix(".json"))
    temporary.replace(output)
    return result


def write_comparison(source, final, output, fps, count):
    output = Path(output)
    if output.exists():
        return
    temporary = output.with_name(output.stem + ".partial.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", source, "-i", str(final),
                    "-filter_complex", "[0:v][1:v]hstack=inputs=2[v]", "-map", "[v]", "-map", "1:a:0",
                    "-frames:v", str(count), "-t", str(count / fps), "-c:v", "libx264", "-crf", "20",
                    "-preset", "fast", "-threads", "8", "-pix_fmt", "yuv420p", "-c:a", "copy", str(temporary)], check=True)
    temporary.replace(output)


def run_stage(*, plan, manifest, output, comparison=None):
    plan = json.loads(Path(plan).read_text())
    manifest = json.loads(Path(manifest).read_text())
    result = compose(plan, manifest, Path(output))
    if comparison:
        write_comparison(plan["source_video"], Path(output), Path(comparison), plan["fps"], plan["frames"])
    marker = Path(output).parent / "compose.tmp"
    marker.write_text(json.dumps({"status": "complete", **result, "comparison": comparison}, ensure_ascii=False, indent=2) + "\n")
    marker.replace(marker.with_suffix(".json"))
    print(json.dumps(result, ensure_ascii=False, indent=2))
