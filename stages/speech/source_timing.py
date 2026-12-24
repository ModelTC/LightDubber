"""Recover unreliable source turn edges from foreground and active-speaker tracks."""

import math

import numpy as np

from stages.speakers.bind import frame_evidence


# Reuse the active-speaker support and pause limits used by speaker binding.
ASD_MARGIN = .25
ANCHOR_SECONDS = .4
MIN_ACTIVITY_SECONDS = .08
OPENING_LEAD_SECONDS = .24
OPENING_PROBE_SECONDS = .8
OPENING_SPEECH_SECONDS = .12
MAX_VOICE_REFERENCE_SECONDS = 10
MIN_REFERENCE_SUPPORT = .9
MAX_REFERENCE_GAP_SECONDS = .16
REPAIRED_TIMESTAMPS = {"local_forced_alignment", "diarization_estimate", "verified_phrase_asr"}


def frame_rms(waveform, rate, fps, frames):
    edges = np.clip(np.rint(np.arange(frames + 1) * rate / fps).astype(np.int64), 0, len(waveform))
    squared = np.square(waveform, dtype=np.float64)
    cumulative = np.concatenate(([0.], np.cumsum(squared)))
    return np.sqrt(np.diff(cumulative[edges]) / np.maximum(1, np.diff(edges)))


def active_ranges(mask, start, end, minimum):
    edges = np.flatnonzero(np.diff(np.r_[False, mask[start:end], False])).reshape(-1, 2)
    return [(start + int(a), start + int(b)) for a, b in edges if b - a >= minimum]


def opening_speech(rms, own_active, opposing, lead, limit, fps):
    """Separate a quiet opening event from a stronger, visually supported onset."""
    first, last = lead
    max_lead = math.ceil(OPENING_LEAD_SECONDS * fps)
    if first >= max_lead or last - first > max_lead:
        return None
    peak = float(rms[first:last].max())
    quiet_end = last + math.ceil(MIN_ACTIVITY_SECONDS * fps)
    limit = min(limit, math.floor(OPENING_PROBE_SECONDS * fps))
    if quiet_end >= limit or np.any(rms[last:quiet_end] > peak / 4):
        return None
    strong_voice = own_active & (rms >= 3 * peak)
    minimum = math.ceil(OPENING_SPEECH_SECONDS * fps)
    runs = active_ranges(strong_voice, quiet_end, limit, minimum)
    if not runs:
        return None
    onset, _ = runs[0]
    if np.any(rms[last:onset] > peak) or np.any(opposing[first:onset]):
        return None
    return last, onset


def uncertain_edge(part, person, at_start):
    if part.get("person_id") is None:
        return True
    words = part.get("words", [])
    return (part["person_id"] == person and bool(words)
            and words[0 if at_start else -1].get("alignment_method") in REPAIRED_TIMESTAMPS
            and not verified_word_alignment(words[0 if at_start else -1]))


def verified_word_alignment(word):
    """Independent full-text verification makes local word times ordinary anchors."""
    repair = word.get("alignment_repair")
    return (word.get("alignment_method") == "local_forced_alignment"
            and isinstance(repair, list) and len(repair) == 2
            and str(repair[1]).startswith("verified_displacement_"))


def known_voice_continuation(part, row):
    parent_voice = set(row.get("acoustic_speaker_ids", ()))
    part_voice = set(part.get("acoustic_speaker_ids", ()))
    return bool(part_voice) and part_voice == parent_voice


