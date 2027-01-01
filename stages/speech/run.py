"""翻译原片对白，按说话人克隆音色，并在同一时间轴安排目标语言语音。"""

import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial
from dataclasses import asdict, dataclass, field
import json
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf
from runtime.utils import file_signature as signature, write_json
from runtime.clients import create_translator
from runtime.progress import publish
from runtime.execution import call_function

from stages.speakers.bind import words_text
from stages.speech.clause_timing import align_clauses, natural_pause_limit, source_clause_anchors, trim_unanchored_pauses
from stages.speech.model import create_speech_model, qwen_resume_request, synthesis_metadata_path
from stages.speech.subtitles import align_target_subtitles
from stages.speech.source_timing import MAX_VOICE_REFERENCE_SECONDS, refine_source_intervals
from stages.speech.review import review_translations
from stages.speech.timing import (MAX_TEMPO, NATURAL_DURATION_TOLERANCE, TIMING_POLICY, SourcePauses,
                                  available_seconds, natural_duration_bounds, placement, spoken_seconds, text_units)
from stages.speech.translation import (
    anchored_source_clauses,
    duration_shortening_budget,
    retry_translation_prompt,
    timed_translated_text,
    timed_translation_prompt,
    translation_system_prompt,
)
from stages.speech.utils import (atempo_filter, audio_signature, loudness_references, prepare_waveform, record_timing, save_record,
                                 summarize_timings, write_voice_reference)

TRANSLATION_VERSIONS = 3
TTS_TAKES_PER_VERSION = 3


@dataclass(frozen=True, kw_only=True)
class SpeechRequest:
    """Shared translation, synthesis, and timing settings for one source plan."""

    plan: str
    speech_source: str
    output_dir: str
    source_language: str
    target_language: str
    translation_url: str
    translation_model: str
    tts_model: str
    device: str = "cuda:0"
    seed: int = 42
    duration_mode: str = "fixed"
    translation_backend: str = "lightllm"
    translation_api_key_env: str = "LIGHTDUBBER_LLM_API_KEY"
    translation_options: dict = field(default_factory=dict)
    tts_backend: str = "qwen3tts"
    dubbing_adapter: str = ""
    tts_url: str = ""
    tts_api_key_env: str = "LIGHTDUBBER_TTS_API_KEY"
    tts_voice: str = "alloy"
    tts_python: str = sys.executable
    qwen_x_vector_only_mode: bool = True
    alignment_model: str = ""


def preserve(record, reason):
    return {**record, "status": "preserve_original", "reason": reason}


def speaking_windows(plan, waveform=None, rate=48000):
    """Allow bounded neighboring pauses; picture cuts are handled by lip planning."""
    pauses = SourcePauses(waveform, rate) if waveform is not None else None
    duration, fps = plan["frames"] / plan["fps"], plan["fps"]
    records = []
    for record in plan["utterances"]:
        if record["end"] > duration:
            if record["end"] > duration + 1 / fps:
                raise ValueError(f"Source utterance exceeds the video by more than one frame: {record['id']}")
            record = {**record, "end": duration,
                      "raw_source_interval": {"start": record["start"], "end": record["end"]},
                      "source_timing_adjustment": {"method": "clamp_end_within_one_frame",
                                                   "seconds": record["end"] - duration,
                                                   "frame_seconds": 1 / fps, "video_duration": duration}}
        if not 0 <= record["start"] < record["end"] <= duration:
            raise ValueError(f"Invalid source utterance on the video timeline: {record['id']}")
        records.append(record)
    if waveform is not None:
        records = refine_source_intervals({**plan, "utterances": records}, waveform, rate)
    records.sort(key=lambda item: (item["start"], item["end"]))
    result = []
    for index, record in enumerate(records):
        reason = None
        if not record.get("human_speech", True):
            reason = "not_confirmed_human_speech"
        elif record["speaker_id"] is None or len(record["speaker_ids"]) != 1:
            reason = "unseparated_speech"
        elif any(other["id"] != record["id"] and
                 min(other["end"], record["end"]) - max(other["start"], record["start"]) > 1 / fps
                 for other in records):
            reason = "overlapping_speech"
        left = max(0., record["start"] - .35)
        right = min(duration, record["end"] + .65)
        if index:
            left = max(left, min(record["start"], (records[index - 1]["end"] + record["start"]) / 2))
        if index + 1 < len(records):
            right = min(right, max(record["end"], (record["end"] + records[index + 1]["start"]) / 2))
        if pauses is not None:
            left = pauses.bound(record["start"], left)
            right = pauses.bound(record["end"], right)
        timing_adjustment = record.get("source_timing_adjustment", {})
        words = record.get("words", ())
        # A collapsed opening phrase was independently bracketed in the audio.
        # Its conservative leading margin already includes room before speech.
        verified_opening = index == 0 and words and words[0].get("alignment_method") == "verified_phrase_asr"
        if verified_opening or "opening_event_end" in timing_adjustment:
            left = record["start"]
        original_end = record.get("raw_source_interval", record)["end"]
        quiet_cut = None
        if timing_adjustment.get("end_shift_seconds", 0) < 0:
            quiet_cut = next((shot["end_frame"] / fps for shot in plan.get("shots", ())
                              if record["end"] <= shot["end_frame"] / fps < original_end), None)
            if quiet_cut is not None:
                right = min(right, quiet_cut)
        item = {**record, "window_start": left, "window_end": right, "tts_seed_index": index,
                "human_speech": record.get("human_speech", True), "status": "pending", "reason": None}
        if quiet_cut is not None:
            item["quiet_cut_end"] = quiet_cut
        if item["human_speech"]:
            if waveform is not None and reason is None and item.get("requires_translation", True):
                anchors = source_clause_anchors(item, waveform, rate)
                if anchors:
                    item["clause_anchors"] = anchors
                elif item["end"] - item["start"] >= 1.:
                    item["natural_pause_limit"] = natural_pause_limit(item, waveform, rate)
            item.update(source_speaker_id=record["speaker_id"], source_speaker_ids=list(record["speaker_ids"]),
                        audio_only=record["person_id"] is None or reason in ("overlapping_speech", "unseparated_speech"))
            if reason in ("overlapping_speech", "unseparated_speech"):
                item.update(window_start=record["start"], window_end=record["end"])
            if item["speaker_id"] is None or len(item["speaker_ids"]) != 1:
                speaker = f"audio_only_{record['id']}"
                item.update(speaker_id=speaker, speaker_ids=[speaker])
            reason = None if item.get("requires_translation", True) else "source_already_in_target_language"
        result.append(preserve(item, reason) if reason else item)
    return result


