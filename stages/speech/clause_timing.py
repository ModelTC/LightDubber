"""Align well-supported clause onsets by moving silence inside one TTS take."""

import math
import re
import unicodedata

import numpy as np

from stages.speakers.bind import words_text


SENTENCE_END = re.compile(r"""(?:[。!?！？]+|\.(?![\w.]))["')\]”’」』）】]*""")
SOURCE_PAUSE_SECONDS = .24
INTERNAL_CLAUSE_PAUSE_SECONDS = .50
ANNOTATED_PAUSE_SECONDS = .08
HEURISTIC_PAUSE_SECONDS = .18
MIN_RETAINED_PAUSE_SECONDS = .20
NATURAL_PAUSE_FLOOR_SECONDS = .40
TARGET_EDGE_GUARD_SECONDS = .06
WORD_BOUNDARY_TOLERANCE_SECONDS = .10
SILENCE_GUARD_SECONDS = .025
MAX_ONSET_SHIFT_SECONDS = .8
SOURCE_PAUSE_TOLERANCE_SECONDS = .16


def _compact(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return "".join(char for char in normalized if char.isalnum())


def _clauses(text):
    clauses, start = [], 0
    for match in SENTENCE_END.finditer(text):
        clauses.append(text[start:match.end()].strip())
        start = match.end()
    remainder = text[start:].strip()
    if remainder:
        clauses.append(remainder)
    return clauses


def _quiet_runs(audio, rate, minimum):
    block = max(1, round(.01 * rate))
    count = len(audio) // block
    if not count:
        return []
    samples = audio[:count * block].reshape(count, block, -1)
    rms = np.sqrt(np.mean(samples ** 2, axis=(1, 2)))
    threshold = min(.004, .015 * float(rms.max()))
    if threshold <= 0:
        return []
    peak = np.max(np.abs(samples), axis=(1, 2))
    quiet = (rms <= threshold) & (peak <= 3 * threshold)
    edges = np.flatnonzero(np.diff(np.pad(quiet.astype(np.int8), 1))) * block
    return [(int(start), int(end)) for start, end in zip(edges[::2], edges[1::2])
            if end - start >= round(minimum * rate)]


def natural_pause_limit(record, waveform, rate):
    """Give the longest quiet stretch in the source room for target phrasing."""
    first, last = (round(record[key] * rate) for key in ("start", "end"))
    edge = round(TARGET_EDGE_GUARD_SECONDS * rate)
    clip = waveform[first:last]
    longest = max((end - start for start, end in _quiet_runs(clip, rate, SOURCE_PAUSE_SECONDS)
                   if start >= edge and end <= len(clip) - edge), default=0)
    return max(NATURAL_PAUSE_FLOOR_SECONDS, longest / rate + SOURCE_PAUSE_TOLERANCE_SECONDS)


def source_clause_anchors(record, waveform, rate):
    """Match punctuation to pauses measured in the separated source speech."""
    parts = record.get("source_parts") or [record]
    candidates = {}
    for left, right in zip(parts, parts[1:]):
        text = left["text"].rstrip()
        stops = list(SENTENCE_END.finditer(text))
        if stops and stops[-1].end() == len(text) and _compact(right["text"]):
            candidates[right["start"]] = (left["end"], SOURCE_PAUSE_SECONDS, {"next_part_id": right["id"]})

    for part in parts:
        words = part.get("words", ())
        for index, (left, right) in enumerate(zip(words, words[1:])):
            if (right["start"] - left["end"] < INTERNAL_CLAUSE_PAUSE_SECONDS
                    or not left["text"].rstrip().endswith((",", "，", ";", "；", ":", "："))):
                continue
            candidates[right["start"]] = (
                left["end"], INTERNAL_CLAUSE_PAUSE_SECONDS,
                {"next_part_id": part["id"], "source_begins_with": words_text(words[index + 1:])},
            )

    if not candidates:
        return []
    interval = record.get("source_interval", record)
    first, last = round(interval["start"] * rate), round(interval["end"] * rate)
    quiet_runs = [(first + start, first + end)
                  for start, end in _quiet_runs(waveform[first:last], rate, SOURCE_PAUSE_SECONDS)]
    anchors = []
    for next_start, (previous_end, minimum, clause) in sorted(candidates.items()):
        gap_start, onset = round(previous_end * rate), round(next_start * rate)
        if not first <= gap_start < onset < last:
            continue
        for quiet_start, quiet_end in quiet_runs:
            start, end = max(gap_start, quiet_start), min(onset, quiet_end)
            if (end - start >= max(round(minimum * rate), .6 * (onset - gap_start))
                    and onset - end <= round(WORD_BOUNDARY_TOLERANCE_SECONDS * rate)):
                anchors.append({**clause, "onset_seconds": onset / rate,
                                "pause_start_seconds": start / rate, "pause_end_seconds": end / rate})
                break
    return anchors


def _word_boundaries(clauses, words, rate, length):
    """Map text offsets onto complete target word intervals on this WAV."""
    tolerance = round(WORD_BOUNDARY_TOLERANCE_SECONDS * rate)
    tokens = []
    for word in words:
        if not isinstance(word, dict):
            return []
        text = word.get("word", word.get("text", ""))
        if not isinstance(text, str):
            return []
        compact = _compact(text)
        if not compact:
            continue
        start, end = word.get("start"), word.get("end")
        if not all(type(value) in (int, float) and math.isfinite(value) for value in (start, end)):
            return []
        start, end = round(start * rate), round(end * rate)
        if start < -tolerance or end > length + tolerance:
            return []
        start, end = max(0, start), min(length, end)
        if start > end or (tokens and start < tokens[-1][2]):
            return []
        tokens.append((compact, start, end))
    if "".join(clauses) != "".join(word[0] for word in tokens):
        return []
    boundaries, offset = {}, 0
    for left, right in zip(tokens, tokens[1:]):
        offset += len(left[0])
        if left[1] < left[2] and right[1] < right[2]:
            boundaries[offset] = (left[2], right[1])
    result, offset = [], 0
    for clause in clauses[:-1]:
        offset += len(clause)
        if offset not in boundaries:
            return []
        result.append(boundaries[offset])
    return result


def _target_pauses(audio, rate, clauses, words):
    minimum = ANNOTATED_PAUSE_SECONDS if words is not None else HEURISTIC_PAUSE_SECONDS
    guard = round(TARGET_EDGE_GUARD_SECONDS * rate)
    pauses = [(start, end) for start, end in _quiet_runs(audio, rate, minimum)
              if start >= guard and end <= len(audio) - guard]
    if words is not None:
        matches = []
        tolerance = round(WORD_BOUNDARY_TOLERANCE_SECONDS * rate)
        for left_end, right_start in _word_boundaries(clauses, words, rate, len(audio)):
            options = [(start, end) for start, end in pauses
                       if abs(start - left_end) <= tolerance and abs(end - right_start) <= tolerance]
            if len(options) != 1 or (matches and matches[-1][1] > options[0][0]):
                return []
            matches.append(options[0])
        return matches

    if len(pauses) != len(clauses) - 1:
        return []
    text_length = sum(map(len, clauses))
    text_offset = 0
    for clause, (start, end) in zip(clauses, pauses):
        text_offset += len(clause)
        if abs(text_offset / text_length - (start + end) / (2 * len(audio))) > .18:
            return []
    return pauses


def _seam(audio, left, right, remove, rate):
    guard = max(1, round(SILENCE_GUARD_SECONDS * rate))
    cuts = np.arange(left + guard, right - guard - remove + 1)
    if not len(cuts):
        return None
    edges = np.maximum(np.abs(audio[cuts - 1]), np.abs(audio[cuts + remove]))
    amplitude = edges if audio.ndim == 1 else edges.max(axis=1)
    best = int(amplitude.argmin())
    return int(cuts[best]) if amplitude[best] <= .001 else None


def trim_unanchored_pauses(audio, rate, target_samples, *, retain_seconds=MIN_RETAINED_PAUSE_SECONDS,
                           allow_partial=False):
    """Shorten quiet interior pauses without changing the spoken samples."""
    excess = len(audio) - target_samples
    if excess <= 0:
        return audio, 0

    retain = math.ceil(retain_seconds * rate)
    guard = max(1, round(TARGET_EDGE_GUARD_SECONDS * rate))
    pauses = [(start, end) for start, end in _quiet_runs(audio, rate, retain_seconds)
              if start >= guard and end <= len(audio) - guard and end - start > retain]
    pauses.sort(key=lambda span: span[1] - span[0], reverse=True)

    edits, remaining = [], excess
    for start, end in pauses:
        remove = min(remaining, end - start - retain)
        cut = _seam(audio, start, end, remove, rate)
        if cut is None:
            continue
        edits.append((cut, remove))
        remaining -= remove
        if not remaining:
            break
    trimmed = excess - remaining
    if not trimmed or (remaining and not allow_partial):
        return audio, 0

    pieces, cursor = [], 0
    for cut, remove in sorted(edits):
        pieces.append(audio[cursor:cut])
        cursor = cut + remove
    pieces.append(audio[cursor:])
    return np.concatenate(pieces), trimmed


def align_clauses(audio, rate, start_sample, record):
    """Return the same take with matched quiet spans resized inside its window.

    Target word times, when present, are relative to the supplied take. Unsafe
    or ambiguous edits leave the input unchanged.
    """
    anchors = record.get("clause_anchors") or ()
    if not anchors:
        return audio, []
    text = record["target_text"]
    clauses = [_compact(part) for part in (record.get("target_clauses") or _clauses(text))]
    if len(clauses) != len(anchors) + 1 or not all(clauses) or "".join(clauses) != _compact(text):
        return audio, []
    words = record.get("target_words")
    if "target_words" in record and not isinstance(words, (list, tuple)):
        return audio, []
    pauses = _target_pauses(audio, rate, clauses, words)
    if len(pauses) != len(anchors):
        return audio, []

    limit = record.get("window_end", record.get("allowed_interval", {}).get("end"))
    if limit is None:
        return audio, []
    tail_room = round(limit * rate) - start_sample - len(audio)
    edits, diagnostics, shift = [], [], 0
    for anchor, (left, right) in zip(anchors, pauses):
        wanted = round(anchor["onset_seconds"] * rate)
        previous = start_sample + right + shift
        delta = wanted - previous
        if abs(delta) <= round(.02 * rate):
            continue
        source_pause = anchor["pause_end_seconds"] - anchor["pause_start_seconds"]
        max_pause = round((source_pause + SOURCE_PAUSE_TOLERANCE_SECONDS) * rate)
        if abs(delta) > round(MAX_ONSET_SHIFT_SECONDS * rate):
            return audio, []
        if delta > 0:
            # A full move can overrun the last frame. Use only silence that fits
            # both the measured source pause and the available target timeline.
            delta = min(delta, max_pause - (right - left), tail_room - shift)
            if delta <= round(.02 * rate):
                continue
        remove = max(0, -delta)
        cut = _seam(audio, left, right, remove, rate)
        if cut is None:
            return audio, []
        edits.append((cut, remove, max(0, delta)))
        diagnostics.append({
            "next_part_id": anchor["next_part_id"],
            "method": "word_timestamps" if words is not None else "unique_quiet_pause",
            "previous_onset_seconds": previous / rate,
            "aligned_onset_seconds": (previous + delta) / rate,
            "silence_delta_seconds": delta / rate,
        })
        if previous + delta != wanted:
            diagnostics[-1]["source_onset_seconds"] = wanted / rate
        shift += delta

    if not edits or shift > tail_room:
        return audio, []
    pieces, cursor = [], 0
    for cut, remove, insert in edits:
        pieces.append(audio[cursor:cut])
        if insert:
            pieces.append(np.zeros((insert, *audio.shape[1:]), dtype=audio.dtype))
        cursor = cut + remove
    pieces.append(audio[cursor:])
    return np.concatenate(pieces), diagnostics
