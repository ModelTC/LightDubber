"""Verify suspicious dialogue edges against separated activity and local source ASR."""

from copy import deepcopy
import re
import statistics

import numpy as np

from runtime.utils import read_json, write_json
from runtime.languages import SOURCE_LANGUAGES
from stages.recognition.alignment import (
    equivalent_transcript, japanese_reading_converter, normalized_speech, read_local_alignment,
)
from stages.recognition.utils import SAMPLE_RATE

SOURCE_TIMING_POLICY = "acoustic_text_edges_v1"
BLOCK_SECONDS = .02
EDGE_GUARD_SECONDS = .08
MIN_PAUSE_SECONDS = .24
ALIGNMENT_TOLERANCE_SECONDS = .16


def edge_candidates(row, waveform, rate):
    """A long word containing quiet audio is suspicious, not necessarily incorrect."""
    words = row.get("words", ())
    if len(words) < 2 or row.get("untimed_words"):
        return []
    if any(w.get("start") is None or w.get("end") is None or w["end"] <= w["start"] for w in words):
        return []
    block = round(BLOCK_SECONDS * rate)
    first, last = round(row["start"] * rate), round(row["end"] * rate)
    clip = waveform[first:last]
    count = len(clip) // block
    if not count:
        return []
    rms = np.sqrt(np.mean(clip[:count * block].reshape(count, block).astype(np.float64) ** 2, axis=1))
    # A local floor tolerates residual separation noise without making low voice
    # an absolute amplitude test. Text verification still decides each repair.
    threshold = min(.004, max(.0002, 4 * float(np.quantile(rms, .15))))
    quiet = rms <= threshold
    edges = np.flatnonzero(np.diff(np.pad(quiet.astype(np.int8), 1)))
    pauses = [(first / rate + a * BLOCK_SECONDS, first / rate + b * BLOCK_SECONDS)
              for a, b in zip(edges[::2], edges[1::2]) if (b - a) * BLOCK_SECONDS >= MIN_PAUSE_SECONDS]
    result = []
    durations = [w["end"] - w["start"] for w in words]
    for side, index in (("start", 0), ("end", len(words) - 1)):
        word = words[index]
        others = durations[1:] if index == 0 else durations[:-1]
        if durations[index] < max(.8, 3 * statistics.median(others)):
            continue
        options = []
        for a, b in pauses:
            if side == "start":
                boundary = b - EDGE_GUARD_SECONDS
                valid = (a >= word["start"] - BLOCK_SECONDS and b < word["end"]
                         and boundary - row["start"] >= MIN_PAUSE_SECONDS
                         and word["end"] - boundary >= EDGE_GUARD_SECONDS)
            else:
                boundary = a + EDGE_GUARD_SECONDS
                valid = (a > word["start"] and b <= word["end"] + BLOCK_SECONDS
                         and row["end"] - boundary >= MIN_PAUSE_SECONDS
                         and boundary - word["start"] >= EDGE_GUARD_SECONDS)
            if valid:
                options.append((b - a, boundary, a, b))
        if options:
            _, boundary, a, b = max(options)
            result.append({"edge": side, "boundary": boundary, "pause": {"start": a, "end": b},
                           "activity_threshold": threshold})
    return result


def shares_dialogue_text(text, excluded, language):
    """Reject full or partial dialogue in discarded audio, including repeated words."""
    reference, fragment = normalized_speech(text), normalized_speech(excluded)
    if not fragment:
        return False
    if fragment in reference or reference in fragment:
        return True
    tokens = lambda value: set(re.findall(r"[^\W\d_]+", value.casefold()))
    if tokens(text) & tokens(excluded):
        return True
    if language == "ja":
        converter = japanese_reading_converter()
        reading = lambda value: "".join(part["hira"] for part in converter.convert(value))
        if reading(fragment) in reading(reference):
            return True
    # Scripts without whitespace need a conservative character check as well.
    cjk = lambda value: {c for c in value if "\u3400" <= c <= "\u9fff" or "\u3040" <= c <= "\u30ff" or "\uac00" <= c <= "\ud7af"}
    return bool(cjk(reference) & cjk(fragment))