def _voice_reference_aliases(records, speaker_bindings):
    """Share voice references, not face locations, across unambiguous namespaces."""
    if not speaker_bindings:
        return {}
    # Inspect original parts before reference extraction applies the merged
    # record's final visual binding. Otherwise a conflicting part can disappear.
    parts = [{**record, **part, "status": record["status"]}
             for record in records for part in record.get("source_parts", [record])]
    acoustic_ids = []
    for part in parts:
        speakers = part.get("acoustic_speaker_ids")
        if speakers is None:
            speaker = part.get("acoustic_speaker_id")
            speakers = [speaker] if speaker else []
        acoustic_ids.append(set(speakers))
    blocked, people, trusted = set(), {}, {}
    for index, part in enumerate(parts):
        speakers = acoustic_ids[index]
        overlaps = any(index != other_index and
                       min(part["end"], other["end"]) > max(part["start"], other["start"])
                       for other_index, other in enumerate(parts))
        if (len(speakers) != 1 or len(part.get("speaker_ids", [])) != 1 or
                len(part.get("source_speaker_ids", part.get("speaker_ids", []))) != 1 or
                not part.get("human_speech", True) or overlaps):
            blocked.update(speakers)
            continue
        speaker = next(iter(speakers))
        person = part.get("person_id")
        if person is not None:
            people.setdefault(speaker, set()).add(person)
            if (part.get("speaker_identity_source") == "bound_visual_person" and
                    part.get("speaker_id") == f"visual__{person}" and
                    part.get("assignment_source") in ("word_local_visual_evidence", "consistent_word_visual_evidence") and
                    part["status"] != "preserve_original"):
                trusted.setdefault(speaker, set()).add(person)
    aliases = {}
    for speaker in dict.fromkeys(record["speaker_id"] for record in records):
        if speaker in blocked or len(people.get(speaker, ())) != 1:
            continue
        person = next(iter(people[speaker]))
        binding = speaker_bindings.get(speaker, {})
        if (trusted.get(speaker) != {person} or binding.get("status") != "bound" or
                binding.get("person_id") != person):
            continue
        recipients = [record for record in records if record["speaker_id"] == speaker]
        if not recipients or any(
                record.get("person_id") is not None or record["status"] == "preserve_original" or
                not record.get("human_speech", True) or record.get("speaker_ids") != [speaker] or
                record.get("acoustic_speaker_id") != speaker or
                record.get("acoustic_speaker_ids", [speaker]) != [speaker]
                for record in recipients):
            continue
        aliases[speaker] = {"speaker_id": f"visual__{person}", "person_id": person,
                            "acoustic_speaker_id": speaker,
                            "policy": "unique_nonoverlapping_acoustic_visual_voice_v1"}
    return aliases


def _clip_voice_reference(record, *, cloud_clone, target_seconds):
    start = record["start"]
    limit = start + MAX_VOICE_REFERENCE_SECONDS
    if record["end"] <= limit:
        return record
    if not cloud_clone:
        return {**record, "end": limit}

    # A length-limited reference needs a transcript of exactly the retained audio.
    words = record.get("words") or []
    if not words or record.get("untimed_words"):
        return None
    if any(word.get("start") is None or word.get("end") is None
           or not start <= word["start"] < word["end"] <= record["end"]
           or word.get("alignment_method") == "diarization_estimate" for word in words):
        return None
    if any(left["start"] > right["start"] or left["end"] > right["end"]
           for left, right in zip(words, words[1:])):
        return None

    transcript = record["text"].strip()
    preserves_spacing = "".join(word["text"] for word in words).strip() == transcript
    if not preserves_spacing and words_text(words) != transcript:
        return None

    for index in range(len(words) - 1, -1, -1):
        end = words[index]["end"]
        if end < start + target_seconds:
            break
        if end <= limit and (index + 1 == len(words) or end <= words[index + 1]["start"]):
            retained = words[:index + 1]
            text = "".join(word["text"] for word in retained).strip() if preserves_spacing else words_text(retained)
            return {**record, "end": end, "text": text}
    return None


def voice_references(records, waveform, rate, output, speaker_bindings=None, *, cloud_clone=False):
    references = {}
    target_seconds = 5 if cloud_clone else 3
    aliases = _voice_reference_aliases(records, speaker_bindings)
    parts = []
    for record in records:
        source_parts = record.get("source_parts", ())
        reference_interval = record.get("voice_reference_interval")
        if reference_interval:
            parts.append({**record, **reference_interval})
            continue
        if len(source_parts) < 2:
            parts.append(record)
            continue
        for part in source_parts:
            # Retain unresolved portions for overlap checks. Only use original
            # parts attributed to the same speaker as voice-cloning references.
            source = {**record, **part}
            source["status"] = record["status"] if source["speaker_id"] == record["speaker_id"] else "preserve_original"
            source["source_speaker_ids"] = part.get("source_speaker_ids", source["speaker_ids"])
            parts.append(source)
    records = parts
    eligible = [record for record in records
                if record["status"] != "preserve_original" or record.get("requires_translation") is False]
    for number, speaker in enumerate(dict.fromkeys(record["speaker_id"] for record in eligible)):
        sources = [record for record in eligible if record["speaker_id"] == speaker]
        manually_bound = any(record.get("assignment_source") in ("human_edit", "human_face_edit")
                             for record in sources)
        if any(record.get("speaker_identity_source") == "manual_voice" for record in sources):
            # A selected voice can come from a different face. Its original
            # utterances are the donors; the redubbed line is the recipient.
            original = [record for record in sources if record.get("speaker_identity_source") != "manual_voice"]
            sources = original or sources
            manually_bound = True
        if manually_bound and speaker and speaker.startswith("visual__"):
            sources = [record for record in sources if record["person_id"] == speaker.removeprefix("visual__")]
        if len({record["person_id"] for record in sources}) > 1:
            continue
        candidates = [record for record in sources if record["end"] > record["start"]
                      and len(record.get("source_speaker_ids", record["speaker_ids"])) <= 1
                      and not any(other["speaker_id"] != speaker and
                                  min(record["end"], other["end"]) > max(record["start"], other["start"])
                                  for other in records)]
        candidates = [_clip_voice_reference(record, cloud_clone=cloud_clone, target_seconds=target_seconds)
                      for record in candidates]
        if cloud_clone:
            candidates = [record for record in candidates if record is not None and record["text"].strip()]
        language = None
        if cloud_clone and candidates:
            language_seconds = {}
            for record in candidates:
                label = record.get("source_language")
                language_seconds[label] = language_seconds.get(label, 0.) + record["end"] - record["start"]
            language = max(language_seconds, key=language_seconds.get)
            candidates = [record for record in candidates if record.get("source_language") == language]
        selected, seconds = [], 0.0
        for record in sorted(candidates, key=lambda item: item["end"] - item["start"], reverse=True):
            length = record["end"] - record["start"]
            if seconds + length <= MAX_VOICE_REFERENCE_SECONDS + .5 / rate:
                selected.append(record)
                seconds += length
            if seconds >= target_seconds:
                break
        if not selected:
            continue
        selected.sort(key=lambda item: item["start"])
        audio = np.concatenate([waveform[round(record["start"] * rate):round(record["end"] * rate)]
                                for record in selected])
        if not audio.size or not np.isfinite(audio).all() or np.max(np.abs(audio)) < 1e-5:
            continue
        reference_rms = float(np.sqrt(np.mean(audio ** 2)))
        real_seconds = len(audio) / rate
        if len(audio) < rate:
            audio = np.pad(audio, (0, rate - len(audio)))
        path = output / f"voice_{number:02d}.wav"
        write_voice_reference(path, audio, rate)
        text = " ".join(record["text"] for record in selected)
        references[speaker] = {"path": str(path), "text": text, "duration": len(audio) / rate,
                               "source_intervals": [{"id": record["id"], "start": record["start"], "end": record["end"]}
                                                    for record in selected],
                               "clone_mode": "in_context" if seconds >= 3 else "speaker_embedding_only"}
        if language:
            references[speaker]["language"] = language
        references[speaker].update(rms=reference_rms, voice_origin="same_speaker_source_speech",
                                   reference_speaker_id=speaker, real_speech_seconds=real_seconds,
                                   padded_seconds=len(audio) / rate - real_seconds)
    for speaker, identity in aliases.items():
        reference = references.get(identity["speaker_id"])
        if (reference is not None and reference.get("voice_origin") == "same_speaker_source_speech" and
                reference.get("reference_speaker_id") == identity["speaker_id"]):
            # Keep unresolved visual rows untouched, and do not add their audio
            # to the clean visual reference. Reuse only the proven donor stem.
            references[speaker] = {**reference, "reference_identity": identity}
    if not cloud_clone and references:
        donor = max((key for key in references if "reference_identity" not in references[key]),
                    key=lambda key: references[key]["real_speech_seconds"])
        for speaker in dict.fromkeys(record["speaker_id"] for record in eligible):
            if speaker not in references:
                references[speaker] = {**references[donor], "voice_origin": "same_video_other_speaker_non_cloned",
                                       "reference_speaker_id": donor}
    return references


