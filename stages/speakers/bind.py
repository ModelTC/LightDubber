"""把声学说话人、跨镜头人脸和原声 ASD 证据关联起来；分数不是准确率。"""

import json
import math
import re
import statistics
import unicodedata
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from stages.recognition.mixed_language import split_dialogue_languages
from stages.speakers.utils import write_json

SPEAKER_TURN_MERGE_POLICY = "continuous_same_speaker_v6"
VISUAL_BINDING_POLICY = "word_anchored_visual_v14_cross_shot_fallback"
NONLINGUISTIC_CALL = re.compile(
    r"(?:汪{2,}|喵{2,}|咩{2,}|呱{2,}|嘎{2,}|嗷{2,}|哈{2,}|呵{2,}|咳{2,}|"
    r"(?:woof){2,}|(?:meow){2,}|(?:ha){2,}|(?:cough){2,})"
)


def pure_vocalization(text):
    # Match the entire turn: a speaking animal may also utter real words.
    compact = "".join(character for character in unicodedata.normalize("NFKC", text).casefold()
                      if character.isalnum())
    return bool(NONLINGUISTIC_CALL.fullmatch(compact))


def identity_map(identity):
    return identity["track_to_person"], {track["id"]: track for track in identity["tracks"]}


def frame_evidence(vision, identity):
    mapping, _ = identity_map(identity)
    result = defaultdict(dict)
    for track in vision["tracks"]:
        person = mapping[track["id"]]
        scores = track["asd_scores"]
        for frame, score in zip(track["frames"], scores):
            if score is not None and math.isfinite(score):
                # Duplicate detections of one identity do not get extra votes.
                result[person][frame] = max(float(score), result[person].get(frame, -math.inf))
    return result


def evidence_for_turn(turn, frames, fps):
    first = math.floor(turn["start"] * fps)
    last = math.ceil(turn["end"] * fps)
    width = max(1, last - first)
    candidates = []
    for person, scores in frames.items():
        samples = [score for frame, score in scores.items() if first <= frame < last]
        if not samples:
            continue
        mean = statistics.fmean(samples)
        positive = sum(score > 0 for score in samples) / len(samples)
        coverage = len(samples) / width
        support = max(0.0, mean) * positive * coverage
        candidates.append({"person_id": person, "mean_asd_logit": mean,
                           "positive_fraction": positive, "frame_coverage": coverage,
                           "support": support, "scored_frames": len(samples)})
    return sorted(candidates, key=lambda item: (-item["support"], item["person_id"]))


def human_speech_evidence(turn, mode="speaker_visual"):
    """Qwen 的语言文本参与翻译；标注和纯叫声留在原音轨。"""
    text = turn["text"].strip()
    labels = {"music", "bgm", "background music", "laughter", "applause", "silence", "noise",
              "barking", "dog barking", "音乐", "背景音乐", "笑声", "掌声", "狗叫", "犬吠", "静音", "音效"}
    marked = re.fullmatch(r"(?:\s*[\[（(【][^\]）)】]+[\]）)】]\s*)+", text)
    annotations = re.findall(r"[\[（(【]([^\]）)】]+)[\]）)】]", text)
    non_linguistic = marked and all(annotation.lower().strip() in labels for annotation in annotations)
    if not any(character.isalnum() for character in text) or non_linguistic or "♪" in text or "♫" in text:
        return False, "non_linguistic_annotation"
    if pure_vocalization(text):
        return False, "nonlinguistic_vocalization"
    return True, "linguistic_qwen_asr_no_logprob"


def speech_turns(audio):
    """Split an ASR segment on acoustic speaker changes, retaining overlaps."""
    result = []
    for segment in audio["segments"]:
        words = segment["words"]
        timed = [word for word in words if word.get("start") is not None and word.get("end") is not None]
        # Secondary overlap labels may flicker inside a word or clause. They
        # still prohibit unsafe lip edits, but are not new translation turns.
        keys = [word.get("speaker_id") or tuple(sorted(word["speaker_ids"])) for word in timed]
        if not timed or len(set(keys)) <= 1:
            result.append(deepcopy(segment))
            continue
        groups = []
        for word, key in zip(timed, keys):
            if not groups or groups[-1][0] != key:
                groups.append((key, []))
            groups[-1][1].append(word)
        for key, group in groups:
            speakers = sorted({speaker for word in group for speaker in word["speaker_ids"]})
            primary = key if isinstance(key, str) else speakers[0] if len(speakers) == 1 else None
            text = words_text(group)
            result.append({"start": group[0]["start"], "end": group[-1]["end"], "text": text,
                           "speaker_id": primary, "speaker_ids": speakers, "words": deepcopy(group),
                           "source_asr_text": segment.get("source_asr_text", segment["text"]),
                           "source_language": segment.get("source_language"),
                           "asr_confidence": segment.get("asr_confidence", {}),
                           "untimed_words": deepcopy([word for word in words if word not in timed])})
    return result