def source_turn_activity(row, parts, rms, scores, fps, lower, upper, pause_frames, opening_limit,
                         *, contiguous=False):
    person = row["person_id"]
    own = scores[person]
    strongest_other = np.full(len(rms), -np.inf)
    for other, values in scores.items():
        if other != person:
            np.maximum(strongest_other, values, out=strongest_other)
    own_active = (own >= ASD_MARGIN) & (own >= strongest_other + ASD_MARGIN)

    confirmed = np.zeros(len(rms), dtype=bool)
    for part in parts:
        if part.get("person_id") == person:
            confirmed[math.floor(part["start"] * fps):math.ceil(part["end"] * fps)] = True
    visual_anchor = own_active & confirmed
    required = math.ceil(ANCHOR_SECONDS * fps)
    if contiguous:
        # A short forced alignment can cover only the middle syllable. Require
        # agreement over half its frames, with at least two frames of evidence.
        required = min(required, max(2, math.ceil(np.count_nonzero(confirmed) / 2)))
    if np.count_nonzero(visual_anchor) < required:
        return None

    # Relative level avoids treating weak separator bleed as offscreen dialogue.
    gate = max(float(np.clip(4 * np.quantile(rms, .15), .0025, .006)),
               .10 * float(np.median(rms[visual_anchor])))
    foreground = rms >= gate
    supported = foreground & own_active
    visual_voice = supported & confirmed
    if np.count_nonzero(visual_voice) < required:
        return None

    opposing = (strongest_other >= ASD_MARGIN) & (strongest_other >= own + ASD_MARGIN) & foreground
    minimum = max(2, math.ceil(MIN_ACTIVITY_SECONDS * fps))
    min_frame = max(0, math.ceil(lower * fps - 1e-9))
    max_frame = min(len(rms), math.floor(upper * fps + 1e-9))
    runs = active_ranges(supported, min_frame, max_frame, minimum)
    anchors = [index for index, (start, end) in enumerate(runs) if np.any(visual_voice[start:end])]
    if not anchors:
        return None
    first, last = anchors[0], anchors[-1]
    while first and (runs[first][0] - runs[first - 1][1] <= pause_frames
                     and not np.any(opposing[runs[first - 1][1]:runs[first][0]])):
        first -= 1
    while last + 1 < len(runs) and (runs[last + 1][0] - runs[last][1] <= pause_frames
                                  and not np.any(opposing[runs[last][1]:runs[last + 1][0]])):
        last += 1
    opening = opening_speech(rms, own_active, opposing, runs[first], opening_limit, fps) if opening_limit else None
    onset = runs[first][0] if opening is None else opening[1]
    competing = foreground & (strongest_other >= ASD_MARGIN)
    return onset, runs[last][1], foreground, minimum, opening, supported, competing


def supports_voice_reference(row, shots, fps, foreground, supported, competing, *, single_part=False):
    """Require evidence that a repaired merged clip contains only the bound voice."""
    parts = row.get("source_parts", ())
    if len(parts) < (1 if single_part else 2) or row.get("speaker_identity_source") != "bound_visual_person":
        return False
    start, end = row["start"], row["end"]
    if end - start > MAX_VOICE_REFERENCE_SECONDS:
        return False
    first, last = math.floor(start * fps + 1e-9), math.ceil(end * fps - 1e-9)
    if not any(shot["start_frame"] <= first < last <= shot["end_frame"] for shot in shots):
        return False

    voices = set(row.get("acoustic_speaker_ids", ()))
    if len(voices) > 1:
        return False
    for part in parts:
        if part["start"] >= end or part["end"] <= start:
            continue
        part_voices = set(part.get("acoustic_speaker_ids", ()))
        if (part.get("person_id") not in (None, row["person_id"])
                or not part.get("human_speech", True)
                or len(part.get("source_speaker_ids", part.get("speaker_ids", ()))) > 1
                or len(part_voices) > 1
                or (voices and part_voices and voices.isdisjoint(part_voices))):
            return False

    interval = slice(first, last)
    audible = foreground[interval]
    supported = supported[interval]
    voiced = np.count_nonzero(audible)
    max_gap = math.ceil(MAX_REFERENCE_GAP_SECONDS * fps)
    return (voiced > 0
            and not np.any(competing[interval])
            and np.count_nonzero(supported) >= MIN_REFERENCE_SUPPORT * voiced
            and not active_ranges(audible & ~supported, 0, len(audible), max_gap))


