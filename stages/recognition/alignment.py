"""Repair locally collapsed word times while preserving the recognized words."""

import math
import re
import unicodedata
from functools import lru_cache

from stages.recognition.mixed_language import _script
from stages.recognition.utils import SAMPLE_RATE, WORD_GAP_SECONDS, punctuated_words

TIMESTAMP_STEP = .08


def collapsed_ranges(words):
    """Find compressed runs; one untimed function word is common at 80 ms resolution."""
    ranges = []
    first = 0
    while first < len(words):
        if words[first]["end"] > words[first]["start"]:
            first += 1
            continue
        last = first + 1
        while last < len(words) and words[last]["end"] <= words[last]["start"]:
            last += 1
        text = "".join(word["word"] for word in words[first:last])
        standalone = first == 0 or re.search(r"[。！？.!?][\"'”’）)]*\s*$", words[first - 1]["word"])
        if last - first > 1 or standalone and re.search(r"[。！？.!?]", text):
            # Re-align an anchor on each side so the local model hears the words in context.
            start, end = max(0, first - 1), min(len(words), last + 1)
            if ranges and start < ranges[-1][1]:
                ranges[-1] = ranges[-1][0], end
            else:
                ranges.append((start, end))
        first = last
    if words and not any(word["end"] > word["start"] for word in words):
        return [(0, len(words))]
    return ranges


def matching_turn(first, last, turns):
    """Use a single acoustic turn to bound a repair only when no rival turn shares it."""
    overlapping = [turn for turn in turns if min(last, turn["end"]) - max(first, turn["start"]) > .08]
    if len(overlapping) != 1:
        return None
    turn = overlapping[0]
    if min(last, turn["end"]) - max(first, turn["start"]) >= .6 * (last - first):
        return turn
    return None


def estimate_missing_times(words, turn, first, last):
    """Spread missing times only through unclaimed space in a confirmed speaker turn."""
    if turn is None:
        return words
    first, last = max(first, turn["start"]), min(last, turn["end"])
    repaired = list(words)
    start = 0
    while start < len(words):
        if words[start]["end"] > words[start]["start"]:
            start += 1
            continue
        end = start + 1
        while end < len(words) and words[end]["end"] <= words[end]["start"]:
            end += 1
        left = max(first, words[start - 1]["end"]) if start else first
        right = min(last, words[end]["start"]) if end < len(words) else last
        if right - left >= TIMESTAMP_STEP * (end - start):
            # Prefer word length to a flat split, with a minimum for single-letter words.
            weights = [max(2, sum(character.isalnum() for character in row["word"]))
                       for row in words[start:end]]
            duration, total = right - left, sum(weights)
            position = left
            for index, weight in zip(range(start, end), weights):
                stop = right if index == end - 1 else position + duration * weight / total
                repaired[index] = {**words[index], "start": position, "end": stop,
                                   "alignment_method": "diarization_estimate"}
                position = stop
        start = end
    return repaired


def clip_word_times(words, duration):
    """Allow one decoder timestamp tick at the edge of a cropped waveform."""
    clipped = []
    for word in words:
        start, end = word["start"], word["end"]
        if not (math.isfinite(start) and math.isfinite(end) and
                0 <= start <= end <= duration + TIMESTAMP_STEP):
            raise ValueError("Forced-alignment word timestamp is outside the source audio")
        clipped.append({**word, "start": min(start, duration), "end": min(end, duration)})
    return clipped


def read_local_alignment(align, clip, language, text, first, last):
    begin_sample, end_sample = round(first * SAMPLE_RATE), round(last * SAMPLE_RATE)
    if end_sample - begin_sample < round(TIMESTAMP_STEP * SAMPLE_RATE):
        return []
    start = begin_sample / SAMPLE_RATE
    region = clip[begin_sample:end_sample]
    try:
        words = clip_word_times(punctuated_words(align(region, text, language), text), len(region) / SAMPLE_RATE)
    except ValueError:
        return []
    if any(word["start"] < previous["end"] - 1e-6 for previous, word in zip(words, words[1:])):
        return []
    return [{**word, "start": word["start"] + start, "end": word["end"] + start,
             "alignment_method": "local_forced_alignment"} for word in words]


def missing_units(words):
    return sum(sum(character.isalnum() for character in word["word"]) for word in words
               if word["end"] <= word["start"])


