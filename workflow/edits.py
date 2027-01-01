"""Apply explicit human corrections to immutable analysis artifacts."""

from bisect import bisect_left
from copy import deepcopy
import math

from workflow.engine import IDENTIFIER


def finite_number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return value


def visible_tracks(tracks, row, fps):
    """Track timestamps use the prepared video's half-open frame intervals."""
    first, last = (math.ceil(row[edge] * fps - 1e-7) for edge in ("start", "end"))
    selected = []
    for track in tracks:
        index = bisect_left(track["frames"], first)
        if index < len(track["frames"]) and track["frames"][index] < last:
            selected.append(track["id"])
    return selected


def set_voice(row, speaker, candidates, source):
    row.update(speaker_id=speaker, speaker_ids=list(candidates), source_speaker_id=speaker,
               source_speaker_ids=list(candidates), speaker_identity_source=source)


def bind_dialogue(row, person, mode, track_ids):
    row.update(person_id=person, track_ids=track_ids, binding_mode=mode,
               status="bound" if person else mode, assignment_source="human_edit")


def correct_identity(row, edit, old_person, tracks, fps):
    person = row["person_id"]
    mode = edit.get("binding_mode", "visible" if person else "unresolved")
    if mode not in ("visible", "offscreen", "unresolved") or (mode == "visible") != (person is not None):
        raise ValueError("画面人物与绑定方式不一致")
    person_tracks = [track for track in tracks if person and track["person_id"] == person]
    active = visible_tracks(person_tracks, row, fps)
    if person and not active:
        raise ValueError("所选人物在此句时间范围内没有人脸轨迹")
    bind_dialogue(row, person, mode, active)
    if "speaker_id" in edit:
        chosen = edit["speaker_id"]
        set_voice(row, chosen, [chosen] if chosen else [], "manual_voice")
    elif old_person and row.get("speaker_id") == f"visual__{old_person}" and row.get("speaker_identity_source") != "manual_voice":
        candidates = [f"visual__{person}"] if person else list(row.get("acoustic_speaker_ids", ()))
        set_voice(row, candidates[0] if len(candidates) == 1 else None, candidates,
                  "bound_visual_person" if person else "acoustic_diarization")
    elif person and not row.get("speaker_id") and row.get("speaker_identity_source") != "manual_voice":
        # A human identified the speaker in this turn. Keep the raw diarization
        # alternatives as evidence, and use this person's identity for cloning.
        set_voice(row, f"visual__{person}", [f"visual__{person}"], "bound_visual_person")
    for part in row.get("source_parts", []):
        part_tracks = visible_tracks(person_tracks, part, fps)
        part_person = person if part_tracks else None
        bind_dialogue(part, part_person, mode if part_person or not person else "unresolved", part_tracks)
        set_voice(part, row.get("speaker_id"), row.get("speaker_ids", []), row.get("speaker_identity_source", "human_edit"))