def assess_audio(audio, frames, fps, mode="speaker_visual"):
    votes = defaultdict(lambda: defaultdict(float))
    turns = []
    speech_duration = supported_duration = 0.0
    for segment in speech_turns(audio):
        turn = deepcopy(segment)
        turn["human_speech"], turn["human_speech_reason"] = human_speech_evidence(turn, mode)
        speakers = turn["speaker_ids"]
        turn["evidence"] = evidence_for_turn(turn, frames, fps)
        duration = max(0.0, turn["end"] - turn["start"])
        speech_duration += duration if turn["human_speech"] else 0
        # 重叠对白需要单人音轨，不能把整条混音交给一张脸。
        if turn["human_speech"] and len(speakers) == 1:
            supported_fraction = max((candidate["frame_coverage"] * candidate["positive_fraction"]
                                      for candidate in turn["evidence"] if candidate["support"] > 0), default=0.0)
            supported_duration += duration * min(1.0, supported_fraction)
            for candidate in turn["evidence"]:
                votes[speakers[0]][candidate["person_id"]] += candidate["support"] * duration
        turns.append(turn)
    speaker_results = {}
    total = matched = 0.0
    for speaker, person_votes in votes.items():
        ranked = sorted(person_votes.items(), key=lambda item: (-item[1], item[0]))
        weight = sum(person_votes.values())
        first_person, first_weight = ranked[0]
        purity = first_weight / weight if weight > 0 else 0.0
        accepted = weight >= 0.15 and purity >= 0.75
        speaker_results[speaker] = {
            "person_id": first_person if accepted else None,
            "status": "bound" if accepted else "ambiguous_visual_identity",
            "visual_consistency": purity, "support_weight": weight,
            "person_votes": dict(ranked),
        }
        total += weight
        matched += first_weight
    consistency = matched / total if total > 0 else 0.0
    coverage = supported_duration / speech_duration if speech_duration > 0 else 0.0
    # 近平局时偏好较少碎片的声学结果，但不强制等于画面人数。
    score = consistency * coverage - 0.005 * max(0, len(votes) - 1)
    return {"audio": audio, "turns": turns, "speakers": speaker_results,
            "visual_consistency": consistency, "selection_score": score,
            "evidence_coverage": coverage, "asr_speech_seconds": speech_duration,
            "single_speaker_asd_supported_seconds": supported_duration,
            "total_visual_support": total}


def words_text(words):
    texts = [word["text"] for word in words]
    unspaced = any(re.search(r"[\u3400-\u9fff\u3040-\u30ff]", text) for text in texts)
    return re.sub(r"[ \t]+", " ", ("" if unspaced or any(text.startswith(" ") for text in texts) else " ").join(texts)).strip()


def independent_visual_reference(turn, speakers, eligible_people):
    if len(turn["speaker_ids"]) != 1:
        return None
    speaker = speakers.get(turn["speaker_ids"][0])
    if speaker is None or speaker["person_id"] not in eligible_people:
        return None
    # The turn being recovered must not supply its own reference votes.
    votes = dict(speaker["person_votes"])
    duration = turn["end"] - turn["start"]
    for candidate in turn["evidence"]:
        person = candidate["person_id"]
        votes[person] = max(0.0, votes[person] - candidate["support"] * duration)
    weight = sum(votes.values())
    if weight < .15:
        return None
    person = max(votes, key=votes.get)
    consistency = votes[person] / weight
    if person != speaker["person_id"] or consistency < .75:
        return None
    return {"person_id": person, "visual_consistency": consistency, "support_weight": weight}


