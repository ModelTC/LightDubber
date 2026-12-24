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