def verify_edge(row, candidate, speech, source, rate, language, recognize, align):
    """Move only one outer word edge; never redistribute or truncate interior words."""
    side, boundary = candidate["edge"], candidate["boundary"]
    old = row[side]
    start, end = row["start"], row["end"]
    diagnostic = {**candidate, "original_boundary": old, "status": "unresolved"}
    cache = {}

    def transcript(a, b):
        key = round(a * SAMPLE_RATE), round(b * SAMPLE_RATE)
        if key not in cache:
            cache[key] = recognize(source[key[0]:key[1]], language)["transcription"]
        return cache[key]

    # Both a tight and a padded crop must contain the complete same phrase.
    # This is bounded verification, not a search for the shortest recognizable WAV.
    crops = ([(boundary, end), (max(start, boundary - 2 * EDGE_GUARD_SECONDS), end)] if side == "start"
             else [(start, boundary), (start, min(end, boundary + 2 * EDGE_GUARD_SECONDS))])
    texts = [transcript(a, b) for a, b in crops]
    diagnostic["candidate_transcripts"] = texts
    if not all(equivalent_transcript(row["text"], text, language) for text in texts):
        diagnostic["reason"] = "incomplete_or_unstable_transcript"
        return None, diagnostic
    excluded_start, excluded_end = (start, boundary) if side == "start" else (boundary, end)
    excluded = transcript(excluded_start, excluded_end)
    diagnostic["excluded_transcript"] = excluded
    if shares_dialogue_text(row["text"], excluded, language):
        diagnostic["reason"] = "discarded_audio_contains_dialogue"
        return None, diagnostic
    discarded = speech[round(excluded_start * rate):round(excluded_end * rate)]
    block = round(BLOCK_SECONDS * rate)
    count = len(discarded) // block
    levels = (np.sqrt(np.mean(discarded[:count * block].reshape(count, block).astype(np.float64) ** 2, axis=1))
              if count else np.empty(0))
    if np.count_nonzero(levels > candidate["activity_threshold"]) * BLOCK_SECONDS >= .08 and not normalized_speech(excluded):
        diagnostic["reason"] = "unrecognized_audible_prefix_or_suffix"
        return None, diagnostic
    local = [read_local_alignment(align, source, language, row["text"], a, b) for a, b in crops]
    if not all(local):
        diagnostic["reason"] = "local_alignment_failed"
        return None, diagnostic
    # The opposite edge of the suspect word must agree across crops and with
    # the original. Otherwise this may be a real drawn-out syllable or a repeat.
    anchor = "end" if side == "start" else "start"
    index = 0 if side == "start" else -1
    original = row["words"][index]
    edge_text = original.get("text", original.get("word", ""))
    if any(not equivalent_transcript(edge_text, words[index]["word"], language) for words in local):
        diagnostic["reason"] = "incompatible_word_segmentation"
        return None, diagnostic
    anchors = [words[index][anchor] for words in local] + [original[anchor]]
    if max(anchors) - min(anchors) > ALIGNMENT_TOLERANCE_SECONDS + 1e-6:
        diagnostic["reason"] = "unstable_word_anchor"
        return None, diagnostic
    updated = deepcopy(row)
    updated[side] = boundary
    updated["words"][index][side] = boundary
    updated["words"][index]["alignment_method"] = SOURCE_TIMING_POLICY
    parts = updated.get("source_parts", ())
    if parts:
        part = parts[index]
        part[side] = boundary
        part["words"][index][side] = boundary
        part["words"][index]["alignment_method"] = SOURCE_TIMING_POLICY
    updated.setdefault("raw_source_interval", {"start": start, "end": end})
    diagnostic.update(status="applied", verified_boundary=boundary, anchor_times=anchors)
    return updated, diagnostic


def refine_dialogue_boundaries(plan, speech, source, rate, recognize, align, *, source_language=None):
    """Validate all eligible rows, independently of visual identity or face tracks."""
    result = deepcopy(plan)
    diagnostics = []
    for index, row in enumerate(result["utterances"]):
        if (row.get("manual_timing") or any(part.get("manual_timing") for part in row.get("source_parts", ()))
                or not row.get("human_speech", True) or not row.get("requires_translation", True)):
            continue
        candidates = edge_candidates(row, speech, rate)
        if not candidates:
            continue
        conflict = (len(row.get("speaker_ids", ())) > 1 or any(
            other["id"] != row["id"] and min(other["end"], row["end"]) > max(other["start"], row["start"])
            for other in plan["utterances"]))
        checks = []
        for candidate in candidates:
            if conflict:
                checks.append({**candidate, "status": "unresolved", "reason": "overlapping_speech"})
                continue
            if row["end"] - row["start"] > 15:
                checks.append({**candidate, "status": "unresolved", "reason": "verification_window_too_long"})
                continue
            language = row.get("source_language") or source_language
            if language not in SOURCE_LANGUAGES:
                checks.append({**candidate, "status": "unresolved", "reason": "unknown_source_language"})
                continue
            updated, check = verify_edge(row, candidate, speech, source, rate, language, recognize, align)
            checks.append(check)
            if updated is not None:
                row = updated
        row["source_timing_verification"] = {"policy": SOURCE_TIMING_POLICY, "checks": checks}
        result["utterances"][index] = row
        diagnostics.append({"id": row["id"], "checks": checks})
    result.setdefault("diagnostics", {})["source_timing_verification"] = {
        "policy": SOURCE_TIMING_POLICY, "utterances": diagnostics}
    return result


def run_stage(*, plan, speech_source, source_mix, asr_model, align_model, output, source_language=None, device="cuda:0"):
    import soundfile as sf
    from scipy.signal import resample_poly
    from stages.recognition.model import QwenForcedAligner, qwen_asr, recognize_qwen3
    from stages.recognition.utils import release
    import torch

    source_plan = read_json(plan)
    duration = source_plan["frames"] / source_plan["fps"]
    speech, rate = sf.read(speech_source, dtype="float32", always_2d=True)
    source, source_rate = sf.read(source_mix, dtype="float32", always_2d=True)
    if rate != 48000 or source_rate != rate or len(speech) != len(source) or len(speech) != round(duration * rate):
        raise ValueError("Boundary verification audio must share the plan's 48kHz timeline")
    speech = speech.mean(axis=1)
    source = resample_poly(source.mean(axis=1), 1, 3)
    recognizer = aligner = None

    def recognize(clip, language):
        nonlocal recognizer
        if recognizer is None:
            recognizer = qwen_asr(asr_model, device)
        return recognize_qwen3(*recognizer, clip, language, max_new_tokens=256)

    def align(clip, text, language):
        nonlocal aligner
        if aligner is None:
            aligner = QwenForcedAligner(align_model, device)
        return aligner.align(clip, text, language)

    try:
        refined = refine_dialogue_boundaries(source_plan, speech, source, rate, recognize, align,
                                             source_language=source_language)
        write_json(output, refined)
    finally:
        if aligner is not None:
            aligner.close()
        del recognizer
        release(torch, device)