def sustained_visual_anchor(piece, person, frames, fps):
    first, last = math.floor(piece["start"] * fps), math.ceil(piece["end"] * fps)
    runs = []
    for frame in sorted(frame for frame in frames[person] if first <= frame < last):
        if not runs or frame != runs[-1][1]:
            runs.append([frame, frame + 1])
        else:
            runs[-1][1] = frame + 1
    for first, last in runs:
        # At least 0.4 seconds of continuous evidence, not a few isolated detections.
        if last - first < math.ceil(.4 * fps):
            continue
        interval = {"start": first / fps, "end": last / fps}
        evidence = evidence_for_turn(interval, frames, fps)
        top = evidence[0]
        runner_up = evidence[1]["support"] if len(evidence) > 1 else 0
        if (top["person_id"] == person and top["support"] >= .25 and
                top["positive_fraction"] >= .6 and top["support"] - runner_up >= .25):
            return {"interval": interval, "evidence": evidence}
    return None


def bind_cross_shot_turn(turn, shot_intervals, frames, fps, speakers, eligible_people):
    """Keep the spoken turn whole and select only a supported face identity."""
    piece = {**turn, "source_asr_text": turn.get("source_asr_text", turn["text"]),
             "cross_shot_translation_unit": True, "visual_person_id": None,
             "visual_assignment": "cross_shot_voice_without_reliable_face"}
    reference = independent_visual_reference(turn, speakers, eligible_people)
    if reference is not None:
        person = reference["person_id"]
        for interval in shot_intervals:
            anchor = sustained_visual_anchor(interval, person, frames, fps)
            if anchor is not None:
                piece.update(visual_person_id=person, visual_assignment="global_voice_local_visual_anchor",
                             binding_recoveries=[{"reference": reference, "anchor": anchor}])
                return piece

    ranked = turn["evidence"]
    if ranked:
        top = ranked[0]
        runner_up = ranked[1]["support"] if len(ranked) > 1 else 0.
        if (top["frame_coverage"] >= .25 and top["positive_fraction"] >= .6 and
                top["support"] - runner_up >= .25 and top["support"] >= 2 * runner_up and
                (reference is None or any(sustained_visual_anchor(shot, top["person_id"], frames, fps)
                                          for shot in shot_intervals))):
            piece.update(visual_person_id=top["person_id"], visual_assignment="cross_shot_dominant_face")
    return piece


def visual_voice_conflict(turn, turns, frames, fps):
    """Reject a brief face match contradicted by independent voice/face evidence.

    A diarization label can span several characters, and a character can have
    several labels. Neither alone is a conflict. Require both a different voice
    established on this face and this voice established on other faces. Strong
    sustained local mouth motion takes precedence over acoustic clustering.
    """
    person = turn["visual_person_id"]
    voices = turn["speaker_ids"]
    if person is None or len(voices) != 1 or sustained_visual_anchor(turn, person, frames, fps):
        return None
    voice = voices[0]
    face_votes, voice_votes = defaultdict(float), defaultdict(float)
    face_turns, voice_turns = defaultdict(int), defaultdict(int)
    for other in turns:
        if (not other["human_speech"] or len(other["speaker_ids"]) != 1
                or min(turn["end"], other["end"]) > max(turn["start"], other["start"])):
            continue
        evidence = other["evidence"]
        if not evidence:
            continue
        top = evidence[0]
        runner_up = evidence[1]["support"] if len(evidence) > 1 else 0.
        if (not strong_visual_evidence(top) or top["support"] - runner_up < .25
                or other["end"] - other["start"] < .4):
            continue
        weight = top["support"] * (other["end"] - other["start"])
        other_voice, other_person = other["speaker_ids"][0], top["person_id"]
        if other_person == person:
            face_votes[other_voice] += weight
            face_turns[other_voice] += 1
        if other_voice == voice:
            voice_votes[other_person] += weight
            voice_turns[other_person] += 1
    if not face_votes or not voice_votes:
        return None
    dominant = max(face_votes, key=face_votes.get)
    face_purity = face_votes[dominant] / sum(face_votes.values())
    outside_weight = sum(weight for face, weight in voice_votes.items() if face != person)
    outside_turns = sum(count for face, count in voice_turns.items() if face != person)
    if (dominant == voice or face_turns[dominant] < 2 or outside_turns < 2
            or face_purity < .75 or outside_weight / sum(voice_votes.values()) < .75):
        return None
    return {"candidate_person_id": person, "acoustic_speaker_id": voice,
            "face_voice_votes": dict(face_votes), "voice_person_votes": dict(voice_votes),
            "independent_face_turns": dict(face_turns), "independent_voice_turns": dict(voice_turns)}


