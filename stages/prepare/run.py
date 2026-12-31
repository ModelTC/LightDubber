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


def track_duration(media, stream):
    return Fraction(stream.get("duration") or media["format"]["duration"])


def run_stage(*, video, work_dir, max_side=0, video_only=False, target_audio=None, include_source_audio=False, audio_only=False, timed=False):
    source = Path(video).resolve()
    work = Path(work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    prepared, audio, metadata = work / "video_25fps.mp4", work / "audio_16k.wav", work / "media.json"
    source_info = probe(source)
    stream = next(item for item in source_info["streams"] if item["codec_type"] == "video")
    frame_limit = None
    if target_audio is not None:
        audio_info = probe(target_audio)
        audio_stream = next(item for item in audio_info["streams"] if item["codec_type"] == "audio")
        video_frames = track_duration(source_info, stream) * 25
        audio_frames = track_duration(audio_info, audio_stream) * 25
        # Timed mixes follow the same nearest-frame grid as the original translation.
        frame_limit = min(int(video_frames + (Fraction(1, 2) if timed else 0)), int(audio_frames))
        if frame_limit < 1:
            raise ValueError("Standalone lip sync requires at least one frame of overlapping media")
    signature = {"source": str(source), "size": source.stat().st_size,
                 "mtime_ns": source.stat().st_mtime_ns, "max_side": max_side, "working_encoding": "lossless_h264_v2"}
    if audio_only:
        signature["audio_only"] = True
    if video_only:
        signature["video_only"] = True
    if include_source_audio:
        signature["include_source_audio"] = True
        if video_only:
            signature["source_audio_extent"] = "original_video"
    analyze_audio = not video_only or (include_source_audio and any(
        item["codec_type"] == "audio" for item in source_info["streams"]))
    if frame_limit is not None:
        signature["frame_limit"] = frame_limit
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
    filters = ["fps=25:start_time=0:round=near"]
    if max_side:
        scale = min(1, max_side / max(stream["width"], stream["height"]))
        width = max(2, int(stream["width"] * scale) // 2 * 2)
        height = max(2, int(stream["height"] * scale) // 2 * 2)
        filters.append(f"scale={width}:{height}")
    if audio_only:
        prepared = source
    elif not prepared.exists():
        temporary = work / "video.partial.mp4"
        encode = ["-vf", ",".join(filters), "-c:v", "libx264", "-crf", "0", "-preset", "fast", "-pix_fmt", "yuv420p"]
        command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source), "-map", "0:v:0"]
        command += ["-an"] if video_only else ["-map", "0:a:0"]
        if frame_limit is not None:
            command += ["-frames:v", str(frame_limit)]
        output = ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(temporary)]
        copy = (os.getenv("DUB_KEEP_FINAL_ONLY") == "1" and source_info["format"].get("start_time") == "0.000000"
                and (frame_limit is None or frame_limit >= int(stream.get("nb_frames") or 0))
                and can_copy_video(source, stream, max_side))
        if not copy or subprocess.run(command + ["-c:v", "copy"] + output).returncode:
            subprocess.run(command + encode + output, check=True)
        temporary.replace(prepared)
    working_info = probe(prepared)
    if analyze_audio and not audio.exists():
        temporary = work / "audio.partial.wav"
        video_stream = next(row for row in working_info["streams"] if row["codec_type"] == "video")
        video_seconds = (float(track_duration(source_info, stream)) if video_only or audio_only
                         else int(video_stream["nb_frames"]) / 25)
        subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source), "-map", "0:a:0",
            "-vn", "-af", timeline_audio_filter(16000), "-t", str(video_seconds), "-ac", "1", "-c:a", "pcm_s16le", str(temporary),
        ], check=True)
        temporary.replace(audio)
    result = {"source_video": str(source), "working_video": str(prepared), "analysis_audio": str(audio) if analyze_audio else None,
              "source": source_info, "working": working_info, "time_origin_seconds": 0}
    temporary = work / "media.tmp"
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(metadata)
    return result
