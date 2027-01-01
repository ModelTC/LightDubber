"""SAM-Audio human-dialogue separation on the original 48 kHz stereo timeline."""

import hashlib
import json
import math
from contextlib import nullcontext
from pathlib import Path

import numpy as np
from runtime.models import sam_device
from stages.separation.history import separation_history
from stages.separation.residual import AUDIT_POLICY, ResidualAuditor, audit_regions, refine_residual
from stages.separation.model import SAMSession
from stages.separation.utils import (
    analysis_intervals, chunk_anchors, implementation_signature, json_hash,
    model_signature, file_signature, window_weights, windows,
)

from stages.postprocess.utils import (
    SAMPLE_RATE,
    extract_audio,
    file_hash,
    fit_tail,
    read_stereo,
    resume_output,
    write_audio,
    write_json,
)

SAM_REVISION = "bb4c6999d2677c7402360e426afc01ddfad6dce0"
DESCRIPTION = "speech"
CHANNEL_POLICY = "shared_seed_left_right_dual_mono_reuse_v1"
ANCHOR_POLICY = "aligned_human_source_parts_positive_v1"


def separate_windows(source, session, output, description, chunk_seconds, overlap_seconds, seed,
                     speech_intervals=None):
    chunk, overlap = round(chunk_seconds * SAMPLE_RATE), round(overlap_seconds * SAMPLE_RATE)
    accumulated = [np.zeros(source.shape, dtype=np.float64) for _ in range(2)]
    normalization = np.zeros(len(source), dtype=np.float64)
    chunks = output / "chunks"
    chunks.mkdir(exist_ok=True)
    records = []

    def chunk_request(index, start, end):
        paths = [chunks / f"{index:05d}_{name}.wav" for name in ("target", "residual")]
        anchors = chunk_anchors(speech_intervals, start, end)
        request = {"recipe": 5, "start_sample": start, "end_sample": end,
                   "source_sha256": hashlib.sha256(source[start:end].tobytes()).hexdigest(),
                   "description": description, "seed": seed + index * 2,
                   "anchors": anchors, "anchor_sha256": json_hash(anchors)}
        marker = chunks / f"{index:05d}_request.json"
        reused = (all(path.is_file() for path in paths) and marker.is_file()
                  and json.loads(marker.read_text()) == request)
        return index, start, end, paths, marker, request, reused

    spans = list(windows(len(source), chunk, overlap))
    for first in range(0, len(spans), 2):
        group = [chunk_request(i, *spans[i]) for i in range(first, min(first + 2, len(spans)))]
        missing = [(source[start:end], req["seed"], req["anchors"])
                   for _, start, end, _, _, req, reused in group if not reused and req["anchors"] != []]
        if missing and hasattr(session, "separate_many"):
            computed = iter(session.separate_many(missing, description))
        else:
            computed = (session.separate(audio, description, seed, **({"anchors": a} if a is not None else {}))
                        for audio, seed, a in missing)
        for index, start, end, paths, marker, request, reused in group:
            anchors = request["anchors"]
            if reused:
                tracks = [read_stereo(path) for path in paths]
            elif anchors == []:
                tracks = [np.zeros_like(source[start:end]), source[start:end]]
            else:
                tracks = next(computed)
            if any(track.shape != source[start:end].shape or not np.isfinite(track).all() for track in tracks):
                raise ValueError("SAM chunk changed the source sample grid")
            weights = window_weights(start, end, len(source), overlap)
            for values, track, path in zip(accumulated, tracks, paths, strict=True):
                if not reused:
                    write_audio(path, track, "FLOAT")
                values[start:end] += track * weights[:, None]
            if not reused:
                write_json(marker, request)
            normalization[start:end] += weights
            records.append({"index": index, "start_sample": start, "end_sample": end,
                            "seed": request["seed"], "cache_reused": reused,
                            "anchors": anchors, "anchor_sha256": request["anchor_sha256"],
                            "separation_skipped": anchors == []})
            print(f"SAM-Audio {index + 1}: {start / SAMPLE_RATE:.2f}–{end / SAMPLE_RATE:.2f}s", flush=True)
    target, residual = [(track / normalization[:, None]).astype(np.float32) for track in accumulated]
    return target, residual, records


def separate_passes(source, session, output, description, chunk_seconds, overlap_seconds, seed,
                    speech_intervals, passes):
    """Refine the residual while keeping the initial voice-cloning target."""
    background = source
    records = []
    for index in range(passes):
        directory = output / "passes" / f"{index + 1:02d}"
        directory.mkdir(parents=True, exist_ok=True)
        target, residual, chunks = separate_windows(
            background, session, directory, description, chunk_seconds, overlap_seconds, seed + index,
            speech_intervals=speech_intervals if index == 0 else None)
        if index == 0:
            speech = target
        paths = {name: directory / f"{name}.wav" for name in ("speech", "background", "removal")}
        removed = background - residual
        for name, audio in (("speech", target), ("background", residual), ("removal", removed)):
            write_audio(paths[name], audio, "FLOAT")
        records.append({
            "pass": index + 1, "seed": seed + index, "chunks": chunks,
            "input_rms": float(np.sqrt(np.mean(background.astype(np.float64) ** 2))),
            "background_rms": float(np.sqrt(np.mean(residual.astype(np.float64) ** 2))),
            "removed_rms": float(np.sqrt(np.mean(removed.astype(np.float64) ** 2))),
            "outputs": {name: {"path": str(path), "sha256": file_hash(path)} for name, path in paths.items()},
        })
        background = residual
    return speech, background, records


