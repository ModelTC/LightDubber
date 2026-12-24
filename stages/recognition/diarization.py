"""Diarize the two audio timelines without transcribing either one."""

import subprocess

import numpy as np

from runtime.utils import write_json
from stages.recognition.model import diarize_nemotron3
from stages.recognition.utils import SAMPLE_RATE, read_mono


def run_stage(*, source_audio, target_audio, duration, diar_model, output, device="cuda:0"):
    source = read_mono(source_audio)
    # An MP4 can have an audio stream that carries only silence.
    if not np.any(source):
        write_json(output, {"source": [], "target": []})
        return
    data = subprocess.check_output([
        "ffmpeg", "-v", "error", "-nostdin", "-i", str(target_audio), "-map", "0:a:0",
        "-t", str(duration), "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-",
    ])
    target = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
    source_turns = diarize_nemotron3(source, len(source) / SAMPLE_RATE,
                                     model_path=diar_model, device=device)["diarization"]
    target_turns = (diarize_nemotron3(target, duration, model_path=diar_model, device=device)["diarization"]
                    if source_turns and np.any(target) else [])
    write_json(output, {"source": source_turns, "target": target_turns})
