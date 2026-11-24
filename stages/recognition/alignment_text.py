"""Keep written transcripts while aligning spoken English percentages."""

import re
import unicodedata

# Consume a leading sign even when a space separates it from the number. Only
# unsigned percentages have an unambiguous spoken form for this aligner.
PERCENTAGE = re.compile(r"""
    (?:(?P<sign>[+\-−＋－±]\s*) | (?<![\w.,/]))
    (?P<number>(?:[0-9]{1,3}(?:,[0-9]{3})+ | [0-9]+)(?:\.[0-9]+)?)
    [ \t]* % (?!\w)
""", re.VERBOSE)


def prepare_alignment_text(text, language, split_words):
    if language != "en" or any(char.isalpha() and "LATIN" not in unicodedata.name(char, "") for char in text):
        return text, []

    matches = [match for match in PERCENTAGE.finditer(text) if match["sign"] is None]
    if not matches:
        return text, []

    from num2words import num2words

    parts, cursor = [], 0
    for match in matches:
        parts.append((text[cursor:match.start()], None))
        number = match["number"].replace(",", "")
        spoken = num2words(number, lang="en").replace("-", " ").replace(",", "") + " percent"
        parts.append((match.group(), spoken))
        cursor = match.end()
    parts.append((text[cursor:], None))

    words, groups = [], []
    for source, spoken in parts:
        if spoken is None:
            for word in split_words(source):
                groups.append({"word": word, "count": 1})
                words.append(word)
        else:
            expanded = split_words(spoken)
            groups.append({"word": "".join(split_words(source)), "count": len(expanded),
                           "expansion": {"source_text": source, "spoken_text": spoken}})
            words.extend(expanded)
    return " ".join(words), groups


def restore_word_times(words, groups):
    if not groups:
        return words
    if sum(group["count"] for group in groups) != len(words):
        raise ValueError("Spoken alignment does not cover the original word mapping")
    result, cursor = [], 0
    for group in groups:
        aligned = words[cursor:cursor + group["count"]]
        row = {"word": group["word"], "start": aligned[0]["start"], "end": aligned[-1]["end"]}
        if "expansion" in group:
            row["alignment_expansion"] = {**group["expansion"], "aligned_words": aligned}
        result.append(row)
        cursor += group["count"]
    return result
