"""Prompts for translating a speaker turn within its source time window."""

import json
import math

from runtime.languages import language_name
from stages.speech.model import dialogue_context
from stages.speech.scene import line_notes
from stages.speech.timing import CJK, available_seconds, natural_duration_bounds, text_units, unit_budget


CLAUSE_PAUSE_MARKER = "<pause>"
SOURCE_SCOPE = (
    "Translate only the supplied source line or source segments. Use surrounding dialogue only to "
    "resolve references, tone, and word meaning. Each translation must contain only the meaning "
    "expressed in its own source segment. Keep unfinished sentences unfinished: a trailing comma "
    "or suspended clause must not acquire its conclusion from the following line. Do not move, "
    "repeat, or anticipate another segment's content. Timing targets never justify adding a "
    "conclusion, explanation, fact, or filler. Earlier translation drafts may be wrong; "
    "remove any content absent from the current source before adjusting their duration."
)
SPOKEN_FLOW = (
    "Use connected, idiomatic spoken phrasing. Keep closely related thoughts together with natural "
    "clauses and punctuation. Avoid turning them into a string of short standalone sentences or "
    "adding ellipses. Preserve genuine questions, emphatic reactions, and marked source pauses."
)


def clause_timing_hint(record):
    anchors = record.get("clause_anchors")
    if not anchors:
        return ""
    parts = {part["id"]: part["text"] for part in record.get("source_parts", ())}
    next_clauses = [{
        "source_begins_with": anchor.get("source_begins_with") or parts[anchor["next_part_id"]],
        "starts_at_seconds": round(anchor["onset_seconds"] - record["start"], 2),
    } for anchor in anchors]
    return (
        f"Keep the full turn coherent. Preserve one {CLAUSE_PAUSE_MARKER} placeholder immediately "
        "before the translation of each following source clause, in the given order. "
        "The placeholder marks the pause and will be removed before speaking. "
        f"Clause starts within the turn: {json.dumps(next_clauses, ensure_ascii=False)}\n"
    )


def anchored_source_clauses(record):
    """Split the original text only at the source boundaries identified on the waveform."""
    anchors = record.get("clause_anchors")
    if not anchors:
        return []
    text = record["text"]
    parts = record.get("source_parts") or [record]
    offsets, end = {}, 0
    for part in parts:
        start = text.find(part["text"], end)
        if start < 0:
            return []
        end = start + len(part["text"])
        offsets[part["id"]] = (start, end)
    boundaries = [0]
    for anchor in anchors:
        start, end = offsets[anchor.get("next_part_id", record["id"])]
        if suffix := anchor.get("source_begins_with"):
            start = text.find(suffix, max(start, boundaries[-1] + 1), end)
        if start <= boundaries[-1]:
            return []
        boundaries.append(start)
    return [text[left:right].strip() for left, right in zip(boundaries, [*boundaries[1:], len(text)])]



def flat_translation_format(count):
    example = json.dumps([f"segment {index + 1} translation" for index in range(count)])
    return (f"Return one flat JSON array of exactly {count} non-empty strings: {example}. "
            "Do not nest arrays or return objects.")


def anchored_translation_prompt(record, context, source_language, target_language, clauses, feedback=""):
    target = language_name(target_language)
    return (
        f"Context (for reference only):\n{context}\n\n"
        f"The original line lasts {record['end'] - record['start']:.2f} seconds. The following segments "
        f"belong to a single speaker, separated at existing pauses. Translate them from {language_name(source_language)} "
        f"into {target}, in the same order. {SOURCE_SCOPE} Preserve questions, "
        "address the right listener, and convey who did what. Keep an outcome stated in the current source even when it "
        "must be brief. Resolve slang and indirect forms of address to their actual role or meaning. "
        f"Do not invent a named or gendered person for an omitted object. Return exactly {len(clauses)} "
        "translated strings as a JSON array, natural together, preserving each source segment's meaning and sentence boundary.\n"
        f"{feedback}Source segments: {json.dumps(clauses, ensure_ascii=False)}\n"
        "Keep the time relation and completed result, even in reported speech. A natural impersonal phrase "
        "can avoid guessing an object.\n"
        f"{flat_translation_format(len(clauses))}"
    )


