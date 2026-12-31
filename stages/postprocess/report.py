"""汇总实际音频替换和口型结果，不要求人工验收才能结束。"""

import json
from pathlib import Path

from stages.postprocess.subtitles import write_subtitles


def read(path):
    return json.loads(path.read_text())


def report(run):
    state = read(run / "run.json")
    settings = state["request"]["config"]
    mix = read(run / "audio/audio_mix.json")["metadata"]
    audio_only = settings.get("output_type") == "audio"
    rendered_jobs = [] if audio_only else read(run / "render/render_manifest.json")["jobs"]
    lip_results = {}
    for job in rendered_jobs:
        for item in job.get("utterance_ids", [job["utterance_id"]]):
            lip_results.setdefault(item, []).append(job["status"])
    video_reasons = {item: job.get("reason", "") for job in rendered_jobs if job["status"] != "complete"
                     for item in job.get("utterance_ids", [job["utterance_id"]])}
    checked = Path(state.get("selected_dialogue_path", run / "speech/dialogue.json"))
    rows = []
    dialogue = read(checked)
    accepted = set(mix["accepted_replacement_ids"])
    preserved = set(mix.get("preserved_target_language_ids", ()))
    rejected = {row["id"]: row["reason"] for row in mix["skipped_replacements"]}
    cues = []
    for row in dialogue["utterances"]:
        translated = row["id"] in accepted
        already_target = row["id"] in preserved
        human = row.get("human_speech", True)
        audio = "preserve_original"
        if translated:
            audio = "translated"
        elif already_target:
            audio = "preserved_target_language"
        statuses = lip_results.get(row["id"], [])
        video = "preserve_original"
        if translated and statuses:
            if all(status == "complete" for status in statuses):
                video = "lip_edited"
            elif "complete" in statuses:
                video = "partially_lip_edited"
        rows.append({"id": row["id"], "source_text": row["text"],
                     "target_text": row["text"] if already_target else row.get("target_text", ""),
                     "human_speech": human, "translatable_speech": human and row.get("requires_translation") is not False,
                     "audio": audio,
                     "video": video,
                     "video_reason": video_reasons.get(row["id"], ""),
                     "reason": "" if translated else rejected.get(row["id"], row.get("reason", "not_accepted"))})
        if translated or already_target:
            interval = row if translated else row.get("source_interval") or row
            words = row.get("target_words", []) if translated else row.get("words", [])
            cues.append((interval.get("start"), interval.get("end"), rows[-1]["target_text"], words))
            if translated:
                rows[-1]["target_word_alignment"] = row.get("target_word_alignment", {"status": "unavailable"})
        if row.get("source_parts"):
            rows[-1]["source_utterance_ids"] = [part["id"] for part in row["source_parts"]]
        for key in ("source_language", "source_interval", "speaker_id", "max_tempo", "preferred_max_tempo",
                    "time_compression", "translation_review", "raw_source_interval", "source_timing_verification",
                    "timing_fallback", "silence_padding_seconds", "duration_attempts", "selected_version", "selected_take"):
            if key in row:
                rows[-1][key] = row[key]
    external = dialogue.get("subtitle_cues", dialogue.get("seed_cues"))  # Older saved timelines.
    if external is not None:
        cues = [(c["start"], c["end"], c["text"], []) for c in external]
    subtitle_track = write_subtitles(run / "translated.srt", cues)
    delivered = {"translated", "preserved_target_language"}
    (run / "source.txt").write_text("\n".join(f"{row['id']}: {row['source_text']}" for row in rows) + "\n")
    (run / "translated.txt").write_text("\n".join(
        f"{row['id']}: {row['target_text'] if row['audio'] in delivered else '[original audio preserved]'}"
        for row in rows) + "\n")
    source_language = dialogue.get("source_language", settings["source_language"])
    source_languages = sorted({row.get("source_language") or source_language for row in rows if row["human_speech"]})
    result = {"status": "complete", "subtitle_track": subtitle_track, "automatic": True, "human_review_required": dialogue.get("human_review_required", False),
              "source_language": source_language, "source_languages": source_languages,
              "target_language": settings["target_language"],
              "profile": "modern",
              "duration_mode": settings.get("duration_mode", "fixed"),
              "utterances": rows,
              "translated": sum(row["audio"] == "translated" for row in rows),
              "preserved_original": sum(row["audio"] != "translated" for row in rows),
              "preserved_target_language": sum(row["audio"] == "preserved_target_language" for row in rows),
              "lip_edited": sum(row["video"] == "lip_edited" for row in rows),
              "partial_lip_edited": sum(row["video"] == "partially_lip_edited" for row in rows),
              "audio_only": sum(row["audio"] == "translated" and row["video"] == "preserve_original" for row in rows),
              "audio_policy": mix.get("source_background_method", "external_target_audio"),
              "limitations": ["Speech recognition, translation and separation are model estimates.",
                              "Non-speech mixed with dialogue may be affected by separation errors."]}
    audit = mix.get("source_separation", {}).get("residual_audit")
    if audit is not None:
        result["background_audit"] = {
            "policy": audit["policy"], "checked_regions": len(audit["regions"]),
            "matches_before": sum(row["before"]["confirmed"] for row in audit["regions"]),
            "remaining_matches": audit["remaining_matches"], "inconclusive_regions": audit["inconclusive_regions"]}
        result["human_review_required"] |= bool(audit["remaining_matches"] or audit["inconclusive_regions"])
    if "translation_review" in dialogue:
        result["translation_review"] = dialogue["translation_review"]
    if "timing_fit" in dialogue:
        result["timing_fit"] = dialogue["timing_fit"]
    if "timings" in dialogue:
        result["speech_timings"] = dialogue["timings"]
    result["content_verification"] = "disabled"
    result["limitations"].append("The report records translation and timing checks. It does not independently transcribe the generated soundtrack.")
    edited = result["lip_edited"] + result["partial_lip_edited"]
    if not result["translated"]:
        result["video_mode"] = "preserve_original"
    elif not edited:
        result["video_mode"] = "audio_only"
    elif result["partial_lip_edited"] or result["audio_only"]:
        result["video_mode"] = "partially_lip_edited"
    else:
        result["video_mode"] = "lip_edited"
    spoken = [row for row in rows if row["human_speech"]]
    if settings.get("merge_speaker_turns", False):
        result["speaker_turn_merging"] = {**settings["speaker_turn_merge_policy"],
            "source_utterances": sum(len(row.get("source_utterance_ids", [row["id"]])) for row in spoken),
            "translation_units": sum(row["translatable_speech"] for row in spoken)}
    result["audio_completeness"] = {"recognized_dialogue": len(spoken),
        "replaced_dialogue": sum(row["audio"] == "translated" for row in spoken),
        "preserved_target_language": sum(row["audio"] == "preserved_target_language" for row in spoken),
        "delivered_dialogue": sum(row["audio"] in delivered for row in spoken),
        "unreplaced_ids": [row["id"] for row in spoken if row["audio"] not in delivered],
        "scope": "recognized_dialogue_only_not_a_guarantee_of_zero_asr_omissions"}
    if audio_only:
        result["audio"] = str(run / "mixed.wav")
    else:
        result["video"] = str(run / "final.mp4")
    if dialogue.get("audio_policy") == "complete_dialogue":
        result["delivery_policy"] = "complete_dialogue"
        result["limitations"].append("Estimated background in translated regions may change non-speech sounds or retain faint speech.")
    for key in ("background_balance", "original_preservation_mode", "dialogue_level_match", "mix_gain"):
        if key in mix:
            result[key] = mix[key]
    if any(row.get("translation_review") == "disabled" for row in rows):
        result.update(translation_review="disabled", time_compression_policy="uncapped", max_tempo=None)
        result["limitations"][0] = "Translation is not independently semantically reviewed; synthesized speech is not checked by ASR."
        result["limitations"].append("Uncapped time compression can reduce speech naturalness and intelligibility.")
    temporary = run / "report.tmp"
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(run / "report.json")
    print(json.dumps({key: result[key] for key in
                      ("translated", "preserved_original", "preserved_target_language", "lip_edited",
                       "partial_lip_edited", "audio_only")}))


def run_stage(*, run_dir):
    return report(Path(run_dir).resolve())