def require_complete_dialogue(records, output, stage, allow_pending=False):
    missing = [{"id": row["id"], "text": row["text"], "reason": row.get("reason", "untranslated_dialogue")}
               for row in records if row.get("human_speech", True) and row.get("requires_translation", True)
               and row["status"] != "translated"
               and not (allow_pending and row["status"] == "pending")]
    if missing:
        write_json(output / "incomplete.json", {"status": "incomplete", "audio_policy": "complete_dialogue",
                                                "stage": stage, "missing_dialogue": missing})
        raise RuntimeError(f"Incomplete translated dialogue at {stage}: {', '.join(row['id'] for row in missing)}")


def ask_translator(translator, prompt, output, system):
    started = time.perf_counter()
    try:
        return translator(prompt, system=system)
    finally:
        if output is not None:
            record_timing(output, "translation", time.perf_counter() - started, 1)



def parse_translation(record, response, output):
    try:
        return timed_translated_text(record, response)
    except ValueError as error:
        diagnostic = {"id": record["id"], "source_text": record["text"],
                      "source_clauses": anchored_source_clauses(record),
                      "clause_anchors": record.get("clause_anchors", []),
                      "raw_response": response, "error": str(error)}
        if output is not None:
            write_json(Path(output) / f"translation_error_{record['id']}.json", diagnostic)
        print(f"Translation format error for {record['id']}: {error}; response={response!r}", flush=True)
        raise


def translate_one(record, *, conversation, config, output):
    translator = create_translator(config)
    try:
        language = record.get("source_language") or config.source_language
        prompt = timed_translation_prompt(record, conversation, language, config.target_language)
        response = ask_translator(translator, prompt, output, translation_system_prompt(config.target_language, record))
        text, clauses = parse_translation(record, response, output)
        item = {**record, "target_text": text, "raw_model_text": response,
                "translation_history": [{"round": 0, "source_text": record["text"], "text": text,
                                         "review": "initial_translation", "available_seconds": available_seconds(record)}],
                "translation_source": config.translation_model, "translation_attempt": 0,
                "translation_ready": True, "translation_review": "initial_translation",
                "time_compression_policy": TIMING_POLICY}
        if clauses:
            item["target_clauses"] = clauses
        save_record(output, item)
        return item
    finally:
        translator.close()


def parallel_translation(function, records, output, workers=4, *, version=1):
    """Bound outstanding requests and preserve dialogue order."""
    started = time.perf_counter()
    try:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="translation") as executor:
            step = "translation" if version == 1 else "rewrite"
            publish(step, 0, len(records), attempt=version if version > 1 else None)
            pending = {executor.submit(function, row): i for i, row in enumerate(records)}
            result = [None] * len(records)
            for count, future in enumerate(as_completed(pending), 1):
                result[pending[future]] = future.result()
                publish(step, count, len(records), attempt=version if version > 1 else None)
            return result
    finally:
        if output is not None:
            record_timing(output, "translation_wall", time.perf_counter() - started, len(records))


def translate(records, conversation, config, output):
    return parallel_translation(partial(translate_one, conversation=conversation, config=config, output=output), records, output)



def prepared_tts(record, reference, path):
    audio, rate = sf.read(path, dtype="float32", always_2d=True)
    if audio.shape[1] != 1:
        raise ValueError("invalid_tts_audio")
    item = {**record, "tts_generated_path": str(path)}
    audio, details = prepare_waveform(audio[:, 0], rate, reference["rms"])
    if (limit := record.get("natural_pause_limit")) is not None:
        target = round((record["end"] - record["start"]) * rate)
        audio, trimmed = trim_unanchored_pauses(audio, rate, target, retain_seconds=limit, allow_partial=True)
        if trimmed:
            details["trimmed_internal_pause_seconds"] = trimmed / rate
    prepared = path.with_name(path.stem + "_prepared.wav")
    temporary = prepared.with_suffix(".tmp.wav")
    sf.write(temporary, audio, rate, subtype="FLOAT")
    temporary.replace(prepared)
    item.update(tts_preparation=details)
    path = prepared
    if not audio.size or not np.isfinite(audio).all() or np.max(np.abs(audio)) < 1e-5:
        raise ValueError("invalid_tts_audio")
    duration = len(audio) / rate
    item.update(tts_raw_path=str(path), tts_sample_rate=rate, tts_duration=duration,
                tts_natural_duration=duration, tts_natural_path=str(path), tts_signature=signature(path))
    return item


def synthesis_settings(record, reference, config, backend, seed, index):
    settings = {"model": backend.identity, "text": record["target_text"],
                "language": config.target_language, "speaker_id": record["speaker_id"],
                "base_seed": config.seed + record.get("tts_seed_index", index), "seed": seed,
                "reference": audio_signature(reference["path"]) if reference.get("path") else None,
                "reference_text": reference.get("text", ""),
                "reference_rms": reference["rms"]}
    if config.tts_backend == "qwen3tts":
        # A generous 3x window leaves room for naturally slow delivery; even very
        # short lines receive ten seconds before a missing EOS is treated as failure.
        settings["max_generation_seconds"] = max(10., 3 * available_seconds(record))
    if config.tts_backend == "lightx2v":
        settings["reference_language"] = reference.get("language") or config.source_language
    return settings