def visual_speech_turns(turns, frames, shots, fps, speakers, eligible_people):
    """A voice cluster may belong to several on-screen characters; bind locally."""
    result = []
    for turn in turns:
        words = turn.get("words", [])
        if (len(turn["speaker_ids"]) > 1 or not turn["human_speech"] or not words or
                any(word.get("start") is None or word.get("end") is None for word in words)):
            result.append({**turn, "source_asr_text": turn.get("source_asr_text", turn["text"]),
                           "visual_person_id": None, "visual_assignment": "unresolved_word_or_speaker_evidence"})
            continue
        shot_intervals = [{"start": max(turn["start"], shot["start_frame"] / fps),
                           "end": min(turn["end"], shot["end_frame"] / fps)}
                          for shot in shots if max(turn["start"], shot["start_frame"] / fps)
                          < min(turn["end"], shot["end_frame"] / fps)]
        if len(shot_intervals) > 1:
            result.append(bind_cross_shot_turn(turn, shot_intervals, frames, fps, speakers, eligible_people))
            continue
        groups = []
        current_person = None
        for word in words:
            center = (word["start"] + word["end"]) / 2
            shot = next((shot for shot in shots if shot["start_frame"] / fps <= center < shot["end_frame"] / fps), None)
            evidence = []
            if shot is not None:
                window = {"start": max(shot["start_frame"] / fps, word["start"] - .2),
                          "end": min(shot["end_frame"] / fps, word["end"] + .2)}
                evidence = evidence_for_turn(window, frames, fps)
            top = evidence[0] if evidence else None
            runner_up = evidence[1]["support"] if len(evidence) > 1 else 0
            strong = (top is not None and top["support"] >= .25 and top["frame_coverage"] >= .5
                      and top["positive_fraction"] >= .6 and top["support"] - runner_up >= .25)
            person = top["person_id"] if strong else None
            # Brief weak ASD evidence must not split a sentence into isolated characters.
            if not groups or person is not None and current_person is not None and person != current_person:
                groups.append({"person": person, "words": []})
                current_person = person
            elif person is not None:
                current_person = person
                groups[-1]["person"] = person
            groups[-1]["words"].append(word)
        for group in groups:
            items = group["words"]
            piece = {**turn, "start": items[0]["start"], "end": items[-1]["end"],
                     "text": words_text(items), "words": items, "source_asr_text": turn.get("source_asr_text", turn["text"]),
                     "visual_person_id": None, "visual_assignment": "unresolved_local_visual_evidence"}
            piece["evidence"] = evidence_for_turn(piece, frames, fps)
            ranked = piece["evidence"]
            top = ranked[0] if ranked else None
            runner_up = ranked[1]["support"] if len(ranked) > 1 else 0
            if top is not None and group["person"] in (None, top["person_id"]):
                strong = (top["support"] >= .25 and top["frame_coverage"] >= .25 and
                          top["positive_fraction"] >= .6 and top["support"] - runner_up >= .25)
                # 句尾停顿会稀释整句 ASD；保留已经通过逐词竞争检查的同一人锚点。
                anchored = (group["person"] == top["person_id"] and top["frame_coverage"] >= .25 and
                            top["positive_fraction"] >= .5 and top["support"] > 0 and
                            top["support"] >= 2 * runner_up)
                if strong or anchored:
                    piece.update(visual_person_id=top["person_id"], visual_assignment=(
                        "word_local_visual_evidence" if strong else "consistent_word_visual_evidence"))
                elif (top["frame_coverage"] < .25 and top["mean_asd_logit"] >= .25 and
                      top["positive_fraction"] >= .6):
                    reference = independent_visual_reference(turn, speakers, eligible_people)
                    if reference is not None and reference["person_id"] == top["person_id"]:
                        anchor = sustained_visual_anchor(piece, top["person_id"], frames, fps)
                        if anchor is not None:
                            piece.update(visual_person_id=top["person_id"],
                                         visual_assignment="global_voice_local_visual_anchor",
                                         binding_recoveries=[{"reference": reference, "anchor": anchor}])
            result.append(piece)

    merged = []
    for turn in result:
        conflict = visual_voice_conflict(turn, turns, frames, fps)
        if conflict is not None:
            turn.update(visual_person_id=None, visual_assignment="independent_acoustic_visual_conflict",
                        binding_conflict=conflict)
        previous = merged[-1] if merged else None
        compatible_voice = previous is not None and (previous["speaker_ids"] == turn["speaker_ids"] or (
            len(previous["speaker_ids"]) <= 1 and len(turn["speaker_ids"]) <= 1 and
            (not previous["speaker_ids"] or not turn["speaker_ids"]) and
            previous["source_asr_text"] == turn["source_asr_text"]))
        merge = (previous is not None and turn["visual_person_id"] is not None and
                 previous["visual_person_id"] == turn["visual_person_id"] and
                 previous.get("source_language") == turn.get("source_language") and
                 compatible_voice and len(turn["speaker_ids"]) <= 1 and
                 previous["human_speech"] and turn["human_speech"] and
                 0 <= turn["start"] - previous["end"] <= .5 and turn["end"] - previous["start"] <= 12 and
                 not re.search(r"[。！？.!?][\"'”’）)]*\s*$", previous["text"]))
        if merge:
            previous["words"].extend(turn["words"])
            speakers = previous["speaker_ids"] or turn["speaker_ids"]
            previous.update(end=turn["end"], text=words_text(previous["words"]), speaker_ids=speakers,
                            speaker_id=speakers[0] if len(speakers) == 1 else None)
            previous["evidence"] = evidence_for_turn(previous, frames, fps)
            if "binding_recoveries" in turn:
                previous.setdefault("binding_recoveries", []).extend(turn["binding_recoveries"])
        else:
            merged.append(turn)
    return merged