def edit_dialogue(plan, edits):
    result = deepcopy(plan)
    rows = {row["id"]: row for row in result["utterances"]}
    allowed = {"id", "start", "end", "text", "speaker_id", "person_id", "human_speech", "requires_translation", "binding_mode", "delete"}
    people = {track["person_id"] for track in result["tracks"]}
    duration = result["frames"] / result["fps"]
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) - allowed or not isinstance(edit.get("id"), str) or not IDENTIFIER.fullmatch(edit["id"]):
            raise ValueError("Dialogue edits need an ID and supported editable fields")
        key = edit["id"]
        if edit.get("delete"):
            if key not in rows:
                raise ValueError(f"Unknown dialogue {key}")
            del rows[key]
            continue
        fresh = key not in rows
        if fresh and not {"start", "end", "text", "person_id"} <= set(edit):
            raise ValueError("New dialogue needs start, end, text and person_id")
        row = rows.get(key, {"id": key, "human_speech": True, "requires_translation": True,
                             "speaker_id": None, "speaker_ids": [], "words": [], "asr_confidence": {"backend": "human"}})
        changed = {name for name in edit if name != "id" and edit[name] != row.get(name)}
        old_person = row.get("person_id")
        if not changed:
            continue
        row.update({name: value for name, value in edit.items() if name != "delete"})
        start, end = finite_number(row["start"], "start"), finite_number(row["end"], "end")
        if not 0 <= start < end <= duration:
            raise ValueError(f"Dialogue {key} lies outside the video")
        if not isinstance(row["text"], str) or not row["text"].strip():
            raise ValueError("Dialogue text must not be empty")
        if row["person_id"] is not None and row["person_id"] not in people:
            raise ValueError(f"Unknown face person {row['person_id']}")
        if row["speaker_id"] is not None and (not isinstance(row["speaker_id"], str) or not IDENTIFIER.fullmatch(row["speaker_id"])):
            raise ValueError("speaker_id must be an alphanumeric identifier or null")
        for name in ("human_speech", "requires_translation"):
            if type(row[name]) is not bool:
                raise ValueError(f"{name} must be boolean")
        if changed & {"start", "end", "text"}:
            row["source_parts"] = []
            row["words"] = []
            row.pop("clause_anchors", None)
        if "text" in changed:
            row["source_asr_text"] = row["text"]
        if fresh or changed & {"start", "end"}:
            for field in ("raw_source_interval", "source_timing_adjustment"):
                row.pop(field, None)
            row.update(manual_timing=True, voice_reference_interval={"start": start, "end": end})
        if fresh or changed & {"binding_mode", "person_id"}:
            correct_identity(row, edit, old_person, result["tracks"], result["fps"])
        elif "speaker_id" in changed:
            chosen = row["speaker_id"]
            for item in [row, *row.get("source_parts", [])]:
                set_voice(item, chosen, [chosen] if chosen else [], "manual_voice")
        if changed & {"start", "end"} and not (fresh or changed & {"binding_mode", "person_id"}):
            person = row["person_id"]
            relevant = [track for track in result["tracks"] if track["person_id"] == person] if person else [
                track for track in result["tracks"] if track["id"] in row.get("track_ids", [])]
            row["track_ids"] = visible_tracks(relevant, row, result["fps"])
            if person and not row["track_ids"]:
                row["person_id"] = None
                correct_identity(row, {"binding_mode": "unresolved"}, person, result["tracks"], result["fps"])
        rows[key] = row
    result["utterances"] = sorted(rows.values(), key=lambda row: (row["start"], row["end"], row["id"]))
    result["human_edits"] = [*result.get("human_edits", []), *deepcopy(edits)]
    return result


def edit_faces(plan, edits):
    result = deepcopy(plan)
    tracks = {track["id"]: track for track in result["tracks"]}
    allowed = {"id", "person_id", "frame", "bbox", "delete", "start_frame", "end_frame", "shot_id"}
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) - allowed or not isinstance(edit.get("id"), str) or not IDENTIFIER.fullmatch(edit["id"]):
            raise ValueError("Face edits need a track ID and supported editable fields")
    # Whole-track changes form the baseline; frame corrections always override it.
    # Deletion is last, so earlier per-frame patches cannot resurrect a track.
    ordered = sorted(edits, key=lambda edit: 2 if edit.get("delete") else 1 if "frame" in edit else 0)
    for edit in ordered:
        key = edit["id"]
        if edit.get("delete"):
            if key not in tracks:
                raise ValueError(f"Unknown face track {key}")
            del tracks[key]
            continue
        if "bbox" in edit:
            box = edit["bbox"]
            if not isinstance(box, list) or len(box) != 4:
                raise ValueError("bbox must contain x1, y1, x2, y2")
            x1, y1, x2, y2 = [finite_number(value, "bbox") for value in box]
            if not 0 <= x1 < x2 <= result["width"] or not 0 <= y1 < y2 <= result["height"]:
                raise ValueError("Face box lies outside the frame")
        if key not in tracks:
            if not {"start_frame", "end_frame", "bbox", "person_id", "shot_id"} <= set(edit):
                raise ValueError("New tracks need start_frame, end_frame, bbox, person_id and shot_id")
            start, end = edit["start_frame"], edit["end_frame"]
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= result["frames"]:
                raise ValueError("Invalid new face track range")
            shot = next((shot for shot in result["shots"] if shot["id"] == edit["shot_id"]), None)
            if shot is None or not shot["start_frame"] <= start < end <= shot["end_frame"]:
                raise ValueError("A new face track must remain within its shot")
            length = end - start
            tracks[key] = {"id": key, "shot_id": edit["shot_id"], "frames": list(range(start, end)),
                           "start_frame": start, "end_frame": end, "bboxes": [edit["bbox"][:] for _ in range(length)],
                           "confidence": [1.] * length, "detected": [True] * length, "asd_scores": [0.] * length,
                           "gaps": [], "person_id": edit["person_id"], "manual": True}
        track = tracks[key]
        if "start_frame" in edit or "end_frame" in edit:
            start = edit.get("start_frame", track["frames"][0])
            end = edit.get("end_frame", track["frames"][-1] + 1)
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= result["frames"]:
                raise ValueError("Invalid face track range")
            if any(frame not in track["frames"] for frame in range(start, end)):
                raise ValueError("Extending a track requires a new track with an explicit box")
            indices = [index for index, frame in enumerate(track["frames"]) if start <= frame < end]
            length = len(track["frames"])
            for field in ("frames", "bboxes", "confidence", "detected", "asd_scores", "asd_probability"):
                if field in track and len(track[field]) == length:
                    track[field] = [track[field][index] for index in indices]
            track.update(start_frame=start, end_frame=end)
        if "person_id" in edit:
            if not isinstance(edit["person_id"], str) or not IDENTIFIER.fullmatch(edit["person_id"]):
                raise ValueError("Face person_id must be an alphanumeric identifier")
            track["person_id"] = edit["person_id"]
        if "bbox" in edit:
            if "frame" in edit:
                frame = edit["frame"]
                if type(frame) is not int or frame not in track["frames"]:
                    raise ValueError("Edited frame is outside the selected track")
                track["bboxes"][track["frames"].index(frame)] = edit["bbox"][:]
            else:
                track["bboxes"] = [edit["bbox"][:] for _ in track["frames"]]
        track["manual"] = True
    result["tracks"] = list(tracks.values())
    trimmed = {edit["id"] for edit in edits if "start_frame" in edit or "end_frame" in edit}
    for row in result["utterances"]:
        update_face_assignment(row, tracks, trimmed, result["fps"])
    result["face_edits"] = [*result.get("face_edits", []), *deepcopy(edits)]
    return result


