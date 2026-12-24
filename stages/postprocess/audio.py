"""Mix translated dialogue with the separated background on one sample timeline."""

import json
import math
import subprocess
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf

from stages.postprocess.utils import (
    SAMPLE_RATE, file_hash, fit_tail, read_stereo,
    resume_output, temporary_path, write_audio, write_json,
)


def mix_components(background, speech, headroom=0.98):
    if background.shape != speech.shape or not np.isfinite(background).all() or not np.isfinite(speech).all():
        raise ValueError("Separated background/speech must share a finite sample grid")
    mixed = background.astype(np.float64) + speech.astype(np.float64)
    peak = float(np.max(np.abs(mixed)))
    if peak > headroom:
        # FFmpeg links both channels. Disable makeup gain and compensate the
        # lookahead delay so the limiter cannot move speech or truncate its tail.
        process = subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "f64le", "-ar", str(SAMPLE_RATE), "-ac", "2", "-i", "pipe:0",
            "-af", f"alimiter=limit={headroom:.12g}:attack=5:release=50:level=false:latency=true",
            "-f", "f32le", "-c:a", "pcm_f32le", "pipe:1",
        ], input=mixed.astype("<f8").tobytes(), stdout=subprocess.PIPE, check=True)
        output = np.frombuffer(process.stdout, dtype="<f4").reshape(-1, 2)
        if output.shape != mixed.shape or not np.isfinite(output).all():
            raise ValueError("Peak limiting changed the audio sample grid")
    else:
        output = mixed.astype(np.float32)
    before, after = np.max(np.abs(mixed), axis=1), np.max(np.abs(output), axis=1)
    envelope = np.ones(len(mixed), dtype=np.float64)
    np.divide(after, before, out=envelope, where=before > 1e-8)
    reduction = np.maximum(0., -20 * np.log10(np.maximum(envelope, 1e-12)))
    return output, {"global_gain": 1.0, "global_gain_db": 0.,
                    "peak_before_gain": peak, "peak_after_gain": float(after.max()),
                    "background_gain": 1.0, "speech_gain": 1.0,
                    "peak_control": {"policy": "stereo_linked_lookahead_limiter_v1",
                                     "sample_peak_ceiling": headroom,
                                     "attack_ms": 5., "release_ms": 50.,
                                     "max_reduction_db": float(reduction.max()),
                                     "limited_samples": int(np.count_nonzero(reduction > 1e-4))}}


def sample_interval(interval, samples, rate):
    first, last = round(interval["start"] * rate), round(interval["end"] * rate)
    if not 0 <= first < last <= samples:
        raise ValueError(f"Dialogue interval is outside the source timeline: {interval}")
    return first, last


def overlaps(left, right):
    return max(left[0], right[0]) < min(left[1], right[1])


def translated_source_spans(rows, samples, rate):
    """Use complete word timings to preserve real pauses within long source lines."""
    spans = []
    for row in rows:
        first, last = sample_interval(row["source_interval"], samples, rate)
        words = row.get("words") or []
        if not words or row.get("untimed_words") or any(
            w.get("start") is None or w.get("end") is None
            or not w["start"] < w["end"] or w.get("alignment_method") == "diarization_estimate"
            for w in words
        ):
            spans.append((first, last))
            continue
        boundaries = sorted((round(w["start"] * rate), round(w["end"] * rate)) for w in words)
        # Retiming may correct sentence edges. Keep both the word anchors and
        # those corrections on the protected side of the fade.
        boundaries[0] = (min(first, boundaries[0][0]), boundaries[0][1])
        boundaries[-1] = (boundaries[-1][0], max(last, boundaries[-1][1]))
        spans.extend((max(0, start), min(samples, end)) for start, end in boundaries)
    return spans


def voiced_level(audio, rate):
    """Estimate dialogue level over active 20 ms blocks, excluding pauses."""
    hop = max(1, round(.02 * rate))
    blocks = np.pad(audio, ((0, (-len(audio)) % hop), (0, 0))).reshape(-1, hop, audio.shape[1])
    levels = np.sqrt(np.mean(blocks.astype(np.float64) ** 2, axis=(1, 2)))
    active = levels[levels >= max(.0025, .15 * float(levels.max()))]
    return float(np.sqrt(np.mean(active ** 2))) if active.size else 0.


