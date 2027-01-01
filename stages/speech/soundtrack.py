"""Align a mixed soundtrack and timed subtitles to the native speaker-bound dubbing timeline."""
import json
import subprocess
import wave
from pathlib import Path

from runtime.utils import write_json


def bind_cues(rows, cues, duration):
    groups = [[] for _ in rows]
    last = 0
    for cue in cues:
        start, end = float(cue["start"]), float(cue["end"])
        if not 0 <= start < duration or not start < end <= duration + .15 or not cue["text"].strip():
            raise ValueError("Invalid subtitle")
        end = min(end, duration)
        cue.update(start=start, end=end)
        hits = [i for i, row in enumerate(rows) if row.get("human_speech")
                and min(row["end"], end) > max(row["start"], start)]
        if len(hits) == 1 and start >= last:
            groups[hits[0]].append(cue)
        last = max(last, end)
    bound = []
    for row, group in zip(rows, groups):
        if not group:
            bound.append(dict(row, status="unmatched", audio_only=True, target_text=""))
            continue
        bound.append(dict(row, start=group[0]["start"], end=group[-1]["end"],
                          status="translated", audio_only=not row["person_id"],
                          target_text="".join(c["text"] for c in group)))
    return bound


def run_stage(*, plan, output_dir, source_language, target_language, audio, subtitles, audio_only=False):
    root = Path(output_dir)
    source = json.loads(Path(plan).read_text())
    duration = source["frames"] / source["fps"]
    cues = [json.loads(line) for line in Path(subtitles).read_text().splitlines() if line.strip()]
    if not cues:
        raise ValueError("No translation subtitles")
    with wave.open(str(audio)) as wav:
        seconds = wav.getnframes() / wav.getframerate()
    filters = "apad"
    drift = abs(seconds - duration)
    if drift > .15:
        # Long translations can drift slightly. Keep the speech and subtitles on the same clock.
        if drift > min(duration * .01, 1):
            raise ValueError("Soundtrack and video duration mismatch")
        speed = seconds / duration
        filters = f"atempo={speed},apad"
        for cue in cues:
            cue["start"] = float(cue["start"]) / speed
            cue["end"] = float(cue["end"]) / speed
    rows = bind_cues(source["utterances"], cues, duration)
    speech = root / "speech"
    speech.mkdir(exist_ok=True)
    (root / "audio").mkdir(exist_ok=True)
    mix, drive = speech / "soundtrack.wav", speech / "drive.wav"
    for path, hz, channels in [(mix, 48000, 2), (drive, 16000, 1)]:
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(audio),
                        "-af", filters, "-t", str(duration), "-ac", str(channels), "-ar", str(hz), str(path)], check=True)
    ids = [r["id"] for r in rows if r["status"] == "translated"]
    if not ids and not audio_only:
        raise ValueError("No subtitles matched the original dialogue")
    write_json(root / "audio/audio_mix.json", dict(target_video=str(drive), mixed_audio_path=str(mix),
        speech_drive_path=str(drive), metadata=dict(target_speech_gain=1, skipped_replacements=[],
        accepted_replacement_ids=ids)))
    write_json(speech / "dialogue.json", dict(source_plan=str(plan), utterances=rows,
        source_language=source_language, target_language=target_language,
        subtitle_cues=cues,
        target_speech_path=str(drive), speaker_tracks={r["speaker_id"]: str(drive) for r in rows}))
