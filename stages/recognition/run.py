"""Qwen3-ASR、强对齐和 Nemotron 声学说话人标注。"""

import hashlib
from pathlib import Path

from runtime.paths import JobPaths
from runtime.progress import publish
from runtime.utils import write_json
from stages.recognition.model import diarize_nemotron3, transcribe_qwen3
from stages.recognition.utils import SAMPLE_RATE, label_words, read_mono


def run_stage(*, audio, output, language, asr_model, align_model, diar_model, device="cuda:0"):
    path = Path(audio).resolve()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    waveform = read_mono(path)
    duration = len(waveform) / SAMPLE_RATE
    with path.open("rb") as source:
        fingerprint = hashlib.file_digest(source, "sha256").hexdigest()

    publish("speakers")
    speakers = diarize_nemotron3(waveform, duration, model_path=diar_model, device=device)
    turns = speakers["diarization"]
    write_json(output.with_name(output.stem + "_diarization.json"), speakers)
    publish("recognition")
    asr = transcribe_qwen3(waveform, asr_model=asr_model, align_model=align_model,
                           language=language, device=device, turns=turns)
    asr.update(audio_sha256=fingerprint, duration=duration, source_audio=str(path))
    write_json(JobPaths.asr_windows(output), asr)
    write_json(output, {
        "duration": duration, "language": asr["language"],
        "detected_language_counts": asr["detected_language_counts"], "source_audio": str(path),
        "source_video": None, "audio_sha256": fingerprint, "segments": label_words(asr, turns),
        "diarization": turns, "models": {**asr["models"], **speakers["models"]},
    })
    print(f"Audio analysis: {output}", flush=True)