def dialogue_loudness(audio, rate, block_seconds):
    """Measure gated K-weighted level; short windows are estimates, not standard LUFS."""
    if not np.isfinite(audio).all():
        raise ValueError("Dialogue loudness requires finite audio")
    if not np.any(audio):
        return None
    # A short window's seconds-to-samples round trip can exceed its length by
    # a floating-point epsilon; pyloudnorm checks this boundary strictly.
    if block_seconds * rate > len(audio):
        block_seconds = float(np.nextafter(block_seconds, 0.))
    with np.errstate(divide="ignore", invalid="ignore"):
        level = float(pyln.Meter(rate, block_size=block_seconds).integrated_loudness(audio.astype(np.float64)))
    return level if math.isfinite(level) else None


def match_translated_dialogue_level(speech, source_speech, rows, rate=SAMPLE_RATE):
    """Match each translated line's perceived level to the separated source dialogue."""
    if source_speech is None:
        return speech, []
    adjusted = speech.copy()
    gains = []
    spans = [sample_interval(row, len(speech), rate) for row in rows]
    for index, (row, (first, last)) in enumerate(zip(rows, spans)):
        # The assembled stem cannot attribute a shared sample to one line.
        if any(overlaps((first, last), other) for j, other in enumerate(spans) if index != j):
            continue
        lo, hi = sample_interval(row["source_interval"], len(speech), rate)
        source_clip, target_clip = source_speech[lo:hi], speech[first:last]
        block_seconds = min(.4, len(source_clip) / rate, len(target_clip) / rate)
        reference = dialogue_loudness(source_clip, rate, block_seconds)
        current = dialogue_loudness(target_clip, rate, block_seconds)
        if reference is None or current is None:
            continue
        requested_db = reference - current
        volume_db = float(requested_db)
        adjusted[first:last] *= 10 ** (volume_db / 20)
        gains.append({"id": row["id"], "gain_db": volume_db, "requested_gain_db": requested_db,
                      "measurement": "bs1770_integrated" if block_seconds == .4 else "k_weighted_short_window",
                      "measurement_block_seconds": block_seconds,
                      "source_loudness_db": reference, "target_loudness_db": current,
                      "source_active_rms": voiced_level(source_clip, rate),
                      "target_active_rms": voiced_level(target_clip, rate)})
    return adjusted, gains


def retained_dialogue_weights(rows, samples, rate, fade_seconds):
    """Crossfade into the original mix only inside explicitly retained dialogue."""
    weights = np.zeros(samples, dtype=np.float32)
    fade = max(0, round(fade_seconds * rate))
    for row in rows:
        first, last = sample_interval(row["source_interval"], samples, rate)
        edge = min(fade, (last - first) // 2)
        envelope = np.ones(last - first, dtype=np.float32)
        if edge:
            ramp = np.sin(np.linspace(0., np.pi / 2, edge, endpoint=False)) ** 2
            envelope[:edge], envelope[-edge:] = ramp, ramp[::-1]
        weights[first:last] = np.maximum(weights[first:last], envelope)
    return weights


def unsafe_retained_dialogue(target, preserved, protected, rate):
    audible_target = np.any(np.abs(target) > 1e-4, axis=1)
    unsafe = []
    for row in preserved:
        try:
            first, last = sample_interval(row["source_interval"], len(target), rate)
        except (KeyError, TypeError, ValueError, OverflowError):
            unsafe.append({"id": row["id"], "reason": "invalid_source_interval"})
            continue
        if any(overlaps((first, last), span) for span in protected):
            unsafe.append({"id": row["id"], "reason": "overlaps_translated_dialogue"})
        elif audible_target[first:last].any():
            unsafe.append({"id": row["id"], "reason": "overlaps_target_waveform"})
    return unsafe


def save_mix(source_video, target, background, speech, output, duration, metadata, background_path=None, prepared_mix=None):
    samples = round(duration * SAMPLE_RATE)
    background, source_tail = fit_tail(background, samples)
    speech, target_tail = fit_tail(speech, samples)
    mixed, gain = mix_components(background, speech) if prepared_mix is None else prepared_mix
    drive_path = output / "target_speech_16k.wav"
    if drive_path.exists() and prepared_mix is None:
        raise FileExistsError(drive_path)
    if background_path is None:
        background_path = output / "source_background_48k.wav"
        write_audio(background_path, background, "FLOAT")
    speech_path = output / "target_speech_48k.wav"
    mixed_path = output / "mixed_48k.wav"
    write_audio(speech_path, speech, "FLOAT")
    write_audio(mixed_path, mixed, "PCM_16")
    speech_peak = float(np.max(np.abs(speech)))
    drive_gain = min(1.0, 0.98 / speech_peak) if speech_peak else 1.0
    temporary_drive = temporary_path(drive_path)
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-i", str(speech_path),
        "-af", f"volume={drive_gain:.12g}", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(temporary_drive),
    ], check=True)
    drive = sf.info(temporary_drive)
    if drive.frames != round(duration * 16000) or drive.samplerate != 16000 or drive.channels != 1:
        raise ValueError("Driving speech no longer matches the video frame grid")
    temporary_drive.replace(drive_path)

    metadata.update(source_background_tail=source_tail, target_speech_tail=target_tail,
                    mix_gain=gain, speech_drive_gain=drive_gain)
    result = {"source_video": str(source_video), "target_video": str(target),
              "duration": duration, "sample_rate": SAMPLE_RATE,
              "mixed_audio_path": str(mixed_path), "speech_drive_path": str(drive_path),
              "target_speech_path": str(speech_path), "source_background_path": str(background_path),
              "metadata": metadata}
    manifest = output / "audio_mix.json"
    write_json(manifest, result)
    print(manifest)
    return result