def repair_word_times(raw, transcript, clip, language, align, turns=()):
    duration = len(clip) / SAMPLE_RATE
    words = clip_word_times(punctuated_words(raw, transcript), duration)
    ranges = collapsed_ranges(words)
    result, diagnostics = [], []
    previous = 0
    for first, last in ranges:
        original = words[first:last]
        left = words[first - 1]["end"] if first else 0.
        right = words[last]["start"] if last < len(words) else duration
        start, end = original[0]["start"], original[-1]["end"]
        evidence_start, evidence_end = (start, end) if end > start else (
            max(left, start - .25), min(right, end + .35))
        turn = matching_turn(evidence_start, evidence_end, turns)
        crop_start = max(left, min(start - .25, turn["start"] - .16 if turn else start))
        crop_end = min(right, max(end + .35, turn["end"] + .16 if turn else end))
        text = "".join(word["word"] for word in original)
        local = read_local_alignment(align, clip, language, text, crop_start, crop_end)
        candidates = [original, estimate_missing_times(original, turn, crop_start, crop_end)]
        if local:
            candidates.append(estimate_missing_times(local, turn, crop_start, crop_end))
        # Keep the model result when it recovers at least as much as the fallback.
        best = min(reversed(candidates), key=missing_units)
        if missing_units(best) >= missing_units(original):
            best = original
        if best is not original and turn is not None:
            # Keep a continuation attached when its recovered time is just outside
            # the detected turn. Real per-word overlap still takes precedence.
            best = [{**word, "alignment_repair": first, "alignment_speaker_hint": turn["speaker_id"]}
                    if max(turn["start"] - word["end"], word["start"] - turn["end"]) <= .2 else word
                    for word in best]
        methods = sorted({word["alignment_method"] for word in best if "alignment_method" in word})
        diagnostics.append({"text": text.strip(), "crop_start": crop_start, "crop_end": crop_end,
                            "missing_characters_before": missing_units(original), "missing_characters_after": missing_units(best),
                            "methods": methods})
        result.extend(words[previous:first])
        result.extend(best)
        previous = last
    result.extend(words[previous:])
    return result, diagnostics


def phrase_ranges(words):
    """Keep source punctuation as the boundary for local alignment checks."""
    first = 0
    for index, word in enumerate(words):
        if index + 1 < len(words) and not re.search(r"[，,;；:：。！？.!?][\"'”’」）)]*\s*$", word["word"]):
            continue
        last = index + 1
        yield first, last
        first = last


def collapsed_phrases(words):
    """Locate punctuated phrases whose remaining word times cannot place the text."""
    phrases = []
    for first, last in phrase_ranges(words):
        phrase = words[first:last]
        missing = sum(row["end"] <= row["start"] for row in phrase)
        has_gap = any(right["start"] - left["end"] > WORD_GAP_SECONDS for left, right in zip(phrase, phrase[1:]))
        if missing >= 2 and missing * 2 >= len(phrase) and has_gap:
            text = "".join(row["word"] for row in phrase)
            if _script(text) not in {None, "mixed", "unknown"}:
                phrases.append((first, last, text))
    return phrases


def internal_alignment_gap(words):
    return any(right["start"] - left["end"] > WORD_GAP_SECONDS
               for first, last in phrase_ranges(words)
               for left, right in zip(words[first:last], words[first + 1:last]))


def displaced_phrase_candidates(words, turns, duration):
    """Find sentence fragments whose separated words contradict acoustic turns."""
    phrases = list(phrase_ranges(words))
    candidates, consumed = [], 0
    for position, (first, last) in enumerate(phrases):
        phrase = words[first:last]
        if first < consumed or not internal_alignment_gap(phrase):
            continue
        overlaps = [(sum(max(0., min(word["end"], turn["end"]) - max(word["start"], turn["start"]))
                         for word in phrase), turn) for turn in turns]
        if not overlaps:
            continue
        support, anchor = max(overlaps, key=lambda item: item[0])
        timed = sum(word["end"] - word["start"] for word in phrase)
        if support < min(TIMESTAMP_STEP, timed / 2):
            continue
        if all(anchor["start"] - TIMESTAMP_STEP <= word["start"]
               and word["end"] <= anchor["end"] + TIMESTAMP_STEP for word in phrase):
            continue
        # A following untimed reaction may have been attached to the displaced
        # tail. Verify it with the source phrase instead of inheriting that time.
        for next_first, next_last in phrases[position + 1:]:
            if next_first != last or any(word["end"] > word["start"] for word in words[next_first:next_last]):
                break
            last = next_last
        lower = words[first - 1]["end"] if first else 0.
        upper = words[last]["start"] if last < len(words) else duration
        end = anchor["end"]
        if last > phrases[position][1]:
            end = max(turn["end"] for turn in turns if anchor["start"] <= turn["start"] < upper)
        # A diarization turn can clip a quiet ending. Widen only inside this
        # sentence and stop before the next competing turn.
        start = max(lower, anchor["start"] - 4 * TIMESTAMP_STEP)
        end = min(upper, max(end + 2 * TIMESTAMP_STEP, anchor["start"] + 1.4))
        for turn in turns:
            if turn["speaker_id"] == anchor["speaker_id"]:
                continue
            if turn["start"] >= anchor["end"]:
                end = min(end, turn["start"])
            if turn["end"] <= anchor["start"]:
                start = max(start, turn["end"])
        speakers = {turn["speaker_id"] for turn in turns
                    if min(end, turn["end"]) - max(start, turn["start"]) > TIMESTAMP_STEP}
        if len(speakers) != 1 or not 2 * TIMESTAMP_STEP <= end - start <= 8:
            continue
        candidates.append({"first": first, "last": last, "text": "".join(word["word"] for word in words[first:last]),
                           "crop_start": start, "crop_end": end, "speaker_id": next(iter(speakers))})
        consumed = last
    return candidates


