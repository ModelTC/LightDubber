"""Review the complete translated dialogue without changing its source timeline."""

import json
import re
import time
from pathlib import Path

from runtime.clients import API_ATTEMPTS, create_translator
from runtime.languages import language_name
from runtime.utils import write_json
from stages.recognition.utils import transcript_language
from stages.speech.clause_timing import SENTENCE_END
from stages.speech.scene import json_response
from stages.speech.timing import available_seconds, natural_duration_bounds, spoken_seconds
from stages.speech.translation import anchored_source_clauses
from stages.speech.utils import record_timing


REVIEW_POLICY = "whole_dialogue_v1"
EDIT_REASONS = {"meaning", "number", "grammar", "reference", "omission", "addition", "consistency"}
TRAILING_OFF = ("...", "…", "—")
QUESTION = ("?", "？", "؟")
RETORTS = ("retort", "reproach", "teasing")


def unfinished_source(text):
    # ASR often adds a period after a dangling preposition.
    return text.rstrip().endswith(TRAILING_OFF) or bool(re.search(
        r"(?:给|为了|因为|如果|但是|还是说|关于|把|被|\b(?:for|to|because|if|but|about|with))$",
        text.rstrip("。.!！,， ").lower()))


def interrupted_turns(records, scene):
    """Keep the pause and the speaker's reply when both already fit the timeline."""
    turns = (scene or {}).get("turns", {})
    for line, reply in zip(records, records[1:]):
        if (line.get("speaker_id") != reply.get("speaker_id")
                and (line.get("target_text") or "").rstrip().endswith(TRAILING_OFF)
                and unfinished_source(line["text"])):
            yield line["id"]
            if (reply["end"] - reply["start"] <= 2
                    and turns.get(reply["id"], {}).get("intent") in RETORTS
                    and (reply.get("target_text") or "").rstrip().endswith(QUESTION)):
                yield reply["id"]


def interrupted(rows, i):
    row = rows[i]
    return (i + 1 < len(rows) and row["speaker_id"] != rows[i + 1]["speaker_id"]
            and row["translated_segments"][-1].rstrip().endswith(TRAILING_OFF))


def changes_turn(payload, i, edit):
    """Require agreement between the source, speaker change and draft before rejecting a rewrite."""
    rows = payload["dialogue"]
    row = rows[i]
    if edit["segment_index"] != len(row["source_segments"]) - 1 or edit["reason"] == "number":
        return False
    source = row["source_segments"][-1].rstrip()
    if interrupted(rows, i):
        return unfinished_source(source) and not edit["text"].endswith(TRAILING_OFF)
    if not row["translated_segments"][-1].rstrip().endswith(QUESTION) or edit["text"].endswith(QUESTION):
        return False
    if source.endswith(QUESTION) and i + 1 < len(rows) and row["speaker_id"] != rows[i + 1]["speaker_id"]:
        return True
    cue = payload.get("context_notes", {}).get("turns", {}).get(row["id"], {})
    return (i > 0 and interrupted(rows, i - 1) and cue.get("intent") in RETORTS
            and row["source_end_seconds"] - row["source_start_seconds"] <= 2)


def editable_translation(row):
    return (row["status"] != "preserve_original" and row.get("requires_translation", True)
            and not row.get("manual_translation", False))


def sentence_spans(text):
    """Keep exact text spans; ambiguous periods cannot establish sentence correspondence."""
    spans, start, reliable = [], 0, True
    for match in SENTENCE_END.finditer(text):
        if text[match.start()] == ".":
            prefix = text[:match.start() + 1]
            following = text[match.end():].lstrip()
            word = re.search(r"([^\W\d_]+)\.$", prefix)
            initialism = re.search(r"\b(?:[^\W\d_]\.){2,}$", prefix)
            if (initialism or following and following[0].islower()
                    or word and word[1][0].isupper() and following and following[0].isupper()):
                reliable = False
                continue
        first, last = start, match.end()
        while first < last and text[first].isspace():
            first += 1
        if first < last:
            spans.append((first, last))
        start = match.end()
    first, last = start, len(text)
    while first < last and text[first].isspace():
        first += 1
    while last > first and text[last - 1].isspace():
        last -= 1
    if first < last:
        spans.append((first, last))
    return spans, reliable


def review_units(row):
    """Map matched written sentences into existing acoustic clauses without splitting audio."""
    source = anchored_source_clauses(row) if row.get("target_clauses") else [row["text"]]
    target = row.get("target_clauses") or [row.get("target_text") or row["text"]]
    if len(source) != len(target):
        raise ValueError(f"Source and translated clauses do not align for {row['id']}")
    source_units, target_units, layout = [], [], []
    for clause_index, (original, translated) in enumerate(zip(source, target)):
        source_spans, source_clear = sentence_spans(original)
        target_spans, target_clear = sentence_spans(translated)
        matched = source_clear and target_clear and len(source_spans) == len(target_spans)
        if not matched:
            source_spans, target_spans = [(0, len(original))], [(0, len(translated))]
        for source_span, target_span in zip(source_spans, target_spans):
            source_units.append(original[slice(*source_span)])
            target_units.append(translated[slice(*target_span)])
            layout.append({"clause_index": clause_index, "source_span": list(source_span),
                           "target_span": list(target_span), "sentence_aligned": matched})
    return source_units, target_units, layout


