"""按连续可见人物窗口贴回原生 ROI，保留窗口外原画，最终混音封装一次。"""

import hashlib
import json
import math
import os
import subprocess
from pathlib import Path

import cv2
import av
from fractions import Fraction
from stages.prepare.utils import probe
from stages.prepare.run import track_duration
import numpy as np

from stages.postprocess import COMPOSITION_POLICY
from stages.postprocess.intervals import intervals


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
        # Standalone lip sync already binds each edit window to a visible face.
        # Retain the generated face in pauses, including at the window boundaries.
        windows = ([(edit_first, edit_last)] if plan.get("output_mode") == "lipsync" and not plan.get("timed")
                   else speech_windows(job, plan["fps"]))
        for start, end in windows:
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


def load_patches(entries, shape):
    patches, boxes = [], []
    height, width = shape[:2]
    for path, box, face, regions_only in entries:
        pasted = cv2.imread(str(path))
        x1, y1, x2, y2 = box
        expected = (y2 - y1, x2 - x1, 3) if regions_only else shape
        if pasted is None or pasted.shape != expected:
            raise ValueError(f"Missing/invalid native output: {path}")
        if not 0 <= x1 < x2 <= width or not 0 <= y1 < y2 <= height:
            raise ValueError(f"ROI outside frame: {path}")
        if face[2] <= face[0] or face[3] <= face[1]:
            raise ValueError(f"Empty face box: {path}")
        patches.append((pasted, box, face))
        boxes.append(box)
    overlap = any(max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])
                  for i, a in enumerate(boxes) for b in boxes[i + 1:])
    return patches, overlap


def native_delta(working, edited, shape):
    """Carry only model changes into the original frame, preserving untouched detail."""
    delta = edited.astype(np.float32) - working.astype(np.float32)
    if delta.shape != shape:
        delta = cv2.resize(delta, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)
    return delta


def source_frames(container, stream, limit, source_end):
    """Decode presentation order; trim only at original frame boundaries."""
    frames = iter(container.decode(stream))
    current = next(frames, None)
    if current is None or current.pts is None:
        raise ValueError("Source video has no timestamped frames")
    origin = current.pts * current.time_base
    for following in frames:
        if following.pts is None:
            raise ValueError("Source video contains a frame without a timestamp")
        start = current.pts * current.time_base - origin
        end = following.pts * following.time_base - origin
        if end <= start:
            raise ValueError("Source presentation timestamps are not strictly increasing")
        if start >= limit:
            return
        yield current, start, end - start
        current = following
    start = current.pts * current.time_base - origin
    if start < limit:
        # Containers such as Matroska may expose only a container-wide duration,
        # including audio beyond the last video frame.
        end = source_end
        if stream.duration is None:
            frame_duration = getattr(current, "duration", 0)
            end = min(end, start + (frame_duration * current.time_base if frame_duration
                                   else Fraction(1) / (stream.base_rate or stream.average_rate)))
        if end > start:
            yield current, start, end - start


