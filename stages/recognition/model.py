"""Local Transformers adapters for Qwen3 speech and Nemotron 3 diarization."""

import os
from functools import partial
from itertools import islice
from pathlib import Path

from runtime.models import get
from runtime.languages import SOURCE_LANGUAGES

from stages.recognition.alignment import (
    collapsed_phrases, displaced_phrase_candidates, realign_displaced_phrases, repair_word_times, verify_phrase_times,
)
from stages.recognition.alignment_text import prepare_alignment_text, restore_word_times
from stages.recognition.utils import (
    ASR_POLICY, MIXED_PREFIX_SECONDS, OVERLAP_SECONDS, SAMPLE_RATE, WINDOW_SECONDS,
    alignment_quality, anchored_words, detected_language, dominant_language,
    merge_window_words, missing_mixed_prefix, release, sentence_segments,
    speech_scripts, transcript_language, transcription_windows,
)


def load_recognizer(factory, path, device, dtype, **kwargs):
    from stages.checkpoints import is_packed

    if is_packed(path):
        from accelerate import init_empty_weights
        from transformers import AutoConfig
        from stages.fp8 import load_packed_model

        with init_empty_weights(include_buffers=False):
            model = factory.from_config(AutoConfig.from_pretrained(path, local_files_only=True), dtype=dtype, **kwargs)
        return load_packed_model(model, path, device)
    return factory.from_pretrained(path, local_files_only=True, dtype=dtype, **kwargs).to(device).eval()


def qwen_asr(model_path, device):
    import torch
    from transformers import AutoModelForMultimodalLM, AutoProcessor

    path = str(Path(model_path).resolve())
    dtype = "bfloat16" if device.startswith("cuda") else "float32"

    def load():
        processor = AutoProcessor.from_pretrained(path, local_files_only=True)
        model = load_recognizer(AutoModelForMultimodalLM, path, device, getattr(torch, dtype), attn_implementation="sdpa")
        if device.startswith("cuda") and os.getenv("LIGHTDUBBER_ASR_CUDA_GRAPH") == "1":
            from stages.recognition.decode import ASRDecodeGraph
            model.dubbing_decoder = ASRDecodeGraph(model)
        return model, processor

    return get(("qwen3_asr", path, device, dtype), load)


def nemotron3_model(model_path, device):
    import torch
    from transformers import AutoModelForAudioFrameClassification, AutoProcessor

    path = str(Path(model_path).resolve())
    dtype = "bfloat16" if device.startswith("cuda") else "float32"

    def load():
        processor = AutoProcessor.from_pretrained(path, local_files_only=True)
        model = load_recognizer(AutoModelForAudioFrameClassification, path, device, getattr(torch, dtype))
        return model, processor

    return get(("nemotron3", path, device, dtype), load)


class QwenForcedAligner:
    def __init__(self, model_path, device="cuda:0"):
        import torch
        from transformers import AutoModelForTokenClassification, AutoProcessor

        self.torch, self.device = torch, device
        path = str(Path(model_path).resolve())
        dtype = "bfloat16" if device.startswith("cuda") else "float32"

        def load():
            processor = AutoProcessor.from_pretrained(path, local_files_only=True)
            model = load_recognizer(AutoModelForTokenClassification, path, device, getattr(torch, dtype),
                                    attn_implementation="sdpa")
            return model, processor

        self.model, self.processor = get(("qwen3_aligner", path, device, dtype), load)

    def align(self, audio, text, language):
        return self.align_batch([(audio, text, language)])[0]

    def align_batch(self, requests):
        audios, texts, languages, word_groups = [], [], [], []
        for audio, text, language in requests:
            name = SOURCE_LANGUAGES[language]
            alignment_text, groups = prepare_alignment_text(
                text, language, partial(self.processor.split_words_for_alignment, language=name))
            audios.append(str(audio) if isinstance(audio, Path) else audio)
            texts.append(alignment_text)
            languages.append(name)
            word_groups.append(groups)
        inputs, word_lists = self.processor.prepare_forced_aligner_inputs(audio=audios, transcript=texts, language=languages)
        inputs = inputs.to(self.model.device, self.model.dtype)
        with self.torch.inference_mode():
            outputs = self.model(**inputs)
        stamps = self.processor.decode_forced_alignment(
            logits=outputs.logits, input_ids=inputs["input_ids"], word_lists=word_lists,
            timestamp_token_id=self.model.config.timestamp_token_id)
        return [restore_word_times([{"word": row["text"], "start": float(row["start_time"]),
                                     "end": float(row["end_time"])} for row in words], groups)
                for words, groups in zip(stamps, word_groups, strict=True)]

    def close(self):
        del self.model, self.processor
        release(self.torch, self.device)


