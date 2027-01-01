"""Measure speech duration and fit it into pauses on a fixed video timeline."""

import math
import re

import numpy as np

MAX_TEMPO = 1.20
NATURAL_DURATION_TOLERANCE = .10
TIMING_POLICY = "fixed_timeline_v1"
ATEMPO_GUARD_SECONDS = .04
CJK = ("zh", "ja", "ko")
DEFAULT_RATES = {"zh": 4.7, "ja": 5., "ko": 4.}


def text_units(text, language):
    if language in CJK:
        return sum(character.isalnum() for character in text)
    return len(re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text))


def unit_budget(seconds, language, rate=None):
    return max(1, math.floor(max(0., seconds - .10) * (rate or DEFAULT_RATES.get(language, 2.5))))


def available_seconds(record):
    return max(0., record["window_end"] - record["window_start"])


def natural_duration_bounds(record):
    source = record["end"] - record["start"]
    window = available_seconds(record)
    upper = min(source, window) * MAX_TEMPO
    # Let a short reply use a verified pause at normal speed. Never stretch that pause further.
    return source * (1 - NATURAL_DURATION_TOLERANCE), max(upper, min(window, 1.6))


def spoken_seconds(record):
    return record["tts_duration"] - record.get("tts_preparation", {}).get("padded_trailing_seconds", 0.)


def placement(record):
    """Keep the original onset when possible, then use earlier silence."""
    duration = record["tts_duration"]
    capacity = available_seconds(record)
    if duration <= capacity + 1e-9:
        start = max(record["window_start"], min(record["start"], record["window_end"] - duration))
        return start, 1.0
    # Keep a small safety margin for frame rounding inside FFmpeg atempo.
    return record["window_start"], duration / max(.01, capacity - ATEMPO_GUARD_SECONDS)


class SourcePauses:
    """Constrain borrowed silence using the separated original speech waveform."""

    def __init__(self, waveform, rate):
        self.block_seconds = .02
        block = round(rate * self.block_seconds)
        count = len(waveform) // block
        audio = waveform[:count * block].reshape(count, block)
        rms = np.sqrt(np.mean(audio * audio, axis=1))
        floor = float(np.quantile(rms, .15)) if rms.size else 0.
        self.active = rms > np.clip(4 * floor, .0025, .006)

    def bound(self, boundary, limit):
        block = self.block_seconds
        left = limit < boundary
        if left:
            edge = math.ceil(boundary / block) - 1
            stop = max(0, math.floor(limit / block))
            active = np.flatnonzero(self.active[stop:edge + 1][::-1])
        else:
            edge = math.floor(boundary / block)
            stop = math.ceil(limit / block)
            active = np.flatnonzero(self.active[edge:stop])

        # A boundary can land inside a word. Follow the immediately connected
        # voice tail for up to 180 ms; later activity ends the borrowed pause.
        voice_tail = .08
        for offset in map(int, active):
            distance = offset * block
            if distance <= voice_tail and distance < .18:
                voice_tail = max(voice_tail, distance + .06)
                continue
            cut = (edge - offset + 1 if left else edge + offset) * block
            return min(boundary, max(limit, cut)) if left else max(boundary, min(limit, cut))
        return limit