def speaker_turn_merge_policy(max_gap=.8, max_duration=15.):
    if not math.isfinite(max_gap) or not math.isfinite(max_duration) or max_gap < 0 or max_duration <= 0:
        raise ValueError("Speaker-turn gap must be nonnegative and duration must be positive")
    return {"policy": SPEAKER_TURN_MERGE_POLICY, "max_gap_seconds": max_gap,
            "max_duration_seconds": max_duration, "cross_shot": "confirmed_person_or_anchored_voice"}


def ends_sentence(row):
    return bool(re.search(r"[。！？.!?][\"'”’）)]*\s*$", row["text"]))


def repaired_sentence_edge(left, right):
    """Identify timing edges that divide a continuing ASR sentence."""
    if ends_sentence(left):
        return False
    source = left.get("source_asr_text", "")
    joined = "".join((left["text"] + right["text"]).split())
    if source and source == right.get("source_asr_text") and joined in "".join(source.split()):
        return True
    edge_words = left["words"][-1:] + right["words"][:1]
    return any(word.get("alignment_method") == "local_forced_alignment"
               and word["end"] - word["start"] <= .12 for word in edge_words)


def strong_visual_evidence(item):
    return item["support"] >= .25 and item["frame_coverage"] >= .25 and item["positive_fraction"] >= .6


def continuation_anchor(parts):
    if any(part.get("binding_conflict") for part in parts):
        return None
    people = {part["person_id"] for part in parts if part["person_id"] is not None}
    if len(people) != 1:
        return None
    person = next(iter(people))
    if any(evidence["person_id"] != person and strong_visual_evidence(evidence)
           for part in parts for evidence in part.get("binding_evidence", [])):
        return None
    anchors = [(evidence["support"], part)
               for part in parts if part["person_id"] == person and part["status"] == "bound"
               and part["speaker_id"] == f"visual__{person}"
               for evidence in part.get("binding_evidence", [])
               if evidence["person_id"] == person and strong_visual_evidence(evidence)]
    return max(anchors, key=lambda entry: entry[0])[1] if anchors else None