class TranscriptLimitError(RuntimeError):
    """Recognition did not finish within the requested token budget."""


def asr_batch_size(device):
    return max(1, min(4, int(os.environ.get("LIGHTDUBBER_ASR_BATCH_SIZE", "4")))) if device.startswith("cuda") else 1


def recognize_qwen3(model, processor, clip, language, *, max_new_tokens=1024):
    return recognize_batch(model, processor, [clip], language, max_new_tokens=max_new_tokens)[0]


def recognize_batch(model, processor, clips, language, *, max_new_tokens=1024):
    import torch
    from stages.recognition.decode import ASRDecodeGraph

    request = {"audio": clips}
    if language != "auto":
        request["language"] = SOURCE_LANGUAGES[language]
    inputs = processor.apply_transcription_request(**request).to(model.device, model.dtype)
    with torch.inference_mode():
        graph = getattr(model, "dubbing_decoder", None)
        if graph is not None and len(clips) > 1 and len(clips) == asr_batch_size(str(model.device)):
            # Keep just one additional static cache per worker.
            batch_graph = getattr(model, "dubbing_batch_decoder", None)
            if batch_graph is None:
                batch_graph = model.dubbing_batch_decoder = ASRDecodeGraph(model, batch_size=len(clips))
            graph = batch_graph
        if graph is not None and graph.supports(inputs, max_new_tokens):
            generated = graph.generate(inputs, max_new_tokens)
        else:
            generated = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
            generated = generated[:, inputs["input_ids"].shape[1]:]
    if generated.shape[1] >= max_new_tokens:
        raise TranscriptLimitError("Qwen3-ASR reached its output limit; refusing a truncated transcript")
    return processor.decode(generated, return_format="parsed")


def window_batches(items, size, predict):
    import torch

    iterator = iter(items)
    while batch := list(islice(iterator, size)):
        try:
            predictions = predict(batch)
        except torch.cuda.OutOfMemoryError:
            if len(batch) == 1:
                raise
        else:
            yield from zip(batch, predictions, strict=True)
            continue
        # Release failed batch temporaries before retrying its original windows individually.
        torch.cuda.empty_cache()
        size = 1
        yield from window_batches(batch, size, predict)