def model_timeline_frames(container, stream, fps, count):
    """Resample the original pixels onto exactly the same clock as face inference."""
    graph = av.filter.Graph()
    entry = graph.add_buffer(template=stream)
    # Match FFmpeg's input timestamp normalization in prepare, including a
    # video track starting after audio. Subtracting the first video PTS instead
    # changes which source frames the fps filter selects and ghosts face deltas.
    origin = Fraction(container.start_time or 0, av.time_base)
    normalize = graph.add("setpts", f"PTS-({origin.numerator}/{origin.denominator})/TB")
    resample = graph.add("fps", f"fps={fps}:start_time=0:round=near")
    sink = graph.add("buffersink")
    entry.link_to(normalize)
    normalize.link_to(resample)
    resample.link_to(sink)
    graph.configure()
    written = 0
    last_timestamp = None
    last_source = None

    def available():
        while True:
            try:
                yield graph.pull()
            except (av.error.BlockingIOError, av.error.EOFError):
                return
    for frame in container.decode(stream):
        last_source = frame
        last_timestamp = frame.pts * frame.time_base if frame.pts is not None and frame.time_base else None
        graph.push(frame)
        for converted in available():
            if written == count:
                return
            yield converted, Fraction(written, 1) / fps, Fraction(1, 1) / fps
            written += 1
    graph.push(None)
    for converted in available():
        if written == count:
            return
        yield converted, Fraction(written, 1) / fps, Fraction(1, 1) / fps
        written += 1
    if written != count:
        # Some FFmpeg versions drop the final sample when flushing the fps filter.
        # Recover it only if the actual last decoded frame maps to the missing slot.
        if (written == count - 1 and written > 0 and last_source is not None
                and last_timestamp is not None
                and ((last_timestamp - origin) * fps + Fraction(1, 2)) // 1 == written):
            yield last_source, Fraction(written, 1) / fps, Fraction(1, 1) / fps
            return
        raise ValueError(f"Original video cannot fill model timeline: {written}/{count}")


def retains_all_source_frames(path, limit):
    """A sub-frame duration difference must not force an unchanged video to re-encode."""
    with av.open(str(path)) as container:
        frames = iter(container.decode(video=0))
        first = next(frames, None)
        if first is None or first.pts is None:
            return False
        origin = first.pts * first.time_base
        for frame in frames:
            if frame.pts is None or frame.pts * frame.time_base - origin >= limit:
                return False
        return True


def compose(plan, manifest, output, original_video=None, output_mode=None):
    if output_mode is not None:
        if output_mode not in ("lipsync", "dubbing"):
            raise ValueError("Unknown composition output mode")
        if plan.get("output_mode") not in (None, output_mode):
            raise ValueError("Composition mode conflicts with the render plan")
        plan = {**plan, "output_mode": output_mode}
    indexed = index_jobs(plan, manifest)
    original = Path(original_video or plan["source_video"]).resolve()
    identity = {"path": str(original), "size": original.stat().st_size,
                "mtime_ns": original.stat().st_mtime_ns}
    signature = hashlib.sha256(json.dumps({"plan": plan, "manifest": manifest, "original": identity},
                                         sort_keys=True).encode()).hexdigest()
    audio_only = all(job["action"] == "audio_only" for job in plan["jobs"])
    if output.exists():
        saved = json.loads(output.with_suffix(".json").read_text())
        if (saved.get("composition_policy") != COMPOSITION_POLICY or
                saved.get("composition_signature") != signature):
            raise ValueError("Existing composition belongs to another request")
        return saved

    capture = cv2.VideoCapture(plan["source_video"])
    if (int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) != plan["frames"] or
            abs(capture.get(cv2.CAP_PROP_FPS) - plan["fps"]) > 1e-3):
        capture.release()
        raise ValueError("Working video no longer matches the plan")

    source_info = probe(original)
    descriptor = next(row for row in source_info["streams"] if row["codec_type"] == "video")
    source_end = track_duration(source_info, descriptor)
    duration = min(Fraction(plan["frames"]) / Fraction(str(plan["fps"])), source_end)
    rotation = next((row["rotation"] for row in descriptor.get("side_data_list", []) if "rotation" in row),
                    -float(descriptor.get("tags", {}).get("rotate", 0)))
    if rotation % 90:
        capture.release()
        raise ValueError("Native composition requires a right-angle display rotation")
    turns = int(rotation / 90) % 4
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".partial.mp4")
    encoded = output.with_name(output.stem + ".video.partial.mp4")
    count, overlap_frames, copied = 0, 0, False
    fps = Fraction(descriptor["avg_frame_rate"]) if audio_only else Fraction(str(plan["fps"]))
    if fps <= 0:
        capture.release()
        raise ValueError("Source video has no valid frame rate")

    try:
        with output.with_suffix(".log").open("w") as log:
            # Stream copying is exact only for an untrimmed video. A partial GOP
            # can leak frames beyond the requested duration, so trimmed outputs encode once.
            if audio_only and (duration == source_end or retains_all_source_frames(original, duration)):
                duration = source_end
                copied = subprocess.run([
                    "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(original),
                    "-i", plan["target_audio_path"], "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-af", "apad", "-t", str(float(duration)),
                    "-movflags", "+faststart", str(temporary)], stderr=log).returncode == 0
            if not copied:
                with av.open(str(original)) as source_container, av.open(str(encoded), "w") as destination:
                    source_stream = source_container.streams.video[0]
                    time_base = source_stream.time_base if audio_only else 1 / fps
                    video = destination.add_stream("libx264", rate=fps)
                    width, height = source_stream.width, source_stream.height
                    video.width, video.height = (height, width) if turns % 2 else (width, height)
                    video.pix_fmt = "yuv420p"
                    video.time_base = video.codec_context.time_base = time_base
                    video.codec_context.thread_count = 8
                    video.options = {"crf": "10", "preset": "medium"}
                    sar = source_stream.sample_aspect_ratio or Fraction(1)
                    video.sample_aspect_ratio = 1 / sar if turns % 2 else sar
                    for key in ("color_range", "colorspace", "color_primaries", "color_trc"):
                        value = getattr(source_stream.codec_context, key, None)
                        if value is not None:
                            setattr(video.codec_context, key, value)
                    packet_durations = {}
                    def mux(packet):
                        if packet.pts in packet_durations:
                            packet.duration = packet_durations.pop(packet.pts)
                        destination.mux(packet)

                    work_index, working, cached_index, delta = -1, None, -1, None
                    overlap = False
                    samples = (source_frames(source_container, source_stream, duration, source_end) if audio_only
                               else model_timeline_frames(source_container, source_stream, fps, plan["frames"]))
                    for frame, stamp, frame_duration in samples:
                        pixels = frame.to_ndarray(format="bgr24")
                        if turns:
                            pixels = np.ascontiguousarray(np.rot90(pixels, turns))
                        index = count
                        if not audio_only and indexed[index]:
                            if cached_index != index:
                                while work_index < index:
                                    valid, working = capture.read()
                                    if not valid:
                                        raise ValueError("Working video ended before the model timeline")
                                    work_index += 1
                                patches, overlap = load_patches(indexed[index], working.shape)
                                edited = blend_patches(working, patches)
                                delta = native_delta(working, edited, pixels.shape)
                                cached_index = index
                            pixels = np.clip(np.rint(pixels.astype(np.float32) + delta), 0, 255).astype(np.uint8)
                            overlap_frames += overlap
                        converted = av.VideoFrame.from_ndarray(pixels, format="bgr24")
                        converted.pts = round(stamp / time_base)
                        converted.time_base = time_base
                        packet_durations[converted.pts] = max(1, round(frame_duration / time_base))
                        for packet in video.encode(converted):
                            mux(packet)
                        count += 1
                        native_end = stamp + frame_duration
                    if not count:
                        raise ValueError("No source frames overlap the requested output")
                    for packet in video.encode():
                        mux(packet)
                duration = native_end
                subprocess.run([
                    "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(encoded),
                    "-i", plan["target_audio_path"], "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-af", "apad", "-t", str(float(duration)),
                    "-movflags", "+faststart", str(temporary)], stderr=log, check=True)
            actual = probe(temporary)
            actual_stream = next(row for row in actual["streams"] if row["codec_type"] == "video")
            actual_count = int(actual_stream["nb_frames"])
            if not copied and actual_count != count:
                raise RuntimeError(f"Native encoding lost frames: {actual_count}/{count}")
            count = actual_count
    finally:
        capture.release()
        encoded.unlink(missing_ok=True)

    result = {"video": str(output), "source_video": str(original), "working_video": plan["source_video"],
              "audio": plan["target_audio_path"], "output_mode": plan.get("output_mode"), "fps": float(fps), "frame_rate": str(fps),
              "frames": count, "duration": float(duration), "audio_only": audio_only,
              "rendered": intervals(map(bool, indexed[:count]), plan["fps"]),
              "video_stream_copied": copied, "timeline_policy": "source" if audio_only else "model_25fps",
              "composition_policy": COMPOSITION_POLICY,
              "composition_signature": signature, "overlap_frames": overlap_frames}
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


def run_stage(*, plan, manifest, output, comparison=None, original_video=None, output_mode=None):
    plan = json.loads(Path(plan).read_text())
    manifest = json.loads(Path(manifest).read_text())
    result = compose(plan, manifest, Path(output), original_video=original_video, output_mode=output_mode)
    if comparison:
        write_comparison(result["source_video"], Path(output), Path(comparison), result["fps"], result["frames"])
    marker = Path(output).parent / "compose.tmp"
    marker.write_text(json.dumps({"status": "complete", **result, "comparison": comparison}, ensure_ascii=False, indent=2) + "\n")
    marker.replace(marker.with_suffix(".json"))
    print(json.dumps(result, ensure_ascii=False, indent=2))