def timed_translated_text(record, response):
    """Return one speakable turn and its clauses when every source pause has a counterpart."""
    body = response.strip()
    if body.startswith("```") and body.endswith("```"):
        body = body.partition("\n")[2][:-3].strip()
    if record.get("clause_anchors") and body.startswith("["):
        parts = json.loads(body)
        if not isinstance(parts, list) or not all(isinstance(part, str) and part.strip() for part in parts):
            raise ValueError("Expected translated dialogue strings")
        parts = [part.strip() for part in parts]
    else:
        parts = [part.strip() for part in body.split(CLAUSE_PAUSE_MARKER)]
    text = " ".join(part for part in parts if part)
    if not text:
        raise ValueError("Translation returned no spoken text")
    anchors = record.get("clause_anchors", ())
    clauses = parts if anchors and len(parts) == len(anchors) + 1 and all(parts) else []
    return text, clauses


def _spoken_unit(language):
    return "spoken characters" if language in CJK else "spoken words"


def _natural_timing(record, target_language):
    original = record["end"] - record["start"]
    available = available_seconds(record)
    natural_min, natural_max = natural_duration_bounds(record)
    target = min(original, available)
    return {
        "source_duration_seconds": round(original, 3),
        "available_seconds": round(available, 3),
        "natural_speech_target_seconds": round(target, 3),
        "natural_duration_min_seconds": round(natural_min, 3),
        "natural_duration_max_seconds": round(natural_max, 3),
        "approximate_spoken_units": unit_budget(target, target_language) if target >= 1.6 else None,
    }


def translation_system_prompt(target_language, record=None):
    language = language_name(target_language)
    clauses = anchored_source_clauses(record) if record else []
    output = (f"Return the spoken dialogue as a JSON array of {language} strings, one per input segment. "
              f"{flat_translation_format(len(clauses))}" if clauses else f"Output only the spoken line in {language}.")
    return (
        f"Write dialogue that sounds like the scene was originally filmed in {language}. "
        "Localize everyday slang, implied subjects, indirect descriptions of professions, and conventional "
        "forms of address to the actual person or role they mean here. Only use a personal name or family "
        "relationship if the scene really identifies one. Use what a native speaker would normally say "
        "about the same situation. Preserve the precise action and any outcome stated in the source. "
        f"{SOURCE_SCOPE} "
        f"{output}"
    )


def translation_output_hint(target_language):
    language = language_name(target_language)
    return (
        f"Output only the translated line in {language}. {SOURCE_SCOPE}\n"
        "Translate the meaning a listener would understand. For a culturally specific reference, use its "
        f"normal {language} equivalent rather than inventing a person's name."
    )


def turn_context(record, conversation):
    """Mark speaker changes without exposing draft translations as context."""
    i = next((i for i, row in enumerate(conversation) if row["id"] == record["id"]), None)
    if i is None:
        return ""
    rows = conversation[max(0, i - 8):i + 9]
    roles = dict.fromkeys(row["speaker_id"] for row in rows)
    if len(roles) < 2:
        return ""
    roles = {speaker: chr(65 + n) for n, speaker in enumerate(roles)}

    def quote(row):
        return roles[row["speaker_id"]] + ": " + row["text"][:160].rstrip("。")

    lines = []
    for row in rows:
        text = "[your line]" if row["id"] == record["id"] else row["text"][:160]
        lines.append(f"{roles[row['speaker_id']]}: {text}")
    lines.append(f"{roles[record['speaker_id']]} is speaking now.")
    earlier = [quote(r) for r in conversation[max(0, i - 8):i] if r["speaker_id"] == record["speaker_id"]]
    if earlier:
        lines.append("Earlier lines by this speaker: " + " / ".join(earlier[-3:]))
    if i:
        lines.append("Immediately before: " + quote(conversation[i - 1]))
    if i + 1 < len(conversation):
        lines.append("Next: " + quote(conversation[i + 1]))
    return "\n".join(lines)


