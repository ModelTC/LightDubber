"""Build the existing TBDub render contract from a video and one replacement soundtrack."""

from itertools import groupby
from pathlib import Path
import subprocess

import numpy as np
import webrtcvad

from runtime.utils import read_json, write_json
from stages.lipsync.plan import MAX_VISUAL_WINDOW_SECONDS
from stages.lipsync.timeline import write_drive


def active_frames(samples):
    # WebRTC accepts 20 ms packets. Two packets share one normalized video frame.
    vad = webrtcvad.Vad(2)
    packets = samples.reshape(-1, 320)
    voiced = [vad.is_speech(packet.tobytes(), 16000) for packet in packets]
    return np.asarray(voiced).reshape(-1, 2).any(axis=1)


def visible_windows(vision, speech):
    """Skip frames with zero or multiple detected faces; never bridge a cut or silence."""
    visible = [[] for _ in range(vision["frames"])]
    for track in vision["tracks"]:
        for frame, bbox in zip(track["frames"], track["bboxes"]):
            visible[frame].append((track["id"], bbox))
    keys = [faces[0][0] if len(faces) == 1 and voiced else None
            for faces, voiced in zip(visible, speech)]
    limit = int(MAX_VISUAL_WINDOW_SECONDS * vision["fps"])
    for track, group in groupby(enumerate(keys), key=lambda item: item[1]):
        if track is None:
            continue
        indices = [index for index, _ in group]
        for start in range(indices[0], indices[-1] + 1, limit):
            end = min(indices[-1] + 1, start + limit)
            yield start, end, [{"frame": i, "bbox": visible[i][0][1], "observed": True} for i in range(start, end)]


def run_stage(*, vision, audio, output):
    vision, output = read_json(vision), Path(output)
    frames, fps = vision["frames"], vision["fps"]
    duration = frames / fps
    decoder = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(audio), "-map", "0:a:0"]
    # Decode to the timeline plus a small guard so overlong uploads cannot allocate unbounded memory.
    raw = subprocess.check_output(decoder + ["-t", str(duration + .25), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"])
    mono = np.frombuffer(raw, dtype="<i2")
    expected = frames * 640
    if not len(mono) or abs(len(mono) - expected) > 3200:
        raise ValueError("Target audio must match the video duration within 0.2 seconds")
    mono = np.pad(mono[:expected], (0, max(0, expected - len(mono))))
    soundtrack = output.parent / "soundtrack.wav"
    subprocess.run(decoder + ["-af", "apad", "-t", str(duration), "-c:a", "pcm_s24le", str(soundtrack)], check=True)
    drives = output.parent / "drives"
    drives.mkdir(exist_ok=True)
    jobs = []
    for start, end, records in visible_windows(vision, active_frames(mono)):
        interval = {"start": start / fps, "end": end / fps}
        job = dict(id=f"lip_{start}_{end}", action="tbdub", roi_mode="landmarks", roi_records=records,
                   start_frame=start, end_frame=end, edit_start_frame=start, edit_end_frame=end,
                   source_interval=None, target_speech_intervals=[interval], drive_guard_seconds=0,
                   edit_starts_at_shot_cut=False, edit_ends_at_shot_cut=False)
        path = drives / (job["id"] + ".wav")
        temporary = path.with_suffix(".partial.wav")
        temporary.unlink(missing_ok=True)
        write_drive(temporary, mono, job, fps)
        temporary.replace(path)
        job["drive_audio_path"] = str(path)
        jobs.append(job)
    write_json(output, {"source_video": vision["video_path"], "target_audio_path": str(soundtrack),
                        "fps": fps, "frames": frames, "jobs": jobs})
