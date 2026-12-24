"""Adapt a Seed mixed soundtrack to the native speaker-bound dubbing timeline."""
import json
import subprocess
import wave
from pathlib import Path

from runtime.utils import write_json


def bind_cues(rows, cues, duration):
    groups = [[] for _ in rows]
    last = 0
    for cue in cues:
        start, end = float(cue["start"]), min(duration, float(cue["end"]))
        if not 0 <= start < end or not cue["text"].strip():
            raise ValueError("Invalid Seed subtitle")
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
        bound.append(dict(row, start=group[0]["start"], end=min(duration, group[-1]["end"]),
                          status="translated", audio_only=not row["person_id"],
                          target_text="".join(c["text"] for c in group)))
    return bound


def run_stage(*, plan, output_dir, source_language, target_language):
    root = Path(output_dir)
    bundle = root.parent / ".seed"
    source = json.loads(Path(plan).read_text())
    duration = source["frames"] / source["fps"]
    cues = [json.loads(line) for line in (bundle / "subtitles.jsonl").read_text().splitlines() if line.strip()]
    if not cues:
        raise ValueError("No Seed translation subtitles")
    with wave.open(str(bundle / "seed.wav")) as audio:
        if abs(audio.getnframes() / audio.getframerate() - duration) > .15:
            raise ValueError("Seed soundtrack and video duration mismatch")
    rows = bind_cues(source["utterances"], cues, duration)
    speech = root / "speech"
    speech.mkdir(exist_ok=True)
    mix, drive = speech / "seed_mix.wav", speech / "seed_drive.wav"
    for path, hz, channels in [(mix, 48000, 2), (drive, 16000, 1)]:
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(bundle / "seed.wav"),
                        "-af", "apad", "-t", str(duration), "-ac", str(channels), "-ar", str(hz), str(path)], check=True)
    ids = [r["id"] for r in rows if r["status"] == "translated"]
    if not ids:
        raise ValueError("No Seed subtitles matched the original dialogue")
    write_json(root / "audio/audio_mix.json", dict(target_video=str(drive), mixed_audio_path=str(mix),
        speech_drive_path=str(drive), metadata=dict(target_speech_gain=1, skipped_replacements=[],
        accepted_replacement_ids=ids)))
    write_json(speech / "dialogue.json", dict(source_plan=str(plan), utterances=rows,
        source_language=source_language, target_language=target_language,
        seed_cues=[dict(c, end=min(c["end"], duration)) for c in cues],
        target_speech_path=str(drive), speaker_tracks={r["speaker_id"]: str(drive) for r in rows}))