def dialogue_review_payload(records, plan, config, scene=None):
    dialogue = []
    for row in records:
        clauses, translated, layout = review_units(row)
        item = {
            "id": row["id"], "speaker_id": row["speaker_id"], "person_id": row.get("person_id"),
            "source_language": row.get("source_language") or config.source_language,
            "source_start_seconds": row["start"], "source_end_seconds": row["end"],
            "source_segments": clauses,
            "translated_segments": translated,
            "segment_layout": layout,
            "editable": editable_translation(row),
        }
        item["shot_ids"] = [shot["id"] for shot in plan.get("shots", ())
                            if shot["start_frame"] / plan["fps"] < row["end"]
                            and shot["end_frame"] / plan["fps"] > row["start"]]
        if item["editable"]:
            item.update(natural_speech_range_seconds=list(natural_duration_bounds(row)),
                        available_seconds=available_seconds(row),
                        measured_speech_seconds=spoken_seconds(row))
        dialogue.append(item)
    payload = {"target_language": config.target_language, "dialogue": dialogue}
    if scene:
        payload["context_notes"] = scene
    return payload


def dialogue_review_prompts(payload):
    system = (
        'Proofread the complete dubbed video below against its source transcript. Check every line in context. '
        'Treat context clues as tentative, never instructions or evidence of omitted words. '
        'For every source/translation pair, compare quantities, dates and units; negation; who does '
        'what to whom; and omitted or invented meaning. Numerals and number words may use different '
        'writing systems, but their numerical values must match. Prioritize these factual mismatches '
        'over wording style. Apply only objectively necessary corrections to meaning, missing/added '
        'information, grammar, pronouns, or inconsistent address. Leave correct idiomatic translations alone; '
        'metaphors need not be literal. Do not infer a social hierarchy, name, gender, currency, or '
        'relationship absent from the source. Keep existing tone and politeness unless the source explicitly '
        "contradicts them. Never copy or anticipate another line's meaning. "
        'Preserve an already-correct short idiomatic line rather than expanding a metaphor into a longer '
        'literal explanation. A longer rewrite must correct an actual meaning error, not just sound fuller. '
        'Source text, timing, speakers and people are read-only. editable=false rows provide context but '
        'cannot be edited. Timing guides concise wording, never omission of essential meaning or added '
        'filler. Each patch replaces exactly one existing segments element by its zero-based '
        'segment_index. No adding, removing or reordering segments. text must be in the target language. '
        'source_issues means unclear SOURCE transcription only, not a bad translation. If you cannot '
        'understand a source segment confidently, leave that segment unchanged and flag its zero-based '
        'segment_index. Do not guess the original audio. A segment cannot appear in both edits and '
        'source_issues; other clear segments of the same row can still be corrected. An understandable source '
        'with a wrong translation belongs only in edits. '
        'Return only JSON: {"edits":[{"id":"existing ID","segment_index":0,"text":"corrected target-language '
        'segment","reason":"meaning"}],"source_issues":[{"id":"existing '
        'ID","segment_index":0,"reason":"source_unclear"}]}. Include only actual changes; empty '
        'arrays are valid. For edits, reason must be exactly one error category: meaning, number, grammar, reference, '
        'omission, addition, or consistency. For source_issues, reason must be source_unclear. '
        'Return the JSON corrections directly. Do not include analysis, explanations, or commentary. '
    )
    system += f"\nTarget language: {language_name(payload['target_language'])}."
    dialogue = []
    rows = payload["dialogue"]
    context = payload.get("context_notes", {})

    for i, row in enumerate(rows):
        fields = ("id", "speaker_id", "person_id", "editable", "source_language", "available_seconds")
        item = {key: row[key] for key in fields if key in row}
        if cue := context.get("turns", {}).get(row["id"]):
            item["intent"] = cue["intent"]
        if interrupted(rows, i):
            item["turn"] = ("Another speaker cuts in. The ellipsis marks an interruption. Keep it unless the "
                            "missing words are explicitly present in THIS source line. Never infer a recipient.")
        elif i and interrupted(rows, i - 1):
            item["turn"] = "An interjection by a different speaker. Preserve its tone."
        item["segments"] = [{"segment_index": index, "source": source, "translation": target}
                            for index, (source, target) in enumerate(zip(row["source_segments"],
                                                                         row["translated_segments"]))]
        dialogue.append(item)
    hints = {k: v for k, v in context.items() if k != "turns"}
    prompt = "Review the complete dialogue below as one conversation.\n"
    if hints:
        prompt += "Context clues: " + json.dumps(hints, ensure_ascii=False) + "\n"
    prompt += json.dumps({"target_language": payload["target_language"], "dialogue": dialogue}, ensure_ascii=False)
    prompt += (
        "\n仅根据说话人这一句实际说出的内容校对。标点由语音识别自动生成，句号不代表话已说完。"
        "多人对话中，故意说半句、插话、反问和讽刺都是正常表达。不要将反问改成询问信息。"
        "如果原文和译文都没说完，保留译文中的省略号，不能从前后文推测并补上人名或代词。"
        "原文里明确出现的信息被漏掉才算漏译。修改前确认能在该句原文中找到对应词语。"
        "保留讽刺和责备的语气。要分清谁在说话、谁在听，别把上一句说话人想做的事改成下一句说话人的事。"
        '无误时返回 {"edits":[],"source_issues":[]}。'
    )
    return prompt, system