def realign_displaced_phrases(words, candidates, clip, language, recognize, align):
    """Move timed words only after an independent crop confirms the complete text."""
    repaired, diagnostics, previous, recognized = [], [], 0, {}
    for candidate in candidates:
        first, last = candidate["first"], candidate["last"]
        start, end, text = candidate["crop_start"], candidate["crop_end"], candidate["text"]
        key = (round(start * SAMPLE_RATE), round(end * SAMPLE_RATE))
        if key not in recognized:
            recognized[key] = recognize(clip[key[0]:key[1]], language)["transcription"]
        transcript = recognized[key]
        diagnostic = {**candidate, "recognized_text": transcript, "words_before": words[first:last]}
        diagnostics.append(diagnostic)
        if not equivalent_transcript(text, transcript, language):
            diagnostic["status"] = "transcript_mismatch"
            continue
        local = read_local_alignment(align, clip, language, text, start, end)
        if (not local or internal_alignment_gap(local) or
                missing_units(local) > missing_units(words[first:last]) or
                not any(word["end"] > word["start"] for word in local)):
            diagnostic["status"] = "unreliable_local_alignment"
            continue
        local = [{**word, "alignment_repair": f"verified_displacement_{first}",
                  "alignment_speaker_hint": candidate["speaker_id"]} for word in local]
        repaired.extend(words[previous:first])
        repaired.extend(local)
        previous = last
        diagnostic.update(status="applied", words_after=local)
    return repaired + words[previous:], diagnostics


def normalized_speech(text):
    return "".join(character for character in unicodedata.normalize("NFKC", text).casefold()
                   if character.isalnum())


@lru_cache(maxsize=1)
def japanese_reading_converter():
    from pykakasi import kakasi

    return kakasi()


def equivalent_transcript(reference, candidate, language):
    expected, actual = normalized_speech(reference), normalized_speech(candidate)
    if not expected or not actual:
        return False
    if expected == actual:
        return True
    if language != "ja":
        return False
    converter = japanese_reading_converter()
    expected_reading = "".join(part["hira"] for part in converter.convert(expected))
    actual_reading = "".join(part["hira"] for part in converter.convert(actual))
    return expected_reading == actual_reading


def probe_phrase(clip, language, text, start, end, recognize):
    """Bracket a phrase by removing audio until its full transcript disappears."""
    expected = normalized_speech(text)

    def matches(left, right):
        region = clip[round(left * SAMPLE_RATE):round(right * SAMPLE_RATE)]
        return normalized_speech(recognize(region, language)["transcription"]) == expected

    if not matches(start, end):
        return None
    left, right = start, end
    while right - left > 2 * TIMESTAMP_STEP:
        middle = (left + right) / 2
        if matches(start, middle):
            if right == end and matches(middle, end):
                # Two disjoint crops recognize the complete phrase; this occurrence is ambiguous.
                return None
            right = middle
        else:
            left = middle
    # Leave two aligner ticks for a word that ASR recognizes from a partial syllable.
    finish = min(end, right + 2 * TIMESTAMP_STEP)
    left, right = start, finish
    while right - left > 2 * TIMESTAMP_STEP:
        middle = (left + right) / 2
        if matches(middle, finish):
            left = middle
        else:
            right = middle
    begin = max(start, left - 2 * TIMESTAMP_STEP)
    if finish - begin >= 2 * TIMESTAMP_STEP and matches(begin, finish):
        return begin, finish
    return None


def verify_phrase_times(words, phrases, clip, language, turns, recognize):
    """Use an independently transcribed interval when individual words cannot be timed."""
    repaired, diagnostics, previous = [], [], 0
    for first, last, text in phrases:
        # The original point estimates of untimed words can be very far off.
        # Adjacent words bound the search; never borrow another phrase's speech.
        left = max(words[first - 1]["end"] if first else 0., words[first]["start"] - .4)
        right = min(words[last]["start"] if last < len(words) else len(clip) / SAMPLE_RATE,
                    words[last - 1]["end"] + .4)
        speakers = {turn["speaker_id"] for turn in turns
                    if min(right, turn["end"]) - max(left, turn["start"]) > TIMESTAMP_STEP}
        if len(speakers) > 1 or not WORD_GAP_SECONDS <= right - left <= 8:
            continue
        interval = probe_phrase(clip, language, text, left, right, recognize)
        if interval is None:
            continue
        start, end = interval
        repaired.extend(words[previous:first])
        repaired.append({"word": text, "start": start, "end": end, "alignment_method": "verified_phrase_asr"})
        diagnostics.append({"text": text.strip(), "crop_start": left, "crop_end": right,
                            "start": start, "end": end, "method": "verified_phrase_asr"})
        previous = last
    return repaired + words[previous:], diagnostics