def reusable_tts(record, settings):
    """Keep the previous sample for identical conditioning; a changed root seed invalidates it."""
    if record.get("tts_cache_settings") != settings:
        return False
    path = Path(record["tts_raw_path"])
    return path.is_file() and record["tts_signature"] == signature(path)


def synthesize(records, references, config, output, attempt=0, *, voice_clone_cache_dir=None):
    if not records:
        return []
    backend = create_speech_model(config)
    rows, pending, results = [], [], {}
    for index, record in enumerate(records):
        reference = references[record["speaker_id"]]
        existing_settings = record.get("tts_cache_settings")
        matching_conditioning = False
        if existing_settings:
            started = time.perf_counter()
            settings = synthesis_settings(record, reference, config, backend, record["tts_seed"], index)
            matching_conditioning = settings == existing_settings
            if reusable_tts(record, settings):
                item = {**record, "tts_reused": True}
                save_record(output, item)
                record_timing(output, "tts_cache", time.perf_counter() - started, 1)
                results[item["id"]] = item
                print(f"TTS cache {item['id']}: {item['tts_duration']:.3f}s", flush=True)
                continue
        current_attempt = max(attempt, record.get("tts_attempt", 0), record.get("translation_attempt", 0))
        if matching_conditioning:
            seed = record["tts_seed"]
        else:
            seed = (config.seed + record.get("tts_seed_index", index) + current_attempt * 1000
                    + record.get("tts_sample_offset", 0))
            settings = synthesis_settings(record, reference, config, backend, seed, index)
        digest = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()[:20]
        path = output / f"tts_{record['id']}_{digest}.wav"
        rows.append({"path": str(path), "text": record["target_text"], "reference": reference.get("path"),
                     "reference_text": reference.get("text", ""), "seed": seed,
                     "x_vector_only_mode": config.qwen_x_vector_only_mode})
        if config.tts_backend == "qwen3tts":
            rows[-1]["reference_signature"] = settings["reference"]
        for name in ("reference_language", "max_generation_seconds"):
            if name in settings:
                rows[-1][name] = settings[name]
        fresh = {key: value for key, value in record.items() if not key.startswith("tts_") or key == "tts_seed_index"}
        pending.append({**fresh, "tts_seed": seed, "tts_attempt": current_attempt,
                        "tts_backend": config.tts_backend, "tts_model": backend.name,
                        "tts_reference_mode": backend.reference_mode,
                        "reference_speaker_id": reference.get("reference_speaker_id", record["speaker_id"])
                        if reference.get("path") else None,
                        "tts_voice": reference.get("voice"),
                        "tts_cache_settings": settings, "tts_reused": False})
    if rows:
        request = output / f"tts_request_{attempt}.json"
        batch = {"model": backend.name, "device": config.device,
                 "language": config.target_language, "rows": rows}
        if config.tts_backend == "lightx2v":
            batch.update(source_language=config.source_language,
                         voice_clone_cache_dir=str(voice_clone_cache_dir or output / "voice_clones"))
        elif config.tts_backend == "qwen3tts":
            batch = qwen_resume_request(request, batch)
        write_json(request, batch)
        missing = sum(not Path(row["path"]).is_file() for row in rows)
        if missing:
            started = time.perf_counter()
            try:
                backend.generate(request)
            finally:
                record_timing(output, "tts", time.perf_counter() - started, missing)
        for item, row in zip(pending, rows):
            metadata_path = synthesis_metadata_path(row["path"])
            if metadata_path.is_file():
                metadata = json.loads(metadata_path.read_text())
                if not metadata["valid"]:
                    item.update(tts_error=metadata["reason"], tts_generation=metadata)
                    save_record(output, item)
                    results[item["id"]] = item
                    print(f"TTS invalid {item['id']}: {metadata['reason']}", flush=True)
                    continue
            item = prepared_tts(item, references[item["speaker_id"]], Path(row["path"]))
            save_record(output, item)
            results[item["id"]] = item
            print(f"TTS {item['id']}: {item['tts_duration']:.3f}s", flush=True)
    return [results[record["id"]] for record in records]


def duration_fit_issue(row, tempo, reason="natural_speech_exceeds_window"):
    return {"id": row["id"], "text": row["text"], "target_text": row["target_text"],
            "reason": reason, "natural_seconds": row["tts_duration"], "available_seconds": available_seconds(row),
            "required_tempo": tempo, "preferred_max_tempo": MAX_TEMPO}


def duration_fit_error(failures, output):
    write_json(output / "incomplete.json", {"status": "incomplete", "audio_policy": "complete_dialogue",
                                            "stage": "duration_fit", "missing_dialogue": failures})
    ratios = ", ".join(f"{row['id']} ({row['required_tempo']:.2f}x)" for row in failures)
    raise RuntimeError(f"Dialogue could not be placed on the fixed timeline: {ratios}")


def required_tempo(record):
    return record["tts_duration"] / max(1 / 48000, available_seconds(record))