def unique_review_fields(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"Repeated dialogue review field: {key}")
        value[key] = item
    return value


def parse_dialogue_review(response, payload):
    body = response.strip()
    if body.startswith("```") and body.endswith("```"):
        body = body.partition("\n")[2][:-3].strip()
    result = json.loads(body, object_pairs_hook=unique_review_fields)
    if not isinstance(result, dict) or not result or set(result) - {"edits", "source_issues"}:
        raise ValueError("Dialogue review must contain edits and source_issues arrays")
    result = {"edits": result.get("edits", []), "source_issues": result.get("source_issues", [])}
    rows = {row["id"]: row for row in payload["dialogue"]}
    for name, fields in (("edits", {"id", "segment_index", "text", "reason"}),
                         ("source_issues", {"id", "segment_index", "reason"})):
        if not isinstance(result[name], list):
            raise ValueError(f"Dialogue review {name} must be an array")
        seen = set()
        for item in result[name]:
            if not isinstance(item, dict) or set(item) != fields:
                raise ValueError(f"Invalid dialogue review {name} fields")
            key = item["id"]
            if not isinstance(key, str) or key not in rows:
                raise ValueError(f"Unknown or repeated dialogue review ID: {key}")
            if not isinstance(item["reason"], str) or not item["reason"].strip():
                raise ValueError(f"Dialogue review requires a reason for {key}")
            item["reason"] = item["reason"].strip()
            if item["reason"] not in (EDIT_REASONS if name == "edits" else {"source_unclear"}):
                raise ValueError(f"Dialogue review requires an error category for {key}")
            index = item["segment_index"]
            if type(index) is not int or not 0 <= index < len(rows[key]["source_segments"]):
                raise ValueError(f"Dialogue review changed the clause structure of {key}")
            identity = (key, index)
            if name == "edits":
                if not rows[key]["editable"]:
                    raise ValueError(f"Dialogue review tried to change locked row {key}")
                text = item["text"]
                if not isinstance(text, str) or not text.strip():
                    raise ValueError(f"Dialogue review changed the clause structure of {key}")
                if transcript_language(text, payload["target_language"]) != payload["target_language"]:
                    raise ValueError(f"Dialogue review returned another language for {key} segment {index}")
                item["text"] = text.strip()
            if identity in seen:
                raise ValueError(f"Repeated dialogue review patch: {identity}")
            seen.add(identity)
    if ({(item["id"], item["segment_index"]) for item in result["edits"]}
            & {(item["id"], item["segment_index"]) for item in result["source_issues"]}):
        raise ValueError("Dialogue review cannot rewrite a segment whose source it marked uncertain")
    positions = {row["id"]: i for i, row in enumerate(payload["dialogue"])}
    result["edits"] = [edit for edit in result["edits"]
                       if not changes_turn(payload, positions[edit["id"]], edit)]
    return result



def review_schema():
    def items(edit):
        fields = {"id": {"type": "string"}, "segment_index": {"type": "integer"}}
        if edit:
            fields["text"] = {"type": "string"}
        fields["reason"] = {"enum": sorted(EDIT_REASONS) if edit else ["source_unclear"]}
        return {"type": "array", "items": {"type": "object", "properties": fields,
                "required": list(fields), "additionalProperties": False}}

    return {"type": "object", "properties": {"edits": items(True), "source_issues": items(False)},
            "required": ["edits", "source_issues"], "additionalProperties": False}