def update_face_assignment(row, tracks, trimmed, fps):
    """Keep a visual voice identity in sync with explicitly reassigned face tracks."""
    for part in row.get("source_parts", []):
        if "person_id" in part and "track_ids" in part:
            update_face_assignment(part, tracks, trimmed, fps)
    previous = [key for key in row.get("track_ids", []) if key in tracks]
    active = visible_tracks([tracks[key] for key in previous if key in trimmed], row, fps) if trimmed else ()
    row["track_ids"] = [key for key in previous if key not in trimmed or key in active]
    people = {tracks[key]["person_id"] for key in row["track_ids"]}
    old_person = row["person_id"]
    if old_person is None or people == {old_person}:
        return
    person = next(iter(people)) if len(people) == 1 else None
    row.update(person_id=person, status="bound" if person else "unresolved", assignment_source="human_face_edit")
    old_speaker = row.get("speaker_id")
    if "binding_mode" in row:
        row["binding_mode"] = "visible" if person else "unresolved"
    if old_speaker != f"visual__{old_person}" or row.get("speaker_identity_source") == "manual_voice":
        return
    speakers = [f"visual__{person}"] if person else list(row.get("acoustic_speaker_ids", []))
    speaker = speakers[0] if len(speakers) == 1 else None
    row.update(speaker_id=speaker, speaker_ids=speakers,
               speaker_identity_source="bound_visual_person" if person else "acoustic_diarization")
    if row.get("source_speaker_id") == old_speaker:
        row["source_speaker_id"] = speaker
    if old_speaker in row.get("source_speaker_ids", []):
        row["source_speaker_ids"] = speakers[:]


def edit_translations(document, edits):
    result = deepcopy(document)
    rows = {row["id"]: row for row in result["utterances"]}
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) - {"take"} != {"id", "target_text"}:
            raise ValueError("Translation edits require id and target_text, with an optional take")
        if edit["id"] not in rows or not isinstance(edit["target_text"], str) or not edit["target_text"].strip():
            raise ValueError("Provide an existing dialogue ID and non-empty translated text")
        row = rows[edit["id"]]
        take = edit.get("take", 0)
        if type(take) is not int or not 0 <= take <= 2**31 - 1:
            raise ValueError("Invalid voice take")
        if take:
            row["tts_seed_index"] = row.get("tts_seed_index", 0) + take
        row.update(target_text=edit["target_text"], translation_ready=True, translation_source="human",
                   translation_review="human_edit", manual_translation=True,
                   status="pending", requires_translation=True)
        row.pop("target_clauses", None)
    result["human_edits"] = [*result.get("human_edits", []), *deepcopy(edits)]
    return result