def prepare_source(source_video, output_dir, duration, model_dir, text_encoder_dir,
                   device="cuda:0", description=DESCRIPTION, chunk_seconds=20., overlap_seconds=2., seed=42,
                   analysis_plan=None, passes=1, source_manifest=None, asr_model=None):
    if (not all(math.isfinite(value) for value in (duration, chunk_seconds, overlap_seconds))
            or duration <= 0 or not 0 <= overlap_seconds < chunk_seconds):
        raise ValueError("Require positive duration and 0 <= overlap < chunk size")
    if isinstance(passes, bool) or not isinstance(passes, int) or passes < 1:
        raise ValueError("Separation passes must be a positive integer")
    parent, history = None, None
    if source_manifest is not None:
        source_manifest = Path(source_manifest).resolve()
        parent = json.loads(source_manifest.read_text())
        if parent["duration"] != duration or parent["sample_rate"] != SAMPLE_RATE:
            raise ValueError("Residual input must share the original 48 kHz timeline")
        for record in parent["metadata"]["outputs"].values():
            if file_hash(record["path"]) != record["sha256"]:
                raise ValueError("Residual input audio changed")
        source_video = parent["source_video"]
        analysis_plan = None
        history = separation_history(source_manifest)
    source_video = Path(source_video).resolve()
    model_dir, text_encoder_dir = Path(model_dir).resolve(), Path(text_encoder_dir).resolve()
    speech_intervals, plan_signature = None, None
    if analysis_plan is not None:
        analysis_plan = Path(analysis_plan).resolve()
        speech_intervals = analysis_intervals(json.loads(analysis_plan.read_text()), duration)
        plan_signature = {"path": str(analysis_plan), "sha256": file_hash(analysis_plan)}
    if asr_model is not None and analysis_plan is None:
        raise ValueError("Residual auditing requires a source analysis plan")
    audit_request = None if asr_model is None else {
        "policy": AUDIT_POLICY, "model": str(Path(asr_model).resolve()),
        "files": [file_signature(path) for path in sorted(Path(asr_model).glob("*")) if path.is_file()],
        "max_additional_passes": 2}
    anchors = {"analysis_plan": plan_signature, "anchor_policy": ANCHOR_POLICY if analysis_plan else "text_only",
               "no_dialogue_chunk_policy": "original_residual_zero_target" if analysis_plan else None,
               "global_speech_intervals": speech_intervals, "anchor_sha256": json_hash(speech_intervals)}
    request = {"recipe": 6, "residual_audit": audit_request, "source_video": str(source_video), "source_sha256": file_hash(source_video),
               "duration": duration, "models": model_signature(model_dir, text_encoder_dir),
               "description": description, "chunk_seconds": chunk_seconds, "overlap_seconds": overlap_seconds,
               "passes": passes,
               "source_manifest": ({"path": str(source_manifest), "sha256": file_hash(source_manifest)}
                                   if source_manifest else None),
               "seed": seed, "device": device, "sam_revision": SAM_REVISION,
               "adapter": implementation_signature(),
               "predict_spans": False, "reranking_candidates": 1,
               "channels": CHANNEL_POLICY, "dtype": "float32", "background": "sam_predicted_residual", **anchors}
    names = ("source_mix_48k.wav", "source_original_48k.wav", "source_speech_48k.wav",
             "source_background_48k.wav", "source_removal_48k.wav")
    output, manifest, completed = resume_output(output_dir, "source_audio.json", duration, request, names)
    if completed is not None:
        artifacts = list(completed["metadata"]["outputs"].values())
        artifacts += [record for item in completed["metadata"]["passes"] for record in item["outputs"].values()]
        for record in artifacts:
            if file_hash(record["path"]) != record["sha256"]:
                raise ValueError("Completed SAM separation audio changed")
        return completed
    source = (read_stereo(parent["source_mix_path"]) if parent
              else extract_audio(source_video, output / names[0], reuse=True))
    source, tail = fit_tail(source, round(duration * SAMPLE_RATE))
    residual_input = read_stereo(parent["source_background_path"]) if parent else source
    if residual_input.shape != source.shape:
        raise ValueError("Residual input changed the source sample grid")
    session = None if speech_intervals == [] and passes == 1 else SAMSession(model_dir, text_encoder_dir, device)
    audit = None
    try:
        with sam_device(session.model, device) if session else nullcontext():
            speech, background, rounds = separate_passes(
                residual_input, session, output, description, chunk_seconds, overlap_seconds, seed,
                speech_intervals, passes)
        if asr_model is not None:
            regions = audit_regions(json.loads(analysis_plan.read_text()), duration)
            auditor = ResidualAuditor(asr_model, device) if regions else None
            background, automatic_rounds, audit = refine_residual(
                background, session, auditor, regions, output, description, seed + passes,
                first_pass=passes + 1)
            rounds.extend(automatic_rounds)
    finally:
        if session is not None:
            session.close()
    if parent:
        speech = read_stereo(parent["source_speech_path"])
    # Voice cloning uses the initial target; replacement removes every refinement from the original mix.
    removal = source - background
    paths = {"original": output / names[1], "speech": output / names[2],
             "background": output / names[3], "removal": output / names[4]}
    for name, audio in (("original", source), ("speech", speech), ("background", background), ("removal", removal)):
        write_audio(paths[name], audio, "FLOAT")
    outputs = {name: {"path": str(path), "sha256": file_hash(path)} for name, path in paths.items()}
    previous_rounds = history["passes"] if history else []
    previous_audio = parent["metadata"]["outputs"]["background"] if parent else outputs["original"]
    for index, record in enumerate(rounds, start=len(previous_rounds) + 1):
        record.update({"pass": index, "input": previous_audio,
                       "manifest_path": str(manifest), "description": description})
        previous_audio = record["outputs"]["background"]
    clone_reference = (history["clone_reference"] if history else
                       {**outputs["speech"], "pass": 1, "manifest_path": str(manifest)})
    metadata = {"separation_model": model_dir.name, "separation_recipe": 6, "residual_audit": audit, **anchors,
                "checkpoint": str(model_dir / "checkpoint.pt"),
                "source_sha256": request["source_sha256"], "model_signature": request["models"],
                "description": description, "predict_spans": False, "reranking_candidates": 1,
                "source_mix_method": "decoded_original_mix", "source_background_method": "sam_predicted_residual",
                "source_removal_method": "original_mix_minus_sam_predicted_residual",
                "model_predicted_residual_used": session is not None, "channels": CHANNEL_POLICY,
                "chunk_seconds": chunk_seconds, "overlap_seconds": overlap_seconds, "chunks": rounds[0]["chunks"],
                "passes": previous_rounds + rounds, "total_passes": len(previous_rounds) + len(rounds),
                "added_passes": len(rounds), "source_manifest": request["source_manifest"],
                "timeline": {"sample_rate": SAMPLE_RATE, "samples": len(source),
                             "channels": source.shape[1], "time_origin_seconds": 0.},
                "clone_reference": clone_reference,
                "refinement_policy": AUDIT_POLICY if audit is not None else "previous_residual_text_prompt",
                "time_origin_seconds": 0., "tail": tail, "model_loaded": session is not None,
                "outputs": outputs,
                "limitations": ["SAM residual may retain faint dialogue or separation artifacts; it is not guaranteed speech-free.",
                                "With an analysis plan, chunks without ASR human-dialogue anchors preserve the original audio; other chunks use the predicted residual.",
                                "Manual additional passes inspect the full residual; automatic passes edit only text-matched dialogue intervals. Both can affect sounds mixed with speech.",
                                "Positive anchors cover recognized human dialogue only; ASR omissions remain possible."]}
    result = {"source_video": str(source_video), "duration": duration, "sample_rate": SAMPLE_RATE,
              "source_mix_path": str(paths["original"]), "source_speech_path": str(paths["speech"]),
              "source_background_path": str(paths["background"]), "source_removal_path": str(paths["removal"]),
              "metadata": metadata}
    write_json(manifest, result)
    return result


def run_stage(*, source_video, output_dir, duration, model_dir, text_encoder_dir,
              device="cuda:0", description=DESCRIPTION, chunk_seconds=20., overlap_seconds=2.,
              seed=42, analysis_plan=None, passes=1, source_manifest=None, asr_model=None):
    return prepare_source(source_video, output_dir, duration, model_dir, text_encoder_dir,
                          device, description, chunk_seconds, overlap_seconds, seed,
                          analysis_plan=analysis_plan, passes=passes, source_manifest=source_manifest, asr_model=asr_model)


def refine_stage(*, source_manifest, output_dir, model_dir, text_encoder_dir,
                 device="cuda:0", description=DESCRIPTION, chunk_seconds=20., overlap_seconds=2.,
                 seed=42, passes=1):
    """Continue cleaning a separation result without changing the cloning reference."""
    previous = json.loads(Path(source_manifest).read_text())
    return prepare_source(previous["source_video"], output_dir, previous["duration"], model_dir, text_encoder_dir,
                          device, description, chunk_seconds, overlap_seconds, seed,
                          passes=passes, source_manifest=source_manifest)