def mix_dialogue(source_manifest, dialogue_path, output_dir, duration, fade_seconds=.04):
    """Mix translations over the separated background and retain confirmed target-language speech."""
    source = json.loads(Path(source_manifest).read_text())
    dialogue = json.loads(Path(dialogue_path).read_text())
    if dialogue["audio_policy"] != "complete_dialogue":
        raise ValueError("Only complete_dialogue mixing is supported")
    if abs(source["duration"] - duration) > 1 / SAMPLE_RATE or abs(dialogue["duration"] - duration) > 1 / SAMPLE_RATE:
        raise ValueError("Source and dialogue must share the requested video duration")
    utterances = dialogue["utterances"]
    human = [row for row in utterances if row.get("human_speech", True)]
    preserved = [row for row in human if row.get("requires_translation") is False]
    translated = [row for row in human if row.get("requires_translation") is not False]
    request = {"source_manifest": str(Path(source_manifest).resolve()), "source_manifest_sha256": file_hash(source_manifest),
               "dialogue": str(Path(dialogue_path).resolve()), "dialogue_sha256": file_hash(dialogue_path),
               "duration": duration, "fade_seconds": fade_seconds, "audio_policy": "complete_dialogue",
               "recipe": 16}
    output, _, completed = resume_output(output_dir, "audio_mix.json", duration, request,
                                         ("preserved_original_48k.wav", "target_speech_48k.wav",
                                          "mixed_48k.wav", "target_speech_16k.wav"))
    if completed is not None:
        for key in ("mixed_audio_path", "speech_drive_path", "target_speech_path", "source_background_path"):
            if not Path(completed[key]).is_file():
                raise FileNotFoundError(completed[key])
        print(output / "audio_mix.json")
        return completed
    missing = [row["id"] for row in translated
               if row["status"] != "translated" or not (row.get("target_text") or "").strip()]
    missing.extend(row["id"] for row in preserved if row["status"] != "preserve_original"
                   or row.get("reason") != "source_already_in_target_language")
    if missing:
        write_json(output / "incomplete.json", {"status": "incomplete", "audio_policy": "complete_dialogue",
                                               "stage": "audio_mix", "missing_dialogue_ids": missing})
        raise RuntimeError(f"Cannot mix incomplete translated dialogue: {', '.join(missing)}")
    original = read_stereo(source["source_mix_path"])
    retained = read_stereo(source["source_background_path"])
    target = Path(dialogue["target_speech_path"]).resolve()
    speech = read_stereo(target)
    if len(original) != round(duration * SAMPLE_RATE) or retained.shape != original.shape or speech.shape != original.shape:
        raise ValueError("Original, background and translated speech must share the video sample grid")
    protected = translated_source_spans(translated, len(original), SAMPLE_RATE)
    unsafe = unsafe_retained_dialogue(speech, preserved, protected, SAMPLE_RATE)
    if unsafe:
        write_json(output / "incomplete.json", {"status": "incomplete", "audio_policy": "complete_dialogue",
                                               "stage": "audio_mix", "unsafe_preserved_dialogue": unsafe})
        ids = ", ".join(row["id"] for row in unsafe)
        raise RuntimeError(f"Cannot safely preserve original target-language dialogue: {ids}")
    if preserved:
        original_weight = retained_dialogue_weights(preserved, len(original), SAMPLE_RATE, fade_seconds)[:, None]
        retained = retained * (1 - original_weight) + original * original_weight
    source_dialogue = read_stereo(source["source_speech_path"]) if source.get("source_speech_path") else None
    if source_dialogue is not None and source_dialogue.shape != speech.shape:
        raise ValueError("Source and translated dialogue must share the video sample grid")
    audible_speech, dialogue_levels = match_translated_dialogue_level(speech, source_dialogue, translated)
    mixed, gain = mix_components(retained, audible_speech)
    # Report the delivered dialogue level, including any local peak reduction.
    nominal_peak = np.max(np.abs(retained.astype(np.float64) + audible_speech), axis=1)
    envelope = np.ones(len(speech), dtype=np.float64)
    np.divide(np.max(np.abs(mixed), axis=1), nominal_peak, out=envelope, where=nominal_peak > 1e-8)
    delivered_speech = audible_speech * np.minimum(envelope, 1.)[:, None]
    translated_by_id = {row["id"]: row for row in translated}
    for level in dialogue_levels:
        row = translated_by_id[level["id"]]
        first, last = sample_interval(row, len(speech), SAMPLE_RATE)
        actual = voiced_level(delivered_speech[first:last], SAMPLE_RATE)
        actual_loudness = dialogue_loudness(delivered_speech[first:last], SAMPLE_RATE,
                                           level["measurement_block_seconds"])
        level.update(delivered_active_rms=actual,
                     delivered_loudness_db=actual_loudness,
                     delivered_error_db=actual_loudness - level["source_loudness_db"]
                     if actual_loudness is not None else None)
    retained_path = output / "preserved_original_48k.wav"
    write_audio(retained_path, retained, "FLOAT")
    background_method = ("sam_residual_with_target_language_original_intervals" if preserved
                         else "sam_predicted_residual_full_timeline")
    matched_ids = {level["id"] for level in dialogue_levels}
    metadata = {"source_manifest": str(Path(source_manifest).resolve()), "dialogue": str(Path(dialogue_path).resolve()),
                "source_separation": source["metadata"], "source_mix_method": "decoded_original_mix",
                "source_background_method": background_method, "target_speech_method": "accepted_tts_only_no_target_separation",
                "accepted_replacement_ids": [row["id"] for row in translated],
                "preserved_target_language_ids": [row["id"] for row in preserved],
                "skipped_replacements": [
                    {"id": row["id"], "reason": row.get("reason", "non_linguistic_audio")}
                    for row in utterances
                    if not row.get("human_speech", True) or row.get("requires_translation") is False
                ],
                "audio_policy": "complete_dialogue", "audio_complete": True, "mix_gain": gain,
                "source_mask_fade_seconds": fade_seconds,
                "target_speech_gain": gain["global_gain"],
                "mix_gain_scope": "local_peaks_only",
                "background_balance": {"policy": "keep_separated_background_level", "min_gain_db": 0.},
                "dialogue_level_match": {"policy": "source_dialogue_loudness_v2", "utterances": dialogue_levels,
                                         "unmatched_ids": [row["id"] for row in translated
                                                           if row["id"] not in matched_ids]},
                "original_preservation_mode": "target_language_intervals_only",
                "limitations": [
                    "SAM residual may retain faint original speech or alter other sounds.",
                    "Only explicitly retained target-language dialogue is crossfaded into the separated background.",
                    "Peak limiting can reduce the local mix; sustained overload cannot retain both level and peak ceiling.",
                    "Short-window K-weighted levels are estimates; overlapping lines are not independently calibrated.",
                    "Recognized dialogue is translated or deliberately retained because it is already in the target language."]}
    result = save_mix(source["source_video"], target, retained, speech, output, duration, metadata, retained_path,
                      prepared_mix=(mixed, gain))
    (output / "incomplete.json").unlink(missing_ok=True)
    return result


def run_stage(*, source_manifest, dialogue, output_dir, duration, speech_fade_seconds=.04):
    return mix_dialogue(source_manifest, dialogue, output_dir, duration, speech_fade_seconds)