def refine_source_intervals(plan, waveform, rate):
    """Return a copy of the turn list with only strongly supported repairs applied."""
    rows = plan["utterances"]
    if not plan.get("tracks"):
        return list(rows)
    candidates = [
        (index, row) for index, row in enumerate(rows)
        if not row.get("manual_timing", False) and row.get("human_speech", True)
        and row.get("person_id") is not None and len(row["speaker_ids"]) == 1
    ]
    if not candidates:
        return list(rows)

    fps, frames = plan["fps"], plan["frames"]
    duration = frames / fps
    first_shot_end = next((shot["end_frame"] for shot in plan.get("shots", ()) if shot["start_frame"] == 0), 0)
    pause_seconds = plan.get("diagnostics", {}).get("speaker_turn_merging", {}).get("max_gap_seconds", .8)
    pause_frames = math.ceil(pause_seconds * fps)
    track_to_person = {track["id"]: track["person_id"] for track in plan["tracks"]}
    evidence = frame_evidence(plan, {"track_to_person": track_to_person, "tracks": []})
    scores = {}
    for person, values in evidence.items():
        scores[person] = np.full(frames, -np.inf)
        scores[person][list(values)] = list(values.values())
    rms = frame_rms(waveform, rate, fps, frames)
    corrected = list(rows)

    speech = sorted((index for index, row in enumerate(rows) if row.get("human_speech", True)),
                    key=lambda index: (rows[index]["start"], rows[index]["end"]))
    previous_ends = np.maximum.accumulate([rows[index]["end"] for index in speech])
    speech_order = {index: order for order, index in enumerate(speech)}
    for index, row in sorted(candidates, key=lambda item: speech_order[item[0]]):
        person = row["person_id"]
        if person not in scores:
            continue
        order = speech_order[index]
        lower = max(float(previous_ends[order - 1]), corrected[speech[order - 1]]["end"]) if order else 0.
        upper = rows[speech[order + 1]]["start"] if order + 1 < len(speech) else duration
        start, end = row["start"], row["end"]
        if lower > start or upper < end:
            continue

        parts = row.get("source_parts") or [row]
        first_part, last_part = parts[0], parts[-1]
        uncertain_start = uncertain_edge(first_part, person, True)
        uncertain_end = uncertain_edge(last_part, person, False)
        contiguous = not (uncertain_start or uncertain_end)
        join_frames = pause_frames
        if contiguous:
            # Ordinary alignments may extend only through adjacent syllables,
            # never through the longer pauses used to merge a speaker's turns.
            join_frames = math.floor(MAX_REFERENCE_GAP_SECONDS * fps)
            first_frame = math.floor(start * fps + 1e-9)
            last_frame = math.ceil(end * fps - 1e-9)
            for shot in plan.get("shots", ()):
                if shot["start_frame"] <= first_frame < shot["end_frame"]:
                    lower = max(lower, shot["start_frame"] / fps)
                if shot["start_frame"] < last_frame <= shot["end_frame"]:
                    upper = min(upper, shot["end_frame"] / fps)
        opening_limit = 0
        words = first_part.get("words", ())
        phrase_onset = bool(words and words[0].get("alignment_method") == "verified_phrase_asr")
        if order == 0 and uncertain_start:
            # A verified phrase has a reliable transcript but only a coarse start.
            # Check for a distinct quiet event before its speech, inside that phrase.
            limit = words[0]["end"] if phrase_onset else start - ANCHOR_SECONDS
            opening_limit = max(0, min(first_shot_end, math.floor(limit * fps)))
        activity = source_turn_activity(row, parts, rms, scores, fps, lower, upper, join_frames, opening_limit,
                                        contiguous=contiguous)
        if activity is None:
            continue
        first, last, foreground, minimum, opening, supported, competing = activity
        if contiguous:
            start, end = min(start, first / fps), max(end, last / fps)
        if uncertain_start and abs(first / fps - start) >= 1 / fps:
            protected = (first / fps > start and
                         (known_voice_continuation(first_part, row) or
                          bool(active_ranges(foreground, math.floor(start * fps), first, minimum))))
            if not protected or (phrase_onset and opening is not None):
                start = first / fps
        if uncertain_end and abs(last / fps - end) >= 1 / fps:
            protected = (last / fps < end and
                         (known_voice_continuation(last_part, row) or
                          bool(active_ranges(foreground, last, math.ceil(end * fps), minimum))))
            if not protected:
                end = last / fps
        # Independent audio/text checks own verified outer edges. Visual
        # activity may still refine the opposite, unverified edge.
        for check in row.get("source_timing_verification", {}).get("checks", ()):
            if check["status"] == "applied":
                if check["edge"] == "start":
                    start = row["start"]
                else:
                    end = row["end"]
        if start < end and (start != row["start"] or end != row["end"]):
            corrected[index] = {
                **row, "start": start, "end": end,
                "raw_source_interval": row.get("raw_source_interval", {"start": row["start"], "end": row["end"]}),
                "source_timing_adjustment": {
                    "method": "contiguous_foreground_and_active_speaker" if contiguous else "foreground_and_active_speaker",
                    "start_shift_seconds": start - row["start"], "end_shift_seconds": end - row["end"],
                },
            }
            repaired = corrected[index]
            if opening is not None:
                repaired["source_timing_adjustment"]["opening_event_end"] = opening[0] / fps
            if supports_voice_reference(repaired, plan.get("shots", ()), fps, foreground, supported, competing,
                                        single_part=contiguous):
                repaired["voice_reference_interval"] = {"start": start, "end": end}
    return corrected