def align_record(record, output, *, allow_failure=False, trim_synthetic_tail=False):
    start, preferred = placement(record)
    limit_seconds = record["window_end"]
    force_speed = record.get("timing_fallback") == "speed_up"
    if force_speed:
        capacity = max(1 / 48000, available_seconds(record))
        tempo = max(1., record["tts_duration"] / capacity)
        safety = 1 + min(.25, .025 / capacity)
        tempos = (tempo, tempo * safety, tempo * safety ** 2)
    elif preferred > MAX_TEMPO:
        # Short clips can be rejected by the rounding guard even when the actual
        # atempo output fits. Measure at a few bounded speeds instead.
        minimum = min(required_tempo(record), MAX_TEMPO)
        tempos = (minimum, (minimum + MAX_TEMPO) / 2, MAX_TEMPO)
    else:
        tempos = (preferred, MAX_TEMPO)
    path = output / f"aligned_{record['id']}.wav"
    meta = path.with_suffix(".json")
    cached = json.loads(meta.read_text()) if meta.is_file() and path.is_file() else None
    temporary = path.with_suffix(".tmp.wav")
    source = signature(record["tts_raw_path"])
    attempts = [(tempo, False) for tempo in dict.fromkeys(tempos)]
    if (record.get("quiet_cut_end") is not None and not record.get("clause_anchors")
            and record["tts_duration"] > limit_seconds - record["start"]):
        attempts.insert(0, (1., True))
    pause_trimmed = 0
    try:
        for tempo, trim_pauses in attempts:
            attempt_start = record["start"] if trim_pauses else start
            settings = {"source": source, "start": attempt_start, "limit": limit_seconds, "tempo": tempo}
            audio_path = path
            if settings != cached or trim_pauses:
                audio_path = temporary
                command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", record["tts_raw_path"]]
                if tempo != 1:
                    command.extend(["-af", atempo_filter(tempo)])
                subprocess.run(command + ["-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le", str(temporary)], check=True)
            audio, rate = sf.read(audio_path, dtype="float32", always_2d=True)
            if not np.isfinite(audio).all():
                raise ValueError(f"Non-finite retimed speech: {record['id']}")
            first = round(attempt_start * rate)
            limit = max(first + 1, round(limit_seconds * rate))
            pause_trimmed = 0
            if trim_pauses:
                audio, pause_trimmed = trim_unanchored_pauses(audio, rate, limit - first)
                if not pause_trimmed:
                    continue
                sf.write(temporary, audio, rate, subtype="FLOAT")
                settings["trim_unanchored_pauses"] = True
            overflow = first + len(audio) - limit
            if trim_synthetic_tail and overflow > 0:
                padding = record.get("tts_preparation", {}).get("padded_trailing_seconds", 0.)
                if overflow <= int(padding * rate / tempo) and not np.any(audio[-overflow:]):
                    audio = audio[:-overflow]
                    sf.write(temporary, audio, rate, subtype="FLOAT")
                    audio_path = temporary
            if force_speed and not trim_pauses:
                first = max(round(record["window_start"] * rate),
                            min(round(record["start"] * rate), limit - len(audio)))
            last = first + len(audio)
            if audio.size and last <= limit:
                if audio_path == temporary:
                    temporary.replace(path)
                    write_json(meta, settings)
                break
        else:
            if not force_speed:
                if allow_failure:
                    return None
                fitted_seconds = len(audio) / rate
                estimated = MAX_TEMPO * fitted_seconds / max(1 / rate, record["window_end"] - start)
                issue = duration_fit_issue(record, estimated, "rendered_speech_exceeds_window")
                duration_fit_error([{**issue, "rendered_seconds_at_preferred_tempo": fitted_seconds}], output)
            # atempo can return no samples for very short slots at high rates.
            # Resample the complete take as a last resort instead of cutting speech.
            from scipy.signal import resample

            take, take_rate = sf.read(record["tts_raw_path"], dtype="float32")
            first = round(record["window_start"] * rate)
            sped_up = resample(take, limit - first).astype(np.float32)
            audio = np.repeat(sped_up[:, None], 2, axis=1)
            tempo = len(take) / take_rate * rate / len(audio)
            last = limit
            sf.write(temporary, audio, rate, subtype="FLOAT")
            temporary.replace(path)
            meta.unlink(missing_ok=True)
    finally:
        temporary.unlink(missing_ok=True)
    row = {**record, "status": "translated", "reason": None, "start": first / rate, "end": last / rate,
           "source_interval": {"start": record["start"], "end": record["end"]},
           "allowed_interval": {"start": record["window_start"], "end": record["window_end"]},
           "tts_aligned_path": str(path), "tempo_ratio": tempo,
           "borrowed_pause_seconds": max(0., record["start"] - first / rate) + max(0., last / rate - record["end"])}
    natural = record.get("tts_natural_duration", record["tts_duration"])
    if pause_trimmed:
        row.update(pause_trimmed_seconds=pause_trimmed / rate, timing_fallback="trim_pause")
    elif force_speed and tempo == 1.:
        row.pop("timing_fallback", None)
    if record.get("timing_fallback") == "pad_silence":
        row["silence_padding_seconds"] = max(0., record["end"] - last / rate)
    row.update(preferred_max_tempo=MAX_TEMPO, time_compression={"natural_seconds": natural,
               "native_duration_factor": record.get("tts_native_duration_factor", 1.),
               "native_speed": natural / record["tts_duration"], "post_speed": tempo,
               "total_speed": natural / record["tts_duration"] * tempo,
               "output_seconds": len(audio) / rate})
    return row, audio


def duration_distance(record):
    lower, upper = natural_duration_bounds(record)
    seconds = spoken_seconds(record)
    return max(lower - seconds, seconds - upper, 0.)


def retry_translation_one(row, *, attempts, conversation, config, output, version):
    checkpoint = output / "items" / f"{row['id']}.json"
    if checkpoint.is_file():
        return json.loads(checkpoint.read_text())
    translator = create_translator(config)
    try:
        language = row.get("source_language") or config.source_language
        prompt = retry_translation_prompt(row, conversation, language, config.target_language, attempts[row["id"]])
        response = ask_translator(translator, prompt, output, translation_system_prompt(config.target_language, row))
        text, clauses = parse_translation(row, response, output)
        budget = duration_shortening_budget(row, attempts[row["id"]], config.target_language)
        if budget is not None and text_units(text, config.target_language) > budget:
            # Keep the measured candidate when the rewrite misses its shortening
            # budget. fit_dialogue will reuse its audio instead of synthesizing it.
            return row
        history = [*row["translation_history"], {"round": version - 1, "source_text": row["text"],
                    "text": text, "review": "duration_rewrite", "available_seconds": available_seconds(row)}]
        proposal = {**row, "target_text": text, "raw_model_text": response, "translation_history": history,
                    "translation_attempt": version - 1, "translation_review": "duration_rewrite"}
        proposal.pop("target_clauses", None)
        if clauses:
            proposal["target_clauses"] = clauses
        save_record(output, proposal)
        return proposal
    finally:
        translator.close()


def retry_translations(records, attempts, conversation, config, output, version):
    function = partial(retry_translation_one, attempts=attempts, conversation=conversation,
                       config=config, output=output, version=version)
    return parallel_translation(function, records, output, version=version)