def transcribe_qwen3(waveform, *, asr_model, align_model, language, device="cuda:0", turns=()):
    import torch

    source_language = language
    model, processor = qwen_asr(asr_model, device)

    batch_size = asr_batch_size(device)
    regions = transcription_windows(len(waveform) / SAMPLE_RATE, turns if source_language == "auto" else ())
    requests = ((r, waveform[round(r["start"] * SAMPLE_RATE):round(r["end"] * SAMPLE_RATE)]) for r in regions)
    clips = []
    try:
        def predict(batch):
            return recognize_batch(model, processor, [clip for _, clip in batch], source_language)

        for (region, clip), parsed in window_batches(requests, batch_size, predict):
            transcript = parsed["transcription"].strip()
            if not transcript:
                continue
            language = source_language
            if source_language == "auto":
                language = detected_language(parsed.get("language"))
                corrected = transcript_language(transcript, language)
                if corrected != language:
                    print(f"ASR language tag {language} conflicts with transcript script; retrying as {corrected}", flush=True)
                    corrected_text = recognize_qwen3(model, processor, clip, corrected)["transcription"].strip()
                    if not corrected_text:
                        raise ValueError(f"Qwen3-ASR returned no {corrected} transcript for "
                                         f"{region['start']:.2f}–{region['end']:.2f}s after correcting its {language} tag")
                    transcript = corrected_text
                    language = corrected
                probe_samples = round(MIXED_PREFIX_SECONDS * SAMPLE_RATE)
                if region["start"] == 0 and len(clip) > probe_samples and len(speech_scripts(transcript)) > 1:
                    probe = recognize_qwen3(model, processor, clip[:probe_samples], "auto")["transcription"]
                    prefix = missing_mixed_prefix(transcript, probe)
                    if prefix:
                        region = {**region, "prefix_probe_seconds": MIXED_PREFIX_SECONDS, "recovered_prefix": prefix}
                        transcript = f"{prefix} {transcript}"
            clips.append((region, clip, transcript, language))
    finally:
        del model, processor
        release(torch, device)

    language, language_counts = (dominant_language(clips) if source_language == "auto"
                                 else (source_language, {source_language: sum(len(row[2]) for row in clips)}))
    merged, recognized, joins, alignment_windows = [], [], [], []
    pending = []
    if clips:
        aligner = QwenForcedAligner(align_model, device)
        try:
            def align(batch):
                return aligner.align_batch([row[1:] for row in batch])

            for (region, clip, transcript, clip_language), raw in window_batches(clips, batch_size, align):
                offset = region["start"]
                diagnostic = {**region, "text": transcript, "raw_time_origin_seconds": offset,
                              "primary_raw_words": raw, "quality": alignment_quality(raw, transcript),
                              "backend": "qwen3_forced_aligner", "detected_language": clip_language}
                clock = [{**turn, "start": turn["start"] - offset, "end": turn["end"] - offset}
                         for turn in turns if turn["end"] > offset and turn["start"] < region["end"]]
                words, repairs = repair_word_times(raw, transcript, clip, clip_language, aligner.align, clock)
                diagnostic["timestamp_repairs"] = repairs
                diagnostic["displacement_candidates"] = displaced_phrase_candidates(words, clock, len(clip) / SAMPLE_RATE)
                pending.append((words, collapsed_phrases(words), clock, diagnostic))
        finally:
            aligner.close()
    verify = None
    if any(phrases or diagnostic["displacement_candidates"] for _, phrases, _, diagnostic in pending):
        verify = partial(recognize_qwen3, *qwen_asr(asr_model, device))
    verification_aligner = (QwenForcedAligner(align_model, device)
                            if any(diagnostic["displacement_candidates"] for _, _, _, diagnostic in pending) else None)
    previous_end = 0
    try:
        for (region, clip, transcript, clip_language), (words, phrases, clock, diagnostic) in zip(clips, pending):
            if diagnostic["displacement_candidates"]:
                words, verified = realign_displaced_phrases(
                    words, diagnostic["displacement_candidates"], clip, clip_language, verify,
                    verification_aligner.align)
                diagnostic["verified_displacements"] = verified
                phrases = collapsed_phrases(words)
            if phrases:
                words, verified = verify_phrase_times(words, phrases, clip, clip_language, clock, verify)
                diagnostic["verified_phrases"] = verified
            offset = region["start"]
            absolute = [{**word, "start": word["start"] + offset, "end": word["end"] + offset} for word in words]
            for word in absolute:
                if "alignment_repair" in word:
                    word["alignment_repair"] = [offset, word["alignment_repair"]]
            words = [{**word, "window_language": clip_language} for word in anchored_words(absolute, transcript)]
            alignment_windows.append({**diagnostic, "final_words": words})
            if region["start"] < previous_end:
                merged, method = merge_window_words(merged, words, region["start"], previous_end)
                joins.append({"start": region["start"], "end": previous_end, "method": method})
            else:
                merged.extend(words)
            previous_end = region["end"]
            recognized.append({"start": region["start"], "end": region["end"], "text": transcript,
                               "language": clip_language})
    finally:
        if verification_aligner is not None:
            verification_aligner.close()
        if verify is not None:
            del verify
            release(torch, device)
    aligned = sentence_segments(merged, "".join(word["word"] for word in merged))
    return {"language": language, "language_probability": None, "detected_language_counts": language_counts,
            "asr_segments": recognized,
            "aligned_segments": aligned, "window_joins": joins, "alignment_windows": alignment_windows,
            "models": {"asr": {"backend": "qwen3", "model": asr_model, "device": device,
                               "recognition_policy": ASR_POLICY, "window_seconds": WINDOW_SECONDS,
                               "overlap_seconds": OVERLAP_SECONDS, "vad_filter": False,
                               "confidence_available": False},
                       "alignment": {"backend": "qwen3_forced_aligner",
                                     "model": align_model, "device": device}}}


def diarize_nemotron3(waveform, duration, *, model_path, device="cuda:0"):
    import torch

    model, processor = nemotron3_model(model_path, device)
    try:
        inputs = processor(waveform, sampling_rate=SAMPLE_RATE).to(model.device, dtype=model.dtype)
        with torch.inference_mode():
            logits = model(**inputs).logits
        detected = processor.extract_speaker_dict(logits, inputs.attention_mask)[0]
        segments = [{"start": max(0.0, float(row["Start"])), "end": min(duration, float(row["End"])),
                     "speaker_id": f"speaker_{row['Speaker']}"} for row in detected
                    if min(duration, float(row["End"])) > max(0.0, float(row["Start"]))]
        segments.sort(key=lambda row: (row["start"], row["end"], row["speaker_id"]))
        return {"diarization": segments, "models": {"diarization": {"backend": "hf_nemotron3",
                "model": model_path, "max_speakers": 8, "device": device}}}
    finally:
        del model, processor
        release(torch, device)