def merge_speaker_turns(plan, max_gap=.8, max_duration=15.):
    """Group continuous same-speaker speech, retaining the original timed parts."""
    policy = speaker_turn_merge_policy(max_gap, max_duration)
    result = deepcopy(plan)
    rows = sorted(result["utterances"], key=lambda row: (row["start"], row["end"]))
    fps = plan["fps"]

    def speaker(row):
        acoustic = row.get("acoustic_speaker_ids", row["speaker_ids"])
        if not row["human_speech"] or len(row["speaker_ids"]) != 1 or len(acoustic) > 1:
            return None
        if row["person_id"] is None and row["speaker_id"] not in acoustic:
            return None
        return row["speaker_id"], row["person_id"], row.get("source_language")

    def shot(row):
        return next((item["id"] for item in plan["shots"] if
                     item["start_frame"] / fps <= row["start"] < row["end"] <= item["end_frame"] / fps), None)

    def bound_visual(row):
        return (row.get("status") == "bound" and row["person_id"] is not None and
                row["speaker_id"] == f"visual__{row['person_id']}")

    def acoustic_ids(row):
        return set(row.get("acoustic_speaker_ids", row["speaker_ids"]))

    overlapping = {row["id"] for row in rows if row["human_speech"] and any(
        other["id"] != row["id"] and other["human_speech"] and
        min(row["end"], other["end"]) - max(row["start"], other["start"]) > 1 / fps for other in rows)}
    groups = []
    for row in rows:
        previous = groups[-1] if groups else []
        key, shot_id = speaker(row), shot(row)
        same_shot = previous and shot_id is not None and shot(previous[-1]) == shot_id
        known_voices = set().union(*(acoustic_ids(part) for part in previous)) if previous else set()
        incoming_voices = acoustic_ids(row)
        compatible_voice = (len(known_voices) <= 1 and
                            (not known_voices or not incoming_voices or known_voices == incoming_voices))
        audible_continuation = (previous and previous[-1]["person_id"] is None and row["person_id"] is None
                                and len(known_voices) == 1 and known_voices == incoming_voices
                                and not ends_sentence(previous[-1])
                                and not any(strong_visual_evidence(evidence) for part in (previous[-1], row)
                                            for evidence in part.get("binding_evidence", ())))
        cross_shot_continuation = previous and (bound_visual(previous[-1]) and bound_visual(row) or
                                                plan.get("speakers", {}).get(row["speaker_id"], {}).get("status") == "bound"
                                                or audible_continuation)
        gap_limit = max_gap + (1 / fps if previous and repaired_sentence_edge(previous[-1], row) else 0.)
        if (previous and key is not None and speaker(previous[-1]) == key and
                compatible_voice and (same_shot or cross_shot_continuation) and
                row["id"] not in overlapping and previous[-1]["id"] not in overlapping and
                0 <= row["start"] - previous[-1]["end"] <= gap_limit + 1e-9 and
                row["end"] - previous[0]["start"] <= max_duration + 1e-9):
            previous.append(row)
        else:
            groups.append([row])
    joined = []
    for group in groups:
        while joined:
            previous = joined[-1]
            parts = previous + group
            repaired = repaired_sentence_edge(previous[-1], group[0])
            voices_before = set().union(*(acoustic_ids(part) for part in previous))
            voices_after = set().union(*(acoustic_ids(part) for part in group))
            voices = voices_before | voices_after
            same_known_voice = (len(voices) == 1 and bool(voices_before & voices_after) and
                                plan.get("speakers", {}).get(next(iter(voices)), {}).get("status")
                                != "ambiguous_visual_identity")
            unfinished = repaired and not any(ends_sentence(part) for part in parts[:-1])
            gap = group[0]["start"] - previous[-1]["end"]
            if (not (same_known_voice or unfinished) or len(voices) > 1
                    or len({part.get("source_language") for part in parts}) > 1
                    or not all(part["human_speech"] and len(part["speaker_ids"]) == 1 and part["id"] not in overlapping
                               for part in parts)
                    or not 0 <= gap <= max_gap + (1 / fps if repaired else 0.) + 1e-9
                    or parts[-1]["end"] - parts[0]["start"] > max_duration + 1e-9
                    or continuation_anchor(parts) is None):
                break
            joined.pop()
            group = parts
        joined.append(group)

    merged = []
    for parts in joined:
        row = deepcopy(parts[0])
        row["source_parts"] = parts
        if len(parts) > 1:
            row.update(end=parts[-1]["end"], text=words_text([{"text": part["text"]} for part in parts]),
                       words=deepcopy([word for part in parts for word in part["words"]]),
                       source_asr_text=words_text([{"text": text} for text in dict.fromkeys(
                           part["source_asr_text"] for part in parts)]),
                       untimed_words=deepcopy([word for part in parts for word in part.get("untimed_words", [])]),
                       track_ids=list(dict.fromkeys(track for part in parts for track in part["track_ids"])),
                       asr_confidence={"backend": "source_turn_group", "source_ids": [part["id"] for part in parts]},
                       binding_evidence=[], assignment_source="continuous_same_speaker_from_source_parts")
            if any(part["person_id"] is None for part in parts):
                anchor = continuation_anchor(parts)
                if anchor is not None:
                    row.update(person_id=anchor["person_id"], status=anchor["status"],
                               speaker_id=anchor["speaker_id"], speaker_ids=anchor["speaker_ids"],
                               speaker_identity_source=anchor["speaker_identity_source"],
                               assignment_source="supported_speaker_continuation")
            acoustic = list(dict.fromkeys(speaker for part in parts for speaker in part.get("acoustic_speaker_ids", part["speaker_ids"])))
            row.update(acoustic_speaker_ids=acoustic, acoustic_speaker_id=acoustic[0] if len(acoustic) == 1 else None)
            if len({shot(part) for part in parts}) > 1 or any(shot(part) is None for part in parts):
                row.update(cross_shot_translation_unit=True,
                           acoustic_identity_confirmed=(len(acoustic) == 1 and all(
                               part.get("acoustic_speaker_ids", part["speaker_ids"]) == acoustic for part in parts)))
            first, last = math.floor(row["start"] * fps), math.ceil(row["end"] * fps)
            visible = {frame for track in plan["tracks"] if row["person_id"] is not None and track["person_id"] == row["person_id"]
                       for frame in track["frames"] if first <= frame < last}
            row["face_detection_frame_coverage"] = len(visible) / max(1, last - first)
        merged.append(row)
    result["utterances"] = merged
    result["diagnostics"]["speaker_turn_merging"] = {
        **policy, "input_utterances": len(rows), "output_turns": len(merged)}
    return result


