"""Map replacement voices to faces using evidence on the original timeline."""

from collections import Counter, defaultdict
from itertools import groupby

from stages.speakers.bind import evidence_for_turn, frame_evidence

# Require agreement over multiple frames and reject close competing matches.
MIN_EVIDENCE_SECONDS = 0.4
MIN_VOTE_SHARE = 0.75


def turn_frames(turn, frame_count, fps):
    return range(max(0, round(turn["start"] * fps)), min(frame_count, round(turn["end"] * fps)))


def exclusive_speakers(turns, frame_count, fps):
    """Return only unambiguous speaker frames; mixed overlap cannot drive either face."""
    labels = [set() for _ in range(frame_count)]
    for turn in turns:
        for index in turn_frames(turn, frame_count, fps):
            labels[index].add(turn["speaker_id"])
    return [next(iter(speakers)) if len(speakers) == 1 else None for speakers in labels]


def dominant(votes, minimum):
    if not votes:
        return None
    winner, count = votes.most_common(1)[0]
    return winner if count >= minimum and count >= MIN_VOTE_SHARE * sum(votes.values()) else None


def source_people(vision, identity, speakers):
    """Vote for the active face within each exclusive source turn and shot."""
    fps = vision["fps"]
    minimum = round(MIN_EVIDENCE_SECONDS * fps)
    face_scores = frame_evidence(vision, identity)
    votes = defaultdict(Counter)
    for shot in vision["shots"]:
        start, end = shot["start_frame"], shot["end_frame"]
        for speaker, run in groupby(range(start, end), key=speakers.__getitem__):
            if speaker is None:
                continue
            frames = list(run)
            # Local windows keep cutaways and partial occlusions from erasing a whole turn.
            for offset in range(0, len(frames), fps):
                window = frames[offset:offset + fps]
                if len(window) < minimum:
                    continue
                interval = {"start": (window[0] + .01) / fps, "end": (window[-1] + .99) / fps}
                evidence = evidence_for_turn(interval, face_scores, fps)
                if not evidence:
                    continue
                top = evidence[0]
                runner_up = evidence[1]["support"] if len(evidence) > 1 else 0
                if (top["support"] >= .25 and top["positive_fraction"] >= .6
                        and top["support"] - runner_up >= .25):
                    votes[speaker][top["person_id"]] += len(window)
    return {speaker: person for speaker, scores in votes.items()
            if (person := dominant(scores, minimum)) is not None}


def replacement_people(source_labels, target_labels, source_binding, fps):
    """Compare timelines rather than the unrelated speaker IDs returned by two runs."""
    votes = defaultdict(Counter)
    for source, target in zip(source_labels, target_labels):
        if source is not None and target is not None:
            votes[target][source] += 1
    durations = Counter(target_labels)
    return {target: source_binding[source] for target, scores in votes.items()
            if (source := dominant(scores, max(round(MIN_EVIDENCE_SECONDS * fps), durations[target] / 2)))
            in source_binding}


def match_voices(vision, identity, source, target, *, per_turn):
    if per_turn:
        # Diarization can merge adjacent lines spoken by different people.
        source = [
            f"{voice}/{cue}" if voice is not None and cue is not None else None
            for voice, cue in zip(source, target)
        ]
    people = source_people(vision, identity, source)
    return people, replacement_people(source, target, people, vision["fps"])


def extended_cues(vision, identity, turns, missing, source_binding, labels, *, confirmed=None):
    """A longer dub can cover the whole source line yet overlap it for less than half its duration."""
    count, fps = vision["frames"], vision["fps"]
    margin = round(MIN_EVIDENCE_SECONDS * fps)
    if confirmed is not None:
        margin += 1  # Speech boundaries estimated from audio can round to adjacent frames.
    faces = frame_evidence(vision, identity)
    cuts = {shot["start_frame"] for shot in vision["shots"]}
    sources = [(turn_frames(t, count, fps), t["speaker_id"]) for t in turns["source"]]
    for cue in turns["target"]:
        window = turn_frames(cue, count, fps)
        voice = cue["speaker_id"]
        key = voice if confirmed is None else f"{voice}@{window.start}"
        if not window or key not in missing:
            continue
        if confirmed is not None and window.stop < count and labels[window.stop] == key:
            continue
        if any(labels[f] != key or (f != window.start and f in cuts) for f in window):
            continue
        matches = [(span, speaker) for span, speaker in sources if span.start < window.stop and span.stop > window.start]
        if len(matches) != 1:
            continue
        (span, speaker), = matches
        if not (0 <= span.start - window.start <= margin and 0 <= window.stop - span.stop <= margin):
            continue
        person = source_binding.get(f"{speaker}/{key}")
        if confirmed is not None and (voice, person) not in confirmed:
            continue
        if person is None or any(f not in faces[person] for f in window):
            continue
        if any(scores.get(f, 0) > 0 for other, scores in faces.items() if other != person for f in window):
            continue
        yield key, person


def bind_replacement(vision, identity, diarization, *, timed=False):
    count, fps = vision["frames"], vision["fps"]
    source_labels = exclusive_speakers(diarization["source"], count, fps)
    target_labels = exclusive_speakers(diarization["target"], count, fps)
    source_binding, target_binding = match_voices(vision, identity, source_labels, target_labels, per_turn=timed)
    missing = {turn["speaker_id"] for turn in diarization["target"]} - target_binding.keys()
    if missing and timed:
        target_binding.update(extended_cues(vision, identity, diarization, missing, source_binding, target_labels))
        missing.difference_update(target_binding)
    elif missing:
        # A face can get a different identity after a cut. Retry only unbound voices within each shot.
        local = [None] * count
        for shot in vision["shots"]:
            frames = range(shot["start_frame"], shot["end_frame"])
            for voice, run in groupby(frames, key=target_labels.__getitem__):
                if voice in missing:
                    indices = list(run)
                    local[indices[0]:indices[-1] + 1] = [f"{voice}@{indices[0]}"] * len(indices)
        faces, matches = match_voices(vision, identity, source_labels, local, per_turn=True)
        unbound = set(local) - matches.keys() - {None}
        if unbound and matches:
            confirmed = {(voice, matches[key]) for voice, key in zip(target_labels, local) if key in matches}
            matches.update(extended_cues(vision, identity, diarization, unbound, faces, local, confirmed=confirmed))
        for frame, label in enumerate(local):
            if label in matches:
                missing.discard(target_labels[frame])
                target_labels[frame] = label
        source_binding.update(faces)
        target_binding.update(matches)
    return target_labels, target_binding, {
        "source_to_person": source_binding,
        "target_to_person": target_binding,
        "unmatched_target_speakers": sorted(missing),
    }
