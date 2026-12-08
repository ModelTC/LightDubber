"""统一为 25 FPS 时间轴，保留播放速度和原始宽高比。"""

import json
import os
import subprocess
from fractions import Fraction
from pathlib import Path

from stages.prepare.utils import probe, timeline_audio_filter


def can_copy_video(source, stream, max_side):
    """Keep H.264 samples only when every presentation time lies on the 25 Hz grid."""
    if (stream.get("codec_name") != "h264" or stream.get("pix_fmt") != "yuv420p"
            or stream.get("avg_frame_rate") != "25/1" or stream.get("r_frame_rate") != "25/1"
            or stream.get("start_pts") != 0 or stream.get("field_order") not in ("unknown", "progressive")
            or stream.get("side_data_list") or stream.get("tags", {}).get("rotate")
            or stream.get("sample_aspect_ratio") not in (None, "1:1")
            or stream["width"] % 2 or stream["height"] % 2
            or (max_side and max(stream["width"], stream["height"]) > max_side)):
        return False
    try:
        step = 1 / (25 * Fraction(stream["time_base"]))
        count = int(stream["nb_frames"])
        if step.denominator != 1 or count <= 0 or stream.get("duration_ts") != step * count:
            return False
        stamps = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "packet=pts", "-of", "csv=p=0", str(source)])
        positions = sorted(int(row.partition(b",")[0]) for row in stamps.splitlines() if row.strip())
        return len(positions) == count and all(pts == i * step.numerator for i, pts in enumerate(positions))
    except (ValueError, KeyError, ZeroDivisionError, subprocess.CalledProcessError):
        return False


def run_stage(*, video, work_dir, max_side=0, video_only=False):
    source = Path(video).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    prepared, audio, metadata = work / "video_25fps.mp4", work / "audio_16k.wav", work / "media.json"
    signature = {"source": str(source), "size": source.stat().st_size,
                 "mtime_ns": source.stat().st_mtime_ns, "max_side": max_side}
    if video_only:
        signature["video_only"] = True
    request_path = work / "request.json"
    if request_path.exists():
        if json.loads(request_path.read_text()) != signature:
            raise ValueError("Working directory belongs to another video/configuration")
        if metadata.exists():
            return json.loads(metadata.read_text())
    else:
        if any(path.exists() for path in (prepared, audio, metadata)):
            raise FileExistsError("Unknown existing working media")
        temporary = work / "request.tmp"
        temporary.write_text(json.dumps(signature))
        temporary.replace(request_path)
    source_info = probe(source)
    stream = next(item for item in source_info["streams"] if item["codec_type"] == "video")
    filters = ["fps=25"]
    if max_side:
        scale = min(1, max_side / max(stream["width"], stream["height"]))
        width = max(2, int(stream["width"] * scale) // 2 * 2)
        height = max(2, int(stream["height"] * scale) // 2 * 2)
        filters.append(f"scale={width}:{height}")
    if not prepared.exists():
        temporary = work / "video.partial.mp4"
        encode = ["-vf", ",".join(filters), "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p"]
        command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source), "-map", "0:v:0"]
        command += ["-an"] if video_only else ["-map", "0:a:0"]
        output = ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(temporary)]
        copy = (os.getenv("DUB_KEEP_FINAL_ONLY") == "1" and source_info["format"].get("start_time") == "0.000000"
                and can_copy_video(source, stream, max_side))
        if not copy or subprocess.run(command + ["-c:v", "copy"] + output).returncode:
            subprocess.run(command + encode + output, check=True)
        temporary.replace(prepared)
    working_info = probe(prepared)
    if not video_only and not audio.exists():
        temporary = work / "audio.partial.wav"
        video_stream = next(row for row in working_info["streams"] if row["codec_type"] == "video")
        video_seconds = int(video_stream["nb_frames"]) / 25
        subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source), "-map", "0:a:0",
            "-vn", "-af", timeline_audio_filter(16000), "-t", str(video_seconds), "-ac", "1", "-c:a", "pcm_s16le", str(temporary),
        ], check=True)
        temporary.replace(audio)
    result = {"source_video": str(source), "working_video": str(prepared), "analysis_audio": None if video_only else str(audio),
              "source": source_info, "working": working_info, "time_origin_seconds": 0}
    temporary = work / "media.tmp"
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(metadata)
    return result