def build_plan(vision, identity, audio_candidates, mode="speaker_visual", merge_turns=False, merge_gap=.8,
               merge_duration=15., preserve_target_language=None):
    if mode != "speaker_visual":
        raise ValueError("Only speaker_visual fusion is supported")
    frames = frame_evidence(vision, identity)
    assessed = [assess_audio(split_dialogue_languages(audio) if preserve_target_language else audio,
                             frames, vision["fps"], mode) for audio in audio_candidates]
    best = max(assessed, key=lambda candidate: candidate["selection_score"])
    mapping, identities = identity_map(identity)
    tracks = [{**track,
               "person_id": mapping[track["id"]],
               "identity_candidate_id": mapping[track["id"]],
               "identity_quality": identities[track["id"]]["quality"]} for track in vision["tracks"]]
    utterances = []
    eligible_people = {mapping[track["id"]] for track in identity["tracks"] if track["quality"]["match_eligible"]}
    turns = visual_speech_turns(best["turns"], frames, vision["shots"], vision["fps"],
                               best["speakers"], eligible_people)
    for index, turn in enumerate(turns):
        speakers = turn["speaker_ids"]
        speaker = speakers[0] if len(speakers) == 1 else None
        local = turn["evidence"]
        person, source = turn["visual_person_id"], turn["visual_assignment"]
        if not turn["human_speech"]:
            person, source = None, "not_accepted_human_speech"
        first, last = math.floor(turn["start"] * vision["fps"]), math.ceil(turn["end"] * vision["fps"])
        visible = {frame for track in tracks if track["person_id"] == person
                   for frame in track["frames"] if first <= frame < last} if person else set()
        utterances.append({"id": f"utterance_{index + 1:03d}", "start": turn["start"], "end": turn["end"],
                           "text": turn["text"], "speaker_id": speaker, "speaker_ids": speakers,
                           "human_speech": turn["human_speech"], "human_speech_reason": turn["human_speech_reason"],
                           "asr_confidence": turn.get("asr_confidence", {}),
                           "person_id": person, "status": "bound" if person else "unresolved",
                           "assignment_source": source, "binding_evidence": local,
                           "track_ids": [track["id"] for track in tracks if track["person_id"] == person
                                         and any(first <= frame < last for frame in track["frames"])],
                           "face_detection_frame_coverage": len(visible) / max(1, last - first),
                           "source_asr_text": turn.get("source_asr_text", turn["text"]),
                           "untimed_words": turn.get("untimed_words", []),
                           "words": turn.get("words", [])})
        row = utterances[-1]
        if turn.get("source_language"):
            row.update(source_language=turn["source_language"],
                       requires_translation=turn["source_language"] != preserve_target_language)
        if "binding_conflict" in turn:
            row["binding_conflict"] = turn["binding_conflict"]
        if "binding_recoveries" in turn:
            row["binding_recoveries"] = turn["binding_recoveries"]
        if turn.get("cross_shot_translation_unit"):
            row.update(cross_shot_translation_unit=True, acoustic_identity_confirmed=len(speakers) == 1)
        row.update(acoustic_speaker_id=speaker, acoustic_speaker_ids=list(speakers))
        if person is not None and len(speakers) <= 1:
            visual_speaker = f"visual__{person}"
            row.update(speaker_id=visual_speaker, speaker_ids=[visual_speaker],
                       speaker_identity_source="bound_visual_person")
        elif not speakers and turn["human_speech"]:
            unknown_speaker = f"unknown_{row['id']}"
            row.update(speaker_id=unknown_speaker, speaker_ids=[unknown_speaker],
                       speaker_identity_source="unknown_voice")
    audio = best["audio"]
    backend = audio["models"]["diarization"]["backend"]
    diagnostics = []
    for candidate in assessed:
        diagnostics.append({"audio_file": candidate["audio"].get("_result_path"),
                            "backend": candidate["audio"]["models"]["diarization"]["backend"],
                            "speaker_count": len(candidate["speakers"]),
                            "visual_consistency": candidate["visual_consistency"],
                            "evidence_coverage": candidate["evidence_coverage"],
                            "asr_speech_seconds": candidate["asr_speech_seconds"],
                            "single_speaker_asd_supported_seconds": candidate["single_speaker_asd_supported_seconds"],
                            "selection_score": candidate["selection_score"],
                            "speaker_bindings": candidate["speakers"]})
    plan = {"schema_version": 1, "fps": vision["fps"], "frames": vision["frames"],
            "width": vision["width"], "height": vision["height"], "shots": vision["shots"],
            "source_video": vision["video_path"], "source_audio": audio["source_audio"],
            "selected_audio_backend": backend, "selected_audio_result": audio.get("_result_path"),
            "models": {"audio": audio["models"], "vision": vision["models"], "identity": identity["models"]},
            "tracks": tracks, "speakers": best["speakers"], "utterances": utterances,
            "diagnostics": {"audio_candidates": diagnostics, "fusion_mode": mode,
                            "selection_rule": "visual_consistency * evidence_coverage - 0.005 * extra_clusters",
                            "human_speech_filter": "ASR evidence; nonlinguistic sounds and mixed sources are not perfectly classified"}}
    plan["diagnostics"]["visual_binding_policy"] = VISUAL_BINDING_POLICY
    if any(row["human_speech"] and row.get("requires_translation") is False for row in utterances):
        plan["diagnostics"]["preserved_target_language"] = preserve_target_language
    return merge_speaker_turns(plan, merge_gap, merge_duration) if merge_turns else plan


def run_stage(*, vision, identity, audio, output, mode="speaker_visual", merge_speaker_turns=False,
              speaker_turn_max_gap_seconds=.8, speaker_turn_max_seconds=15., overwrite=False,
              preserve_target_language=None):
    output = Path(output)
    if output.exists() and not overwrite:
        raise FileExistsError(output)
    candidates = []
    for path in audio:
        candidate = json.loads(Path(path).read_text())
        candidate["_result_path"] = str(Path(path).resolve())
        candidates.append(candidate)
    if len({audio.get("audio_sha256") for audio in candidates}) > 1:
        raise ValueError("Audio candidates must analyze the same waveform")
    plan = build_plan(json.loads(Path(vision).read_text()), json.loads(Path(identity).read_text()), candidates, mode,
                      merge_speaker_turns, speaker_turn_max_gap_seconds, speaker_turn_max_seconds,
                      preserve_target_language=preserve_target_language)
    write_json(output, plan)
    summary = {"selected_audio_backend": plan["selected_audio_backend"],
               "utterances": [{key: item[key] for key in ("id", "start", "end", "text", "speaker_id", "person_id", "face_detection_frame_coverage")} for item in plan["utterances"]]}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return plan