def fit_dialogue(records, references, config, output, *, tts_takes=TTS_TAKES_PER_VERSION,
                 translation_versions=TRANSLATION_VERSIONS, voice_clone_cache_dir=None):
    """Measure bounded takes; reviewed text uses one version without further rewriting."""
    pending = [row for row in records if row["status"] != "preserve_original" and not row.get("duration_fit_complete")]
    voice_clone_cache_dir = voice_clone_cache_dir or output / "voice_clones"
    best, finished, locked = {}, {}, []
    attempts = {row["id"]: [] for row in pending}
    for version in range(1, translation_versions + 1):
        if not pending:
            break
        version_output = output / f"duration_round_{version}"
        version_output.mkdir(exist_ok=True)
        if version > 1:
            locked.extend(row for row in pending if row.get("manual_translation"))
            pending = [row for row in pending if not row.get("manual_translation")]
            if not pending:
                break
            pending = retry_translations(pending, attempts, records, config, version_output, version)
        current = []
        for row in pending:
            text = " ".join(unicodedata.normalize("NFC", row["target_text"]).split())
            previous = next((item for item in attempts[row["id"]]
                             if item["takes_seconds"] and
                             " ".join(unicodedata.normalize("NFC", item["text"]).split()) == text), None)
            attempt = {"version": version, "text": row["target_text"], "takes_seconds": []}
            attempts[row["id"]].append(attempt)
            if previous is not None:
                attempt.update(reused_version=previous["version"], takes_seconds=list(previous["takes_seconds"]))
                locked.append(row)
            else:
                current.append(row)
        rewrite = []
        for take in range(1, tts_takes + 1):
            if not current:
                break
            take_output = version_output / f"take_{take}"
            take_output.mkdir(exist_ok=True)
            publish("retake" if version > 1 or take > 1 else "tts", 0, len(current))
            candidates = [{**row, "tts_sample_offset": (take - 1) * 71} for row in current]
            measured = synthesize(candidates, references, config, take_output, attempt=version - 1,
                                  voice_clone_cache_dir=voice_clone_cache_dir)
            accepted = set()
            shorten = set()
            for row in measured:
                key = row["id"]
                attempt = attempts[key][-1]
                if row.get("tts_error"):
                    attempt.setdefault("invalid_takes", []).append({"take": take, "reason": row["tts_error"],
                                                                  "generation": row["tts_generation"]})
                    continue
                attempt["takes_seconds"].append(spoken_seconds(row))
                distance = duration_distance(row)
                if key not in best or distance < duration_distance(best[key]):
                    best[key] = {**row, "selected_version": version, "selected_take": take}
                if distance <= 1 / 48000 and (row["tts_duration"] <= available_seconds(row)
                                             or align_record(row, output, allow_failure=True,
                                                             trim_synthetic_tail=True) is not None):
                    finished[key] = {**row, "selected_version": version, "selected_take": take,
                                     "duration_attempts": attempts[key], "duration_fit_complete": True}
                    save_record(output, finished[key])
                    accepted.add(key)
                elif (spoken_seconds(row) > natural_duration_bounds(row)[1]
                      and version < translation_versions and not row.get("manual_translation")):
                    rewrite.append(row)
                    shorten.add(key)
            current = [row for row in current if row["id"] not in accepted | shorten]
        pending = [*current, *rewrite]
    exhausted = [row["id"] for row in [*pending, *locked] if row["id"] not in best]
    if exhausted:
        write_json(output / "tts_generation_error.json", {"utterances": exhausted, "duration_attempts": attempts})
        raise ValueError("TTS produced no complete audio for: " + ", ".join(exhausted))
    for row in [*pending, *locked]:
        key = row["id"]
        selected = best[key]
        lower, _ = natural_duration_bounds(selected)
        add_silence = (spoken_seconds(selected) < lower and
                       selected["tts_duration"] <= available_seconds(selected))
        finished[key] = {**selected, "duration_attempts": attempts[key], "duration_fit_complete": True,
                         "timing_fallback": "pad_silence" if add_silence else "speed_up"}
        save_record(output, finished[key])
    return [finished.get(row["id"], row) for row in records]



def restore_fitted_audio(records, references, config, output, *, voice_clone_cache_dir=None):
    voice_clone_cache_dir = voice_clone_cache_dir or output / "voice_clones"
    restored = []
    for row in records:
        if row.get("duration_fit_complete"):
            version, take = row["selected_version"], row["selected_take"]
            take_output = output / f"duration_round_{version}" / f"take_{take}"
            row, = synthesize([row], references, config, take_output, attempt=version - 1,
                              voice_clone_cache_dir=voice_clone_cache_dir)
        restored.append(row)
    return restored


def review_fitted_dialogue(records, references, plan, config, output):
    publish("review")
    reviewed, summary = review_translations(records, plan, config, output)
    changed = {item["id"] for item in summary["changes"] if item["before"] != item["after"]}
    directory = output / "translation_review"
    pending = []
    for row in reviewed:
        if row["id"] not in changed:
            continue
        checkpoint = directory / "items" / f"{row['id']}.json"
        if checkpoint.exists():
            saved = json.loads(checkpoint.read_text())
            if saved["target_text"] != row["target_text"]:
                raise ValueError(f"Reviewed speech checkpoint differs for {row['id']}")
            row = saved
        pending.append(row)
    if pending:
        voice_cache = output / "voice_clones"
        pending = restore_fitted_audio(pending, references, config, directory, voice_clone_cache_dir=voice_cache)
        fitted = fit_dialogue(pending, references, config, directory, translation_versions=1,
                              voice_clone_cache_dir=voice_cache)
        replacements = {row["id"]: row for row in fitted}
        reviewed = [replacements.get(row["id"], row) for row in reviewed]
    return reviewed, summary


def place_clause_pauses(row, audio, output, words=None):
    """Move clause boundaries through quiet audio, keeping all spoken samples."""
    if not row.get("clause_anchors"):
        return row, audio
    rate = 48000
    first = round(row["start"] * rate)
    if words is not None:
        row = {**row, "target_words": words}
    placed, adjustments = align_clauses(audio, rate, first, row)
    row.pop("target_words", None)
    if not adjustments:
        return row, audio
    path = output / f"aligned_{row['id']}_clauses.wav"
    temporary = path.with_suffix(".tmp.wav")
    sf.write(temporary, placed, rate, subtype="FLOAT")
    temporary.replace(path)
    end = (first + len(placed)) / rate
    original = row["source_interval"]
    row.update(end=end, tts_aligned_path=str(path), clause_timing=adjustments,
               borrowed_pause_seconds=max(0., original["start"] - row["start"]) + max(0., end - original["end"]))
    row["time_compression"]["output_seconds"] = len(placed) / rate
    if "silence_padding_seconds" in row:
        row["silence_padding_seconds"] = max(0., original["end"] - end)
    return row, placed


def retimed_dialogue(records, output, aligner, language, failures):
    from scipy.signal import resample_poly

    for start in range(0, len(records), 4):
        batch, requests, keys = [], [], []
        for record in records[start:start + 4]:
            fit = ((record, None) if record["status"] == "preserve_original" else
                   align_record(record, output, allow_failure=True, trim_synthetic_tail=True))
            if fit is None:
                failures.append(duration_fit_issue(record, required_tempo(record), "rendered_speech_exceeds_window"))
                continue
            row, audio = fit
            batch.append((record, row, audio))
            if aligner is not None and audio is not None and row.get("clause_anchors"):
                keys.append(row["id"])
                requests.append((resample_poly(audio.mean(axis=1), 1, 3), row["target_text"], language))
        words = {}
        if requests:
            try:
                words = dict(zip(keys, aligner.align_batch(requests), strict=True))
            except (RuntimeError, ValueError) as error:
                print(f"Target alignment batch unavailable for {keys}: {type(error).__name__}", flush=True)
            if len(requests) > 1 and not words:
                # Release the failed batch's traceback and GPU temporaries before retry.
                for key, request in zip(keys, requests):
                    try:
                        words[key] = aligner.align(*request)
                    except (RuntimeError, ValueError) as error:
                        print(f"Target alignment unavailable for {key}: {type(error).__name__}", flush=True)
        for record, row, audio in batch:
            if audio is not None and (aligner is None or row["id"] in words):
                row, audio = place_clause_pauses(row, audio, output, words.get(row["id"]))
            yield record, row, audio


