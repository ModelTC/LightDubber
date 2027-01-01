"""Write a translated subtitle track on the delivered video timeline."""


def timestamp(seconds):
    hours, remainder = divmod(round(seconds * 1000), 3600000)
    minutes, remainder = divmod(remainder, 60000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def write_subtitles(path, cues):
    blocks = []
    segments = []
    for cue in cues:
        start, end, text, *extra = cue
        if start is None or end is None or end <= start or not text.strip():
            continue
        segment = {"start": start, "end": end, "text": text.strip()}
        if extra and extra[0]:
            segment["words"] = extra[0]
        segments.append(segment)
        blocks.append(f"{len(blocks) + 1}\n{timestamp(start)} --> {timestamp(end)}\n{text.strip()}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")
    return {"segments": segments}


def read_subtitles(path):
    """Read non-overlapping, sentence-level cues, in seconds."""
    import json
    import math
    import re

    def seconds(stamp):
        h, m, s, ms = map(int, re.split("[:,]", stamp))
        return h * 3600 + m * 60 + s + ms / 1000

    def srt(text):
        clock = r"(\d{2}:[0-5]\d:[0-5]\d,\d{3})"
        for i, block in enumerate(re.split(r"\n[ \t]*\n+", text.strip()), 1):
            index, timing, content = block.split("\n", 2)
            window = re.fullmatch(rf"{clock} --> {clock}", timing.strip())
            if index.strip() != str(i) or not window:
                raise ValueError
            yield {"start": seconds(window[1]), "end": seconds(window[2]), "text": content}

    if path.suffix.lower() not in {".srt", ".jsonl"}:
        raise ValueError("Expected an SRT or JSONL file")
    text = path.read_text(encoding="utf-8-sig")
    raw = srt(text) if path.suffix.lower() == ".srt" else (json.loads(x) for x in text.splitlines() if x.strip())
    rows = []
    try:
        for cue in raw:
            start, end, line = cue["start"], cue["end"], cue["text"]
            if (not all(type(t) in (int, float) and math.isfinite(t) for t in (start, end))
                    or not (rows[-1]["end"] if rows else 0) <= start < end
                    or not isinstance(line, str) or not line.strip()):
                raise ValueError
            rows.append(dict(start=start, end=end, text=line.strip()))
        if not rows:
            raise ValueError
    except (ValueError, TypeError, KeyError, OverflowError):
        raise ValueError(f"Invalid subtitle at cue {len(rows) + 1}: {path}") from None
    return rows


def write_jsonl(path, rows):
    import json

    with path.open("w", encoding="utf-8") as out:
        for cue in rows:
            out.write(json.dumps({key: cue[key] for key in ("start", "end", "text")}, ensure_ascii=False) + "\n")
