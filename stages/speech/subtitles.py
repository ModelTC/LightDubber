"""Align subtitles on final retimed speech, never on the source-language clock."""
import math
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from stages.recognition.utils import punctuated_words


def absolute_words(words, start, duration):
    result = []
    previous = 0.
    for word in words:
        text = str(word.get("word", word.get("text", ""))).strip()
        first, last = word.get("start"), word.get("end")
        if (not text or not all(type(value) in (int, float) and math.isfinite(value) for value in (first, last))
                or first < -.1 or last > duration + .1 or first < previous - 1e-6 or last < first):
            raise ValueError("Invalid final-audio word alignment")
        first, last = max(0., first), min(duration, last)
        if last < first:
            raise ValueError("Word is outside final speech")
        result.append({"text": text, "start": round(start + first, 6), "end": round(start + last, 6)})
        previous = last
    if not result or not any(word["end"] > word["start"] for word in result):
        raise ValueError("Final-audio alignment has no timed speech anchors")
    return result


def align_target_subtitles(utterances, aligner, language):
    rows = [row for row in utterances if row.get("status") == "translated" and row.get("target_text")]
    for row in rows:
        row.pop("target_words", None)
        row["target_word_alignment"] = {"status": "unavailable", "language": language}
    if aligner is None:
        return
    for start in range(0, len(rows), 4):
        batch = rows[start:start + 4]
        requests, durations = [], []
        for row in batch:
            audio, rate = sf.read(row["tts_aligned_path"], dtype="float32", always_2d=True)
            durations.append(len(audio) / rate)
            mono = audio.mean(axis=1)
            divisor = math.gcd(rate, 16000)
            requests.append((resample_poly(mono, 16000 // divisor, rate // divisor), row["target_text"], language))
        try:
            aligned = aligner.align_batch(requests)
            if len(aligned) != len(batch):
                raise ValueError("Incomplete final-audio alignment batch")
        except (RuntimeError, ValueError) as error:
            print(f"Final subtitle alignment batch unavailable: {type(error).__name__}", flush=True)
            aligned = []
            for request in requests:
                try:
                    aligned.append(aligner.align(*request))
                except (RuntimeError, ValueError) as error:
                    print(f"Final subtitle alignment unavailable: {type(error).__name__}", flush=True)
                    aligned.append([])
        for row, words, duration in zip(batch, aligned, durations, strict=True):
            try:
                row["target_words"] = absolute_words(punctuated_words(words, row["target_text"]), row["start"], duration)
            except ValueError as error:
                row["target_word_alignment"]["reason"] = str(error)
                continue
            row["target_word_alignment"] = {"status": "ready", "language": language,
                "method": "qwen3_forced_aligner", "audio": "final_retimed_speech"}