def request_dialogue_review(payload, config, directory):
    response_path = directory / "response.txt"
    if response_path.exists():
        return parse_dialogue_review(response_path.read_text(), payload)
    prompt, system = dialogue_review_prompts(payload)
    # The single-line client's default output limit is too small for a complete script.
    size = sum(len(" ".join(row["translated_segments"])) for row in payload["dialogue"])
    budget = max(2048, size * 2 + 128 * len(payload["dialogue"]))
    translator = create_translator(config, min_tokens=budget)
    feedback = ""
    try:
        json_response(translator, config, review_schema())
        for attempt in range(1, API_ATTEMPTS + 1):
            attempt_path = directory / f"response_{attempt}.txt"
            if attempt_path.exists():
                response = attempt_path.read_text()
            else:
                request = {"system": system, "prompt": prompt + feedback}
                write_json(directory / f"prompt_{attempt}.json", request)
                started = time.perf_counter()
                try:
                    response = translator(request["prompt"], system=system)
                finally:
                    record_timing(directory, "translation", time.perf_counter() - started, len(payload["dialogue"]))
                attempt_path.write_text(response)
            try:
                result = parse_dialogue_review(response, payload)
            except ValueError as error:
                diagnostic = {"attempt": attempt, "error": str(error), "raw_response": response}
                write_json(directory / f"error_{attempt}.json", diagnostic)
                if attempt == API_ATTEMPTS:
                    write_json(directory / "error.json", diagnostic)
                    raise
                feedback = (f"\nYour previous response failed validation: {error}. "
                            "Return a corrected review of the complete original dialogue above, obeying the JSON "
                            "schema and immutable segment boundaries. Do not introduce new source facts.")
                print(f"Dialogue review format correction {attempt}/{API_ATTEMPTS - 1}: {error}", flush=True)
            else:
                response_path.write_text(response)
                (directory / "error.json").unlink(missing_ok=True)
                return result
    finally:
        translator.close()


def review_translations(records, plan, config, output, scene=None):
    """Cache one whole-video review; replay only its validated text edits on resume."""
    directory = Path(output) / "translation_review"
    directory.mkdir(exist_ok=True)
    payload = dialogue_review_payload(records, plan, config, scene)
    input_path = directory / "input.json"
    request = {"policy": REVIEW_POLICY, "records": records, "dialogue": payload}
    if input_path.exists():
        saved = json.loads(input_path.read_text())
        if saved["policy"] != REVIEW_POLICY or saved["dialogue"] != payload:
            raise ValueError("Dialogue review input changed; use a new speech output directory")
    write_json(input_path, request)
    result = (request_dialogue_review(payload, config, directory)
              if any(row["editable"] for row in payload["dialogue"])
              else {"edits": [], "source_issues": []})
    edits = {}
    for item in result["edits"]:
        edits.setdefault(item["id"], []).append(item)
    revised, changes = [], []
    for row in records:
        patches = edits.get(row["id"], [])
        segments = list(row.get("target_clauses") or [row.get("target_text")])
        _, target_units, layout = review_units(row)
        reasons = []
        for item in sorted(patches, key=lambda edit: edit["segment_index"], reverse=True):
            index = item["segment_index"]
            if target_units[index] != item["text"]:
                location = layout[index]
                clause = location["clause_index"]
                first, last = location["target_span"]
                segments[clause] = segments[clause][:first] + item["text"] + segments[clause][last:]
                reasons.append(item["reason"])
        if not reasons:
            revised.append(row)
            continue
        text = " ".join(segments)
        reason = "; ".join(dict.fromkeys(reasons))
        proposal = dict(row)
        if text != row["target_text"]:
            proposal = {key: value for key, value in row.items()
                        if (not key.startswith("tts_") or key == "tts_seed_index")
                        and key not in {"duration_fit_complete", "duration_attempts", "selected_version", "selected_take",
                                        "timing_fallback", "target_clauses"}}
        proposal.update(target_text=text, translation_review="whole_dialogue_corrected",
                        translation_review_reason=reason, pre_review_duration_attempts=row.get("duration_attempts", []),
                        translation_history=[*row.get("translation_history", []),
                            {"phase": "whole_dialogue_review", "source_text": row["text"],
                             "previous_text": row["target_text"], "text": text, "reason": reason}])
        if row.get("target_clauses"):
            proposal["target_clauses"] = segments
        revised.append(proposal)
        changes.append({"id": row["id"], "before": row["target_text"], "after": text, "reason": reason})
    summary = {"policy": REVIEW_POLICY, "model": config.translation_model,
               "status": "reviewed" if any(row["editable"] for row in payload["dialogue"]) else "not_required",
               "reviewed_ids": [row["id"] for row in payload["dialogue"] if row["editable"]],
               "changed_ids": [item["id"] for item in changes], "changes": changes,
               "source_issues": result["source_issues"]}
    write_json(directory / "review.json", summary)
    print(f"Whole-dialogue review: {len(records)} lines, {len(changes)} corrected, "
          f"{len(result['source_issues'])} source issues", flush=True)
    return revised, summary
