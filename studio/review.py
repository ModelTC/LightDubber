"""Small, immutable canvas summaries derived from the node's actual result."""
from bisect import bisect_left
from math import ceil
from collections import defaultdict


def binding_mode(row):
    return row.get("binding_mode") or ("visible" if row.get("person_id") else "unresolved")


def acoustic_labels(row):
    labels = row.get("acoustic_speaker_ids")
    if labels is not None:
        return labels
    speaker = row.get("acoustic_speaker_id", row.get("speaker_id"))
    return [speaker] if speaker and not speaker.startswith(("visual__", "audio_only_")) else []


def binding_warnings(plan):
    rows = plan.get("utterances", [])
    people = defaultdict(set)
    for row in rows:
        if row.get("person_id"):
            for voice in acoustic_labels(row):
                people[voice].add(row["person_id"])
    warnings = {}
    sources = plan.get("speakers", {})
    for row in rows:
        mode = binding_mode(row)
        if mode == "unresolved":
            warnings[row["id"]] = "还未确定画面中的说话人"
        elif mode == "visible" and row.get("assignment_source") not in ("human_edit", "human_face_edit"):
            voices = acoustic_labels(row)
            if len(voices) > 1:
                warnings[row["id"]] = "原声同时有多个声音候选"
            elif any(len(people[voice]) > 1 for voice in voices):
                warnings[row["id"]] = "同一原声编号关联了多位画面人物"
            elif any(sources.get(voice, {}).get("status") == "ambiguous_visual_identity" for voice in voices):
                warnings[row["id"]] = "原声编号与画面人物的对应尚未确定"
    return warnings


def binding_frame(plan, row):
    """Use the exact frame and face geometry of the selected dialogue."""
    fps = plan["fps"]
    first, end = (ceil(row[edge] * fps - 1e-7) for edge in ("start", "end"))
    person = row.get("person_id") if binding_mode(row) == "visible" else None
    candidates = []
    for track in plan.get("tracks", []):
        if person and track.get("person_id") != person:
            continue
        index = bisect_left(track["frames"], first)
        if index < len(track["frames"]) and track["frames"][index] < end:
            candidates.append((track["frames"][index], track, index))
    if not candidates:
        return {"frame_time": row["start"]}
    frame = min(number for number, _, _ in candidates)
    sample = {"frame_time": frame / fps}
    if not person:
        return sample
    width, height = plan["width"], plan["height"]
    boxes = []
    for number, track, index in candidates:
        if number != frame or index >= len(track.get("bboxes", [])):
            continue
        x1, y1, x2, y2 = track["bboxes"][index]
        box = [max(0, x1), max(0, y1), min(width, x2), min(height, y2)]
        if box[2] > box[0] and box[3] > box[1]:
            observed = track["detected"][index] if track.get("detected") else False
            confidence = track["confidence"][index] if track.get("confidence") else 0
            area = (box[2] - box[0]) * (box[3] - box[1])
            boxes.append(((observed, confidence, area), box))
    if boxes:
        _, bbox = max(boxes, key=lambda candidate: candidate[0])
        sample.update(bbox=bbox, width=width, height=height)
    return sample


def binding_summary(plan):
    rows = plan.get("utterances", [])
    warnings = binding_warnings(plan)
    if not rows:
        return "没有识别到对白", None
    row = next((r for r in rows if binding_mode(r) == "unresolved"),
               next((r for r in rows if r["id"] in warnings), rows[0]))
    labels = acoustic_labels(row)
    sample = {"id": row["id"], "text": row.get("text", "")[:160], "start": row["start"], "speaker": " / ".join(labels) or None,
              "person": row.get("person_id"), "binding_mode": binding_mode(row),
              "warning": warnings.get(row["id"]), "needs_review": row["id"] in warnings,
              "video": plan.get("source_video"), **binding_frame(plan, row)}
    return f"{len(rows)} 句对白 · {len(warnings)} 句待核对", sample


def node_summary(kind, doc, manifest, path):
    if not isinstance(doc, dict):
        return None, None
    rows = doc.get("utterances", [])
    jobs = doc.get("jobs", [])
    if kind in {"SpeakerBinding", "FaceEdit", "DialogueEdit"}:
        return binding_summary(doc)
    if kind == "Prepare":
        stream = next((s for s in doc.get("working", {}).get("streams", []) if s.get("codec_type") == "video"), {})
        label = f"{stream['width']} × {stream['height']} · 25 帧/秒" if "width" in stream else "音视频已准备"
    elif kind == "Recognition":
        voices = {turn["speaker_id"] for turn in doc.get("diarization", []) if turn.get("speaker_id")}
        label = f"{len(doc.get('segments', []))} 段原文 · {len(voices)} 个原声编号"
    elif kind == "Faces":
        identities = manifest(doc["identity"]).get("track_to_person", {})
        label = f"{len(set(filter(None, identities.values())))} 个画面人物编号 · {len(identities)} 条轨迹"
    elif kind in {"Separation", "RefineSeparation"}:
        info = doc.get("metadata", {})
        rounds = info.get("total_passes")
        if rounds is None:
            from stages.separation.history import separation_history
            rounds = separation_history(path, load_manifest=manifest)["total_passes"]
        label = f"累计 {rounds} 轮 · {doc['duration']:.1f} 秒"
    elif kind in {"Translation", "TranslationEdit"}:
        label = f"{sum(bool(row.get('target_text')) for row in rows)} 句译文 · {doc.get('target_language', '')}"
    elif kind == "TTS":
        label = f"{sum(row.get('status') == 'translated' for row in rows)} 句配音 · {sum(row.get('status') == 'preserve_original' for row in rows)} 句保留原声"
    elif kind == "AudioMix":
        label = f"{doc.get('duration', 0):.1f} 秒 · 对白与背景已混合"
    elif kind == "LipSyncPlan":
        label = f"{sum(job.get('action') == 'tbdub' for job in jobs)} 段对口型 · {sum(job.get('action') == 'audio_only' for job in jobs)} 段仅配音"
    elif kind == "TBDub":
        label = f"{sum(job.get('status') == 'complete' and job.get('action') == 'tbdub' for job in jobs)} 段口型已生成"
    elif kind == "Compose":
        label = f"成片 {doc.get('duration', 0):.1f} 秒 · {doc.get('frames', 0)} 帧"
    else:
        return None, None
    return label, None