def timed_translation_prompt(record, conversation, source_language, target_language, scene=None):
    """Translate a whole speaker turn at approximately the original natural pace."""
    timing = _natural_timing(record, target_language)
    notes = line_notes(scene, record, conversation)
    if clauses := anchored_source_clauses(record):
        context = dialogue_context(record, conversation)
        return notes + anchored_translation_prompt(record, context, source_language, target_language, clauses)
    units = timing["approximate_spoken_units"]
    pace = (f"The pacing estimate is about {units} {_spoken_unit(target_language)}." if units else
            "Use a natural short line within the measured range. Do not drop the verb or intent to save a word.")
    introduction = (
        f"The original line lasts {timing['source_duration_seconds']:.2f} seconds. "
        f"Aim for natural speech near {timing['natural_speech_target_seconds']:.2f} seconds, with an "
        f"acceptable measured range of {timing['natural_duration_min_seconds']:.2f} to "
        f"{timing['natural_duration_max_seconds']:.2f} seconds. "
        f"The usable placement window is {timing['available_seconds']:.2f} seconds. "
        f"{pace}\n"
        f"{clause_timing_hint(record)}"
        f"Translate the source line from {language_name(source_language)} into idiomatic spoken "
        f"{language_name(target_language)}. Keep the speaker's intent, tone, facts, numbers, "
        "negations, questions, and deliberate repetitions. Spell numbers as they are spoken. "
        "Preserve useful detail and natural phrasing. Shorten filler or literal wording only when "
        "the line would run long. Use an idiomatic brief equivalent for a short reaction. "
        f"{SPOKEN_FLOW} "
        "Keep the essential meaning when the timing estimate is tight.\n\n"
    )
    short = text_units(record["text"], source_language) <= 6
    intent = (scene or {}).get("turns", {}).get(record["id"], {}).get("intent")
    if intent in ("retort", "teasing", "unfinished") and timing["source_duration_seconds"] <= 2:
        short = True
    turns = ""
    is_reply = conversation and conversation[0]["id"] != record["id"]
    if (short or is_reply) and record.get("source_asr_text") in (None, "", record["text"]):
        turns = turn_context(record, conversation)
    if turns and short:
        tone = (
            "People often use a short rhetorical question to object to someone meddling. Use a sharp, idiomatic retort "
            "when a character is being teased. Keep a sincere question literal. A reproach should sound pointed, "
            "not like a neutral observation. Preserve sarcasm without inventing a motive.\n"
            if intent in ("reproach", "teasing", "retort") else
            "For ordinary statements and refusals, translate what the speaker actually says, including the main verb. "
            "Do not turn a statement into a question because it trails off. Keep a sincere question literal. "
            "Use a pointed rhetorical question if the speaker is pushing back against teasing or prying.\n"
        )
        return (
            f"{introduction}Conversation:\n{turns}\n{notes}\n"
            "Dialogue is transcribed by ear. Periods are unreliable. When a different speaker interjects, a fragment "
            "may trail off mid-sentence. Do not complete it or guess its missing object. Mark a cut-off with an ellipsis. "
            f"{tone}"
            f"Current speaker: {record['text'].rstrip('。')}\n"
            f"Return only the spoken {language_name(target_language)} translation of the current speaker’s line."
        )
    hint = ""
    if turns:
        hint = ("Identify what each speaker is replying to. Keep the distinction between similar events "
                "and preserve which event each date refers to. Leave the subject implicit if its identity is unclear.")
    elif conversation and all(row["speaker_id"] == record["speaker_id"] for row in conversation):
        if intent == "address":
            hint = ("For a sales pitch, address the customers as an audience. "
                    "Use a friendly greeting without family terms. Preserve inclusive prices and quantities.")
        else:
            hint = ("Keep inclusive price and quantity thresholds inclusive. Use a natural form of "
                    "address for a presenter speaking to an audience.")
    context = turns or dialogue_context(record, conversation)
    return (
        f"{introduction}Dialogue context (do not translate):\n{context}\n{notes}\n"
        f"Source line:\n{record['text']}\n\n"
        f"{translation_output_hint(target_language)}"
        + ("\n" + hint if hint else "")
        + ("\nMake the rebuke audible. Preserve the speaker's irony instead of just naming what happened."
           if intent == "reproach" else "")
    )


def duration_shortening_budget(record, attempts, target_language):
    previous = next((item for item in reversed(attempts) if item["takes_seconds"]), None)
    if previous is None:
        return None
    _, upper = natural_duration_bounds(record)
    measured = min(previous["takes_seconds"])
    if measured <= upper:
        return None
    units = text_units(previous["text"], target_language)
    return max(1, min(units - 1, math.floor(units * upper / measured)))