def assemble(records, references, plan, config, output, reused=None):
    duration = plan["frames"] / plan["fps"]
    samples = round(duration * 48000)
    tracks = {speaker: np.zeros((samples, 2), np.float32) for speaker in references}
    utterances, failures = [], []
    aligner = None
    model_path = getattr(config, "alignment_model", "")
    from runtime.languages import SOURCE_LANGUAGES
    if model_path and config.target_language in SOURCE_LANGUAGES:
        import torch
        from stages.recognition.model import QwenForcedAligner

        device = config.device if torch.cuda.is_available() else "cpu"
        try:
            aligner = QwenForcedAligner(model_path, device)
        except (OSError, RuntimeError, ValueError) as error:
            print(f"Target word alignment unavailable: {type(error).__name__}", flush=True)
    try:
        for record, row, aligned in retimed_dialogue(records, output, aligner, config.target_language, failures):
            if aligned is None:
                save_record(output, preserve(record, row["reason"]))
                row = {**row, "attempted_target_text": row.get("target_text")}
                row.update(status="preserve_original", source_interval={"start": record["start"], "end": record["end"]},
                           start=record["start"], end=record["end"], target_text=None)
            else:
                first, last = round(row["start"] * 48000), round(row["end"] * 48000)
                tracks[record["speaker_id"]][first:last] += aligned
                save_record(output, {**record, "status": "translated"})
            utterances.append(row)
        # Clause placement and tempo changes are complete: subtitle timestamps
        # must refer to these final WAVs, not the original or pre-retiming audio.
        align_target_subtitles(utterances, aligner, config.target_language)
    finally:
        if aligner is not None:
            aligner.close()
    if failures:
        duration_fit_error(failures, output)
    if reused:
        # Reuse the final waveform, including pauses and subtitle timing, without a second retime.
        for row in reused.values():
            audio, rate = sf.read(row["tts_aligned_path"], dtype="float32", always_2d=True)
            first, last = round(row["start"] * 48000), round(row["end"] * 48000)
            if rate != 48000 or audio.shape != (last - first, 2):
                raise ValueError(f"Invalid cached audio for {row['id']}")
            tracks[row["speaker_id"]][first:last] += audio
            utterances.append({**row, "tts_reused": True})
        order = {row["id"]: i for i, row in enumerate(plan["utterances"])}
        utterances.sort(key=lambda row: order[row["id"]])
    require_complete_dialogue(utterances, output, "speech_generation")
    full = sum(tracks.values(), np.zeros((samples, 2), np.float32))
    peak = float(np.max(np.abs(full))) if samples else 0
    gain = min(1.0, .98 / peak) if peak else 1.0
    full *= gain
    target_path = output / "target_speech_48k.wav"
    sf.write(target_path, full, 48000, subtype="FLOAT")
    speaker_paths = {}
    for number, (speaker, audio) in enumerate(tracks.items()):
        native_path, drive_path = output / f"speaker_{number:02d}_48k.wav", output / f"speaker_{number:02d}_16k.wav"
        sf.write(native_path, audio * gain, 48000, subtype="FLOAT")
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(native_path),
                        "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(drive_path)], check=True)
        speaker_paths[speaker] = str(drive_path)
    successful = [row for row in utterances if row["status"] == "translated"]
    result = {"source_plan": str(Path(config.plan).resolve()), "source_speech": str(Path(config.speech_source).resolve()),
              "source_language": config.source_language, "target_language": config.target_language,
              "duration": duration, "sample_rate": 48000, "global_gain": gain, "seed": config.seed,
              "utterances": utterances, "target_speech_path": str(target_path),
              "speaker_tracks": speaker_paths, "voice_references": references,
              "replace_intervals": [{"id": row["id"], **row["source_interval"]} for row in successful],
              "counts": {"translated": len(successful), "preserve_original": len(utterances) - len(successful)},
              "human_review_required": False}
    calibration_path = output / "duration_calibration.json"
    result.update(audio_policy="complete_dialogue", audio_complete=True,
                  timing_fit={"policy": TIMING_POLICY, "duration_fit": "refine", "preferred_max_tempo": MAX_TEMPO,
                              "max_applied_tempo": max((row["tempo_ratio"] for row in successful), default=1.),
                              "accelerated_utterances": sum(row["tempo_ratio"] > 1 for row in successful),
                              "borrowed_pause_utterances": sum(row["borrowed_pause_seconds"] > 1 / 48000
                                                               for row in successful),
                              "calibration": json.loads(calibration_path.read_text()) if calibration_path.is_file() else {}})
    outliers = []
    for record in successful:
        original = {**record, **record["source_interval"]}
        lower, upper = natural_duration_bounds(original)
        seconds = spoken_seconds(record)
        if not lower <= seconds <= upper:
            source_seconds = original["end"] - original["start"]
            outliers.append({"id": record["id"], "spoken_seconds": seconds, "target_seconds": [lower, upper],
                             "natural_duration_ratio": seconds / source_seconds,
                             "translation_versions": len(record["duration_attempts"])})
    result["timing_fit"].update(natural_duration_tolerance=NATURAL_DURATION_TOLERANCE,
                                duration_outliers=outliers,
                                forced_speed_utterances=sum(row.get("timing_fallback") == "speed_up" for row in successful),
                                padded_utterances=sum(row.get("timing_fallback") == "pad_silence" for row in successful),
                                trimmed_pause_utterances=sum(bool(row.get("pause_trimmed_seconds")) for row in successful))
    (output / "translated.txt").write_text("\n".join(f"{row['id']} {row['target_text']}" for row in successful) + "\n")
    timings = summarize_timings(output)
    if timings is not None:
        result["timings"] = timings
    write_json(output / "dialogue.json", result)
    (output / "incomplete.json").unlink(missing_ok=True)
    return result


def assemble_worker(request_path):
    import torch
    from runtime.models import is_enabled

    request = json.loads(Path(request_path).read_text())
    output = Path(request["output"])
    config = SpeechRequest(**request["config"])
    resident_cuda = is_enabled() and torch.cuda.is_initialized()
    if resident_cuda and config.tts_backend == "qwen3tts" and config.tts_python != sys.executable:
        # All takes are complete. Release the separate TTS interpreter's scratch space on this card.
        call_function(config.tts_python, "torch.cuda", "empty_cache", {})
    result = assemble(request["records"], request["references"], request["plan"], config, output, request.get("reused"))
    if resident_cuda:
        torch.cuda.empty_cache()
    write_json(output / "assembly_result.json", result)


def assemble_speech(records, references, plan, config, output, reused=None):
    publish("align")
    assembly_request = output / "assembly_request.json"
    write_json(assembly_request, {"records": records, "references": references, "plan": plan,
                                  "reused": reused, "config": asdict(config), "output": str(output)})
    call_function(sys.executable, "stages.speech.run", "assemble_worker", {"request_path": str(assembly_request)})
    return json.loads((output / "assembly_result.json").read_text())


