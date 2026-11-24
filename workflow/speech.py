"""Expose translation and speech synthesis as independently editable stages."""

from dataclasses import fields
from pathlib import Path

from workflow.engine import read_json, write_json


def speech_request(config, *, plan, speech_source, output_dir, target_language, seed=42):
    from stages.speech.run import SpeechRequest

    names = {item.name for item in fields(SpeechRequest)}
    values = {name: value for name, value in config.items() if name in names}
    source = read_json(plan)
    selected = read_json(source["selected_audio_result"])
    values.update(plan=str(plan), speech_source=str(speech_source), output_dir=str(output_dir),
                  source_language=selected["language"], target_language=target_language, seed=seed,
                  duration_mode="fixed")
    return SpeechRequest(**values)


def translate_stage(*, plan, source_manifest, output_dir, config, target_language):
    import soundfile as sf
    from stages.speech.run import speaking_windows, translate

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    source = read_json(plan)
    manifest = read_json(source_manifest)
    request = speech_request(config, plan=plan, speech_source=manifest["source_speech_path"],
                             output_dir=output, target_language=target_language)
    manual_choices = {edit["id"]: edit["requires_translation"] for edit in source.get("human_edits", [])
                      if "requires_translation" in edit}
    for row in source["utterances"]:
        automatic = row.get("human_speech", True) and (row.get("source_language") or request.source_language) != target_language
        row["requires_translation"] = manual_choices.get(row["id"], automatic)
    waveform, rate = sf.read(manifest["source_speech_path"], dtype="float32", always_2d=True)
    records = speaking_windows(source, waveform.mean(1), rate)
    pending = [row for row in records if row["status"] != "preserve_original"]
    translated = {row["id"]: row for row in translate(pending, records, request, output)}
    result = {"source_plan": str(plan), "source_manifest": str(source_manifest),
              "source_language": request.source_language, "target_language": target_language,
              "utterances": [translated.get(row["id"], row) for row in records]}
    write_json(output / "translation.json", result)


def synthesize_stage(*, translation, source_manifest, output_dir, config, seed=42, takes=3):
    import soundfile as sf
    from stages.speech.model import create_speech_model
    from stages.speech.run import assemble, fit_dialogue, voice_references
    from stages.speech.utils import loudness_references

    document, manifest = read_json(translation), read_json(source_manifest)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    plan = read_json(document["source_plan"])
    request = speech_request(config, plan=document["source_plan"], speech_source=manifest["source_speech_path"],
                             output_dir=output, target_language=document["target_language"], seed=seed)
    waveform, rate = sf.read(request.speech_source, dtype="float32", always_2d=True)
    if rate != 48000 or len(waveform) != round(plan["frames"] / plan["fps"] * rate):
        raise ValueError("Speech reference must share the 48 kHz video timeline")
    records = document["utterances"]
    backend = create_speech_model(request)
    if backend.reference_mode == "preset_voice":
        references = loudness_references(records, waveform.mean(1), rate, request.tts_voice)
    else:
        references = voice_references(records, waveform.mean(1), rate, output,
                                      speaker_bindings=plan.get("speakers"), cloud_clone=request.tts_backend == "lightx2v")
    write_json(output / "voice_references.json", references)
    pending = [row for row in records if row["status"] != "preserve_original"]
    missing = [row["id"] for row in pending if row["speaker_id"] not in references]
    if missing:
        raise ValueError(f"Assign a speaker with a clean voice reference in DialogueEdit: {', '.join(missing)}")
    records = fit_dialogue(records, references, request, output, tts_takes=takes)
    assemble(records, references, plan, request, output)