def retry_translation_prompt(record, conversation, source_language, target_language, attempts, scene=None):
    """Show the LLM the source timing and measured speech for all tried translations."""
    context = dialogue_context(record, conversation)
    notes = line_notes(scene, record, conversation)
    original = record["end"] - record["start"]
    lower, upper = natural_duration_bounds(record)
    measures = [
        {"text": attempt["text"], "measured_seconds": [round(seconds, 3) for seconds in attempt["takes_seconds"]]}
        for attempt in attempts
    ]
    budget = duration_shortening_budget(record, attempts, target_language)
    shortening = ""
    if budget is not None:
        shortening = (
            f"The previous speech is too long. Shorten the spoken translation to at most {budget} "
            f"{_spoken_unit(target_language)} in total. Prefer concise idiomatic wording. "
            "Keep all essential facts, names, numbers, negation, and meaningful repetitions. "
            "Do not omit meaning merely to satisfy the length budget. "
        )
    if clauses := anchored_source_clauses(record):
        feedback = (
            shortening + f"Measured takes: {json.dumps(measures, ensure_ascii=False)}. Aim for {lower:.2f} "
            f"to {upper:.2f} seconds. Rephrase for that duration while keeping the same facts and pauses.\n"
        )
        return notes + anchored_translation_prompt(record, context, source_language, target_language, clauses, feedback)
    if record.get("source_asr_text") in (None, "", record["text"]):
        context = turn_context(record, conversation) or context
    previous = measures[-1]["measured_seconds"]
    intent = (scene or {}).get("turns", {}).get(record["id"], {}).get("intent")
    comeback = ""
    if budget and intent in ("retort", "reproach", "teasing") and available_seconds(record) <= 2:
        i = next((i for i, r in enumerate(conversation) if r["id"] == record["id"]), None)
        if i and conversation[i - 1]["speaker_id"] != record["speaker_id"]:
            if any((record.get(key) or "").rstrip().endswith(("?", "？", "؟")) for key in ("text", "target_text")):
                comeback = ("保持原文的反问和讽刺语气。用目标语言的日常口语回击对方的调侃，"
                            "不要逐字直译，不要复述上文。只输出一句简短的反问句。\n")
            elif (conversation[i - 1].get("target_text") or "").rstrip().endswith(("...", "…", "—")):
                comeback = "保留接话的语气。反问要简短，明确的拒绝或陈述要保留原意和句式。\n"
    last_try = ""
    if budget and attempts[-1].get("reused_version"):
        last_try = ("The last rewrite did not shorten the take. Use a different construction. "
                    "Remove redundant wording and use contractions where idiomatic. "
                    f"Count before answering: at most {budget} {_spoken_unit(target_language)}.\n")
    guidance = (
        "Use a shorter idiomatic expression if the measured takes ran long. If they were too short, "
        "restore useful detail from the current source or use a fuller natural expression. "
        "Translate the original source afresh. Previous versions are timing measurements, not "
        "additional source material: correct their omissions and added content. "
        "Keep the intent, tone, numbers, questions, negation, and other essential facts. "
        "Do not add facts or filler. For very brief reactions, keep the wording idiomatic and brief."
    )
    return (
        f"{notes}"
        f"Translate this {language_name(source_language)} line again into spoken {language_name(target_language)}.\n"
        f"Original duration: {original:.3f} seconds. "
        f"Target natural speech: {lower:.3f} to {upper:.3f} seconds. "
        f"Usable placement window: {available_seconds(record):.3f} seconds.\n"
        f"The last version's measured takes in seconds were {previous}.\n"
        f"{shortening}{guidance} {SPOKEN_FLOW} Try different wording from the previous versions.\n"
        f"{clause_timing_hint(record)}\n"
        f"Dialogue context (do not translate):\n{context}\n\n"
        f"Previous drafts and timing measurements (may contain translation errors):\n{json.dumps(measures, ensure_ascii=False)}\n\n"
        f"Source line:\n{record['text']}\n\n"
        f"{translation_output_hint(target_language)}\n"
        "Start over from the source words above. Remove content belonging to neighboring lines. "
        "End at the same thought boundary, including an unfinished clause. Keep the emotion of a short reply. "
        "A rhetorical question should still sound like one, even when shortened.\n"
        f"{comeback}{last_try}"
    )