def run_speech(config):
    output = Path(config.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if config.duration_mode != "fixed":
        raise ValueError("Dubbing requires a fixed video timeline")
    plan = json.loads(Path(config.plan).read_text())
    request = {"plan": signature(config.plan), "source_speech": signature(config.speech_source),
               "source_language": config.source_language,
               "target_language": config.target_language, "duration_mode": "fixed",
               "seed": config.seed, "recipe": 21}
    backend = create_speech_model(config)
    request["backends"] = {
        "tts_identity": backend.identity,
        "translation_url": config.translation_url, "translation_model": config.translation_model,
        "translation_backend": config.translation_backend, "translation_api_key_env": config.translation_api_key_env,
        "translation_options": config.translation_options,
        "tts_backend": config.tts_backend,
        "tts_model": str(Path(config.tts_model).resolve()) if config.tts_backend == "qwen3tts" else config.tts_model,
        "tts_url": config.tts_url, "tts_voice": config.tts_voice, "tts_api_key_env": config.tts_api_key_env,
        "tts_python": config.tts_python, "qwen_x_vector_only_mode": config.qwen_x_vector_only_mode,
        "speech_adapter": signature(Path(__file__)),
        "adapter": signature(Path(__file__).with_name("model.py")),
        "utils": signature(Path(__file__).with_name("utils.py")),
        "timing": signature(Path(__file__).with_name("timing.py")),
        "source_timing": signature(Path(__file__).with_name("source_timing.py")),
        "dialogue_review": signature(Path(__file__).with_name("review.py")),
        "clause_timing": signature(Path(__file__).with_name("clause_timing.py")),
        "subtitle_alignment": signature(Path(__file__).with_name("subtitles.py")),
        "alignment_model": config.alignment_model,
    }
    request["backends"].update(
        translation_versions=TRANSLATION_VERSIONS, tts_takes_per_version=TTS_TAKES_PER_VERSION,
        time_compression_policy=TIMING_POLICY, preferred_max_tempo=MAX_TEMPO, audio_policy="complete_dialogue",
        translation_prompts=signature(Path(__file__).with_name("translation.py")),
    )
    request_path = output / "request.json"
    if request_path.exists():
        if json.loads(request_path.read_text()) != request:
            raise ValueError("Speech output belongs to another request; choose a new directory")
        if (output / "dialogue.json").exists():
            completed = json.loads((output / "dialogue.json").read_text())
            for index, record in enumerate(completed["utterances"]):
                if record["status"] == "preserve_original":
                    continue
                reference = completed["voice_references"][record["speaker_id"]]
                if reference.get("path") and not Path(reference["path"]).is_file():
                    break
                settings = synthesis_settings(record, reference, config, backend, record["tts_seed"], index)
                if not reusable_tts(record, settings):
                    break
            else:
                return completed
    else:
        if any(output.iterdir()):
            raise FileExistsError(output)
        write_json(request_path, request)
    audio, rate = sf.read(config.speech_source, dtype="float32", always_2d=True)
    if rate != 48000 or len(audio) != round(plan["frames"] / plan["fps"] * rate):
        raise ValueError("Source speech must share the plan's 48kHz timeline")
    waveform = audio.mean(1)
    records = speaking_windows(plan, waveform, rate)
    (output / "source_text.txt").write_text("\n".join(f"{row['id']} {row['text']}" for row in records) + "\n")
    if backend.reference_mode == "preset_voice":
        references = loudness_references(records, waveform, rate, config.tts_voice)
    else:
        references = voice_references(records, waveform, rate, output, speaker_bindings=plan.get("speakers"),
                                      cloud_clone=config.tts_backend == "lightx2v")
    write_json(output / "voice_references.json", references)
    for index, record in enumerate(records):
        checkpoint = output / "items" / f"{record['id']}.json"
        if checkpoint.exists():
            records[index] = json.loads(checkpoint.read_text())
        elif record["status"] != "preserve_original" and record["speaker_id"] not in references:
            records[index] = preserve(record, "insufficient_clean_voice_reference")
    if any(row["status"] == "preserve_original" and row["human_speech"] and row.get("requires_translation", True)
           for row in records):
        require_complete_dialogue(records, output, "voice_reference", allow_pending=True)
    review_input = output / "translation_review" / "input.json"
    if review_input.exists():
        # The review always replays against its original fitted script, even if
        # assembly saved some corrected rows before an interruption.
        records = json.loads(review_input.read_text())["records"]
    else:
        pending = [record for record in records if record["status"] != "preserve_original"
                   and not record.get("translation_ready")]
        if pending:
            translated = {record["id"]: record for record in translate(pending, records, config, output=output)}
            records = [translated.get(record["id"], record) for record in records]
    records = restore_fitted_audio(records, references, config, output)
    records = fit_dialogue(records, references, config, output)
    for record in records:
        save_record(output, record)
    records, review_summary = review_fitted_dialogue(records, references, plan, config, output)
    result = assemble_speech(records, references, plan, config, output)
    result["translation_review"] = review_summary
    result["human_review_required"] = bool(review_summary["source_issues"])
    write_json(output / "dialogue.json", result)
    timings = result.get("timings")
    if timings is not None:
        print(f"Speech timing: translation={timings['translation_seconds']:.3f}s "
              f"({timings['translation_requests']} requests), "
              f"TTS={timings['tts_seconds']:.3f}s "
              f"({timings['tts_batches']} batches, {timings['tts_requested_utterances']} utterance attempts, "
              f"{timings['tts_cache_hits']} cache hits)", flush=True)
    return result


def run_stage(*, plan, speech_source, output_dir, source_language, target_language,
              translation_url, translation_model, tts_model, device="cuda:0", seed=42,
              duration_mode="fixed", translation_backend="lightllm",
              translation_api_key_env="LIGHTDUBBER_LLM_API_KEY", translation_options=None, tts_backend="qwen3tts",
              tts_url="", tts_api_key_env="LIGHTDUBBER_TTS_API_KEY", tts_voice="alloy",
              tts_python=sys.executable, qwen_x_vector_only_mode=True, alignment_model="", dubbing_adapter=""):
    request = SpeechRequest(
        plan=plan, speech_source=speech_source, output_dir=output_dir,
        source_language=source_language, target_language=target_language,
        translation_url=translation_url, translation_model=translation_model, tts_model=tts_model,
        device=device, seed=seed, duration_mode=duration_mode,
        translation_backend=translation_backend, translation_api_key_env=translation_api_key_env,
        translation_options=translation_options or {}, dubbing_adapter=dubbing_adapter,
        tts_backend=tts_backend, tts_url=tts_url, tts_api_key_env=tts_api_key_env,
        tts_voice=tts_voice, tts_python=tts_python, qwen_x_vector_only_mode=qwen_x_vector_only_mode,
        alignment_model=alignment_model,
    )
    return run_speech(request)
