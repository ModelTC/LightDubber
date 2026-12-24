"""Identify supported language switches at existing word boundaries."""

import math
import re
import unicodedata
from itertools import accumulate, groupby

from runtime.languages import SOURCE_LANGUAGES


LATIN_LANGUAGES = frozenset({"en", "de", "fr", "pt", "es", "it"})
LANGUAGE_NAMES = {name.casefold(): code for code, name in SOURCE_LANGUAGES.items()}
SENTENCE_ENDS = tuple(".!?。！？…")
CLAUSE_ENDS = tuple(",，;；:：")
LATIN_WORD = re.compile(r"\w+(?:[.\-'’]\w+)*")


def _language_tag(tag):
    if isinstance(tag, str):
        name = tag.strip().casefold()
        code = LANGUAGE_NAMES.get(name, name.replace("_", "-").split("-", 1)[0])
        if code in SOURCE_LANGUAGES:
            return code
    return None


def _language(row):
    return _language_tag(row.get("source_language")) or _language_tag(row.get("language"))


def _script(text):
    scripts = set()
    for char in text:
        if not char.isalpha():
            continue
        name = unicodedata.name(char, "")
        if name.startswith(("CJK UNIFIED", "CJK COMPATIBILITY")):
            scripts.add("han")
        elif name.startswith(("HIRAGANA", "KATAKANA")):
            scripts.add("kana")
        elif name.startswith("HANGUL"):
            scripts.add("hangul")
        elif name.startswith("CYRILLIC"):
            scripts.add("cyrillic")
        elif name.startswith("LATIN"):
            scripts.add("latin")
        else:
            scripts.add("unknown")
    if scripts == {"han", "kana"}:
        return "kana"
    return next(iter(scripts)) if len(scripts) == 1 else "mixed" if scripts else None


def _script_language(script, inherited):
    if script == "latin":
        return inherited if inherited in LATIN_LANGUAGES else "en"
    if script == "han":
        return inherited if inherited in {"ja", "yue"} else "zh"
    return {"kana": "ja", "hangul": "ko", "cyrillic": "ru"}.get(script, inherited)


def _voice(word):
    return word.get("speaker_id"), set(word.get("speaker_ids", ()))


def _keep_latin_loanwords(words, scripts, explicit, hints, labels, contiguous):
    """Keep short embedded Latin terms with a supported host-language clause."""
    for latin, group in groupby(range(len(words)), key=lambda index: scripts[index] == "latin"):
        if not latin:
            continue
        indices = list(group)
        if any(explicit[index] for index in indices):
            continue
        text = " ".join(words[index]["text"] for index in indices)
        terms = LATIN_WORD.findall(text)
        if not 1 <= len(terms) <= 3:
            continue
        first, last = indices[0], indices[-1]
        voice = _voice(words[first])
        if any(_voice(words[index]) != voice for index in indices[1:]):
            continue
        surrounding = set()
        for neighbor, boundary in ((first - 1, first - 1), (last + 1, last)):
            if not 0 <= neighbor < len(words) or scripts[neighbor] not in {"han", "kana", "hangul", "cyrillic"}:
                continue
            boundary_text = words[boundary]["text"].rstrip()
            if _voice(words[neighbor]) != voice or boundary_text.endswith(SENTENCE_ENDS):
                continue
            host = labels[neighbor]
            inline = len(terms) == 1 and boundary in contiguous
            host_context = (not boundary_text.endswith(CLAUSE_ENDS)
                            and all(hints[index] == host for index in indices))
            if inline or host_context:
                surrounding.add(host)
        if len(surrounding) == 1:
            host = surrounding.pop()
            for index in indices:
                labels[index] = host


def _word_languages(words, inherited, contiguous):
    scripts = [_script(word["text"]) for word in words]
    explicit = [_language(word) for word in words]
    hints = [_language_tag(word.get("window_language")) or inherited for word in words]
    labels = [language or (_script_language(script, hint) if script else None)
              for language, script, hint in zip(explicit, scripts, hints)]
    # Han alone is ambiguous in a Japanese expression. Keep consecutive Han
    # and kana together when kana provides positive evidence in that run.
    east_asian = [not language and script in {"han", "kana"} for language, script in zip(explicit, scripts)]
    for is_east_asian, run in groupby(range(len(words)), key=east_asian.__getitem__):
        if is_east_asian:
            indices = list(run)
            if any(scripts[index] == "kana" for index in indices):
                for index in indices:
                    labels[index] = "ja"
    _keep_latin_loanwords(words, scripts, explicit, hints, labels, contiguous)
    last = next((label for label in labels if label is not None), inherited)
    for index, label in enumerate(labels):
        if label is not None:
            last = label
        labels[index] = last
    return labels


def _split_segment(segment, dominant):
    explicit = _language(segment)
    inherited = explicit or dominant
    text = segment["text"]
    whole = {**segment, "source_language": explicit or _script_language(_script(text), inherited)}
    words = segment.get("words") or []
    if not words:
        return [whole]

    # Script changes must map to exact text boundaries in the aligned tokens.
    positions = [index for index, char in enumerate(text) if not char.isspace()]
    compact_words = ["".join(word["text"].split()) for word in words]
    if "".join(compact_words) != "".join(text[index] for index in positions):
        return [whole]
    offsets = list(accumulate(map(len, compact_words)))
    contiguous = {index for index, end in enumerate(offsets[:-1])
                  if 0 < end < len(positions) and positions[end] == positions[end - 1] + 1}
    labels = _word_languages(words, inherited, contiguous)
    if len(set(labels)) == 1:
        return [{**whole, "source_language": labels[0]}]

    result, first, cursor = [], 0, 0
    for label, group in groupby(labels):
        last = first + sum(1 for _ in group)
        items = words[first:last]
        bounds = []
        for word in items:
            start, end = word.get("start"), word.get("end")
            if (isinstance(start, (float, int)) and isinstance(end, (float, int))
                    and math.isfinite(start) and math.isfinite(end) and start < end):
                bounds.append((start, end))
            elif any(char.isalnum() for char in word["text"]):
                return [whole]
        if not bounds:
            return [whole]
        start = min(bound[0] for bound in bounds)
        end = max(bound[1] for bound in bounds)
        if result and start < result[-1]["end"]:
            return [whole]

        boundary = offsets[last - 1]
        limit = positions[boundary] if boundary < len(positions) else len(text)
        row = {**segment, "start": start, "end": end, "text": text[cursor:limit].strip(),
               "words": items, "source_language": label}
        if any("speaker_ids" in word for word in items):
            speakers = list(dict.fromkeys(speaker for word in items for speaker in word.get("speaker_ids", ())))
            primary = segment.get("speaker_id")
            row.update(speaker_ids=speakers, speaker_id=primary if primary in speakers else next(iter(speakers), None))
        result.append(row)
        first, cursor = last, limit
    return result


def split_dialogue_languages(audio):
    """Tag complete recognized spans, splitting only at timed word boundaries."""
    dominant = _language(audio)
    return {**audio, "segments": [row for segment in audio.get("segments", ()) for row in _split_segment(segment, dominant)]}


def foreign_dialogue_languages(audio):
    """Return supported foreign languages that can be isolated in this audio."""
    dominant = _language(audio)
    return {row["source_language"] for row in split_dialogue_languages(audio)["segments"]
            if row["source_language"] in SOURCE_LANGUAGES and row["source_language"] != dominant}
