"""Replay Seed audio against a trusted LightDubber output directory.

From LightDubber run python -m scripts.replay_seed OLD_OUTPUT SEED_DIR NEW_OUTPUT.
SEED_DIR must contain the identical source.mp4, seed.wav and target subtitles.jsonl.
Only use with non-overlapping dialogue. A masked mix is not a separated vocal stem.
"""
import filecmp
import json
import subprocess
import sys
import time
from pathlib import Path


def align(originals, cues):
    groups = [[] for _ in originals]
    previous = 0
    for cue in cues:
        start, end = cue["start"], cue["end"]
        if not previous <= start < end or not cue["text"].strip():
            raise ValueError("Invalid or overlapping subtitle")
        hits = [i for i, row in enumerate(originals)
                if min(row["end"], end) > max(row["start"], start)]
        if len(hits) != 1:
            raise ValueError(f"Ambiguous subtitle at {start}")
        groups[hits[0]].append(cue)
        previous = end
    if not all(groups):
        raise ValueError("Missing source dialogue")
    return [dict(row, start=g[0]["start"], end=g[-1]["end"],
                 target_text="".join(c["text"] for c in g), status="translated",
                 audio_only=not row["person_id"])
            for row, g in zip(originals, groups)]


def replay(old, seed, out):
    from runtime.execution import call_function
    from runtime.config import tbdub_endpoints

    request = json.loads((old / "run.json").read_text())["request"]
    if not filecmp.cmp(request["source"]["path"], seed / "source.mp4", shallow=False):
        raise ValueError("Seed source differs from original video")
    config = request["config"]
    source = old / "source_timed_plan.json"
    plan = json.loads(source.read_text())
    duration = plan["frames"] / plan["fps"]
    cues = [json.loads(line) for line in (seed / "subtitles.jsonl").read_text().splitlines()]
    import wave
    with wave.open(str(seed / "seed.wav")) as audio:
        if abs(audio.getnframes() / audio.getframerate() - duration) > 1 / plan["fps"]:
            raise ValueError("Audio differs from source timeline by more than one frame")
    rows = align(plan["utterances"], cues)
    if rows[-1]["end"] > duration:
        raise ValueError("Subtitle exceeds video duration")
    out.mkdir()
    mix, drive = out / "mix.wav", out / "drive.wav"
    for path, hz, channels in [(mix, 48000, 2), (drive, 16000, 1)]:
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(seed / "seed.wav"), "-af", "apad",
                        "-t", str(duration), "-ac", str(channels), "-ar", str(hz), str(path)], check=True)
    dialogue, manifest = out / "dialogue.json", out / "audio_mix.json"
    dialogue.write_text(json.dumps(dict(source_plan=str(source), utterances=rows,
        target_speech_path=str(drive), speaker_tracks={r["speaker_id"]: str(drive) for r in rows})))
    manifest.write_text(json.dumps(dict(target_video=str(drive), mixed_audio_path=str(mix),
        speech_drive_path=str(drive), metadata=dict(target_speech_gain=1, skipped_replacements=[],
        accepted_replacement_ids=[r["id"] for r in rows]))))

    def stage(module, **kwargs):
        start = time.monotonic()
        call_function(config["video_python"], "stages." + module, "run_stage", kwargs)
        print(module, round(time.monotonic() - start, 2), flush=True)

    render, native = out / "render_plan.json", out / "native_plan.json"
    stage("lipsync.plan", plan=source, dialogue=dialogue, audio_manifest=manifest, output_dir=out,
          context_seconds=config["context_seconds"], edit_context_seconds=config["edit_context_seconds"])
    stage("lipsync.crop", plan=render, output=native, landmarker=config["landmarker_model"])
    stage("lipsync.run", plan=native, output_dir=out / "render", server_url=tbdub_endpoints(config))
    stage("postprocess.run", plan=native, manifest=out / "render/render_manifest.json",
          output=out / "final.mp4", original_video=request["source"]["path"], output_mode="dubbing")


if __name__ == "__main__":
    replay(*(Path(arg).resolve() for arg in sys.argv[1:]))
