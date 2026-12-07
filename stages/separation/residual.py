"""Transcript-guided residual checks and localized dialogue removal.

ASR is evidence of recognizable source dialogue, not a speech-free certificate.
Only matching text triggers another separation; ambiguous recognition is logged.
"""

from difflib import SequenceMatcher
import re
import unicodedata

import numpy as np

from stages.postprocess.utils import SAMPLE_RATE, file_hash, write_audio, write_json

AUDIT_POLICY = "source_text_residual_local_refinement_v2"


def text_units(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.findall(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]|[^\W_]+", text)


def dialogue_match(source, recognized):
    expected, actual = text_units(source), text_units(recognized)
    matches = SequenceMatcher(None, expected, actual, autojunk=False).get_matching_blocks()
    count = sum(block.size for block in matches)
    characters = sum(len(unit) for block in matches for unit in actual[block.b:block.b + block.size])
    # A single incidental word on music/noise is not enough to remove audio.
    confirmed = count >= 2 and characters >= 4 and count / max(1, len(actual)) >= .5
    return {"matched_units": count, "matched_characters": characters, "confirmed": confirmed}


def audit_regions(plan, duration):
    regions = []
    parts = [part for row in plan["utterances"] if row["human_speech"]
             for part in row.get("source_parts") or [row] if part.get("human_speech", True)]
    for part in sorted(parts, key=lambda row: row["start"]):
        interval = part.get("source_interval", part)
        start, end = max(0., interval["start"] - .15), min(duration, interval["end"] + .15)
        language = part.get("source_language") or "auto"
        source_part = {"id": part["id"], "start": start, "end": end, "text": part["text"]}
        if (regions and start <= regions[-1]["end"] + .4 and end - regions[-1]["start"] <= 12
                and language == regions[-1]["language"]):
            region = regions[-1]
            region.update(end=max(end, region["end"]), text=region["text"] + " " + part["text"])
            region["source_ids"].append(part["id"])
            region["parts"].append(source_part)
        else:
            regions.append({"start": start, "end": end, "text": part["text"],
                            "language": language, "source_ids": [part["id"]], "parts": [source_part]})
    # Overlapping language regions must share a window so edits cannot undo each other.
    merged = []
    for region in regions:
        if merged and region["start"] < merged[-1]["end"]:
            previous = merged[-1]
            previous.update(end=max(previous["end"], region["end"]), language="auto",
                            text=previous["text"] + " " + region["text"])
            previous["source_ids"].extend(region["source_ids"])
            previous["parts"].extend(region["parts"])
        else:
            merged.append(region)
    return merged


def matching_intervals(region, recognized):
    """Map recognized source words back to their original dialogue intervals."""
    parts = region.get("parts") or [region]
    units, owners = [], []
    for index, part in enumerate(parts):
        tokens = text_units(part["text"])
        units.extend(tokens)
        owners.extend([index] * len(tokens))
    matches = SequenceMatcher(None, units, text_units(recognized), autojunk=False).get_matching_blocks()
    selected = {owners[index] for block in matches for index in range(block.a, block.a + block.size)}
    intervals = []
    for index in sorted(selected):
        part = parts[index]
        if intervals and part["start"] <= intervals[-1]["end"]:
            intervals[-1]["end"] = max(intervals[-1]["end"], part["end"])
        else:
            intervals.append({"start": part["start"], "end": part["end"]})
    return intervals


def interval_mask(region, intervals, samples):
    weights = np.zeros(samples, dtype=np.float32)
    origin = round(region["start"] * SAMPLE_RATE)
    for interval in intervals:
        start = max(0, round(interval["start"] * SAMPLE_RATE) - origin)
        end = min(samples, round(interval["end"] * SAMPLE_RATE) - origin)
        segment = np.ones(end - start, dtype=np.float32)
        fade = min(round(.04 * SAMPLE_RATE), len(segment) // 2)
        if fade:
            ramp = np.sin(np.linspace(0, np.pi / 2, fade)) ** 2
            segment[:fade], segment[-fade:] = ramp, ramp[::-1]
        weights[start:end] = np.maximum(weights[start:end], segment)
    return weights


class ResidualAuditor:
    def __init__(self, model_path, device):
        from stages.recognition.model import qwen_asr

        self.device = device
        self.model, self.processor = qwen_asr(model_path, device)

    def __call__(self, audio, region):
        return self.audit_batch([(audio, region)])[0]

    def audit_batch(self, requests):
        from scipy.signal import resample_poly
        from stages.recognition.model import TranscriptLimitError, asr_batch_size, recognize_batch, window_batches

        results = [None] * len(requests)
        by_language = {}
        for index, (audio, region) in enumerate(requests):
            power = np.mean(audio.astype(np.float64) ** 2, axis=0)
            rms = float(np.sqrt(max(power)))
            if rms < 1e-5:
                results[index] = {"status": "digital_silence", "text": "", "rms": rms,
                                  **dialogue_match(region["text"], "")}
                continue
            # Do not cancel phase-inverted stereo speech by averaging its channels.
            mono = resample_poly(audio[:, int(np.argmax(power))], 1, 3)
            by_language.setdefault(region["language"], []).append((index, mono, rms))

        for language, rows in by_language.items():
            def predict(batch):
                try:
                    return recognize_batch(self.model, self.processor, [row[1] for row in batch],
                                           language, max_new_tokens=256)
                except TranscriptLimitError:
                    # Preserve results for the other regions when one hypothesis exhausts its budget.
                    return [predict([row])[0] for row in batch] if len(batch) > 1 else [None]

            for (index, _, rms), parsed in window_batches(rows, asr_batch_size(self.device), predict):
                if parsed is None:
                    results[index] = {"status": "inconclusive_output_limit", "text": None, "rms": rms,
                                      "confirmed": False, "matched_units": None, "matched_characters": None}
                else:
                    text = parsed["transcription"]
                    results[index] = {"status": "recognized", "text": text, "rms": rms,
                                      **dialogue_match(requests[index][1]["text"], text)}
        return results

def refine_residual(background, session, auditor, regions, output, description, seed, first_pass, max_passes=2):
    """Recheck candidates before accepting edits; retain samples outside each region."""
    current = background.copy()
    requests = []
    for region in regions:
        start, end = round(region["start"] * SAMPLE_RATE), round(region["end"] * SAMPLE_RATE)
        requests.append((current[start:end], region))
    audit = (auditor.audit_batch(requests) if hasattr(auditor, "audit_batch")
             else [auditor(audio, region) for audio, region in requests])
    checks = [{**region, "before": result, "attempts": []} for region, result in zip(regions, audit, strict=True)]
    rounds = []
    for attempt in range(max_passes):
        pending = [check for check in checks
                   if (check["attempts"][-1]["after"] if check["attempts"] else check["before"])["confirmed"]]
        if not pending:
            break
        previous = current.copy()
        chunks = []
        for index, check in enumerate(pending):
            start, end = round(check["start"] * SAMPLE_RATE), round(check["end"] * SAMPLE_RATE)
            # One second of context on either side helps SAM distinguish voice from ambience.
            left, right = max(0, start - SAMPLE_RATE), min(len(current), end + SAMPLE_RATE)
            before = check["attempts"][-1]["after"] if check["attempts"] else check["before"]
            intervals = matching_intervals(check, before["text"])
            anchors = [["+", row["start"] - left / SAMPLE_RATE, row["end"] - left / SAMPLE_RATE]
                       for row in intervals]
            _, residual = session.separate(current[left:right], description, seed + attempt * len(regions) + index,
                                           anchors=anchors)
            candidate = residual[start - left:end - left].copy()
            weights = interval_mask(check, intervals, len(candidate))
            candidate = current[start:end] * (1 - weights[:, None]) + candidate * weights[:, None]
            after = auditor(candidate, check)
            before = check["attempts"][-1]["after"] if check["attempts"] else check["before"]
            accepted = (after["matched_characters"] is not None
                        and after["matched_characters"] < before["matched_characters"])
            check["attempts"].append({"after": after, "accepted": accepted, "intervals": intervals})
            if accepted:
                current[start:end] = candidate
            else:
                # A failed candidate is never relabelled clean or silently substituted.
                check["attempts"][-1]["after"] = before
                check["attempts"][-1]["rejected_candidate"] = after
            chunks.append({"start_sample": start, "end_sample": end,
                           "anchors": anchors, "accepted": accepted})
        directory = output / "passes" / f"{first_pass + attempt:02d}"
        directory.mkdir(parents=True, exist_ok=True)
        removed = previous - current
        artifacts = {}
        for name, values in (("speech", removed), ("background", current), ("removal", removed)):
            path = directory / f"{name}.wav"
            write_audio(path, values, "FLOAT")
            artifacts[name] = {"path": str(path), "sha256": file_hash(path)}
        rounds.append({"pass": first_pass + attempt, "seed": seed + attempt * len(regions),
                       "chunks": chunks, "outputs": artifacts, "policy": AUDIT_POLICY,
                       "speech_method": "accepted_residual_difference"})
        print(f"Residual audit: {len(pending)} matching regions, "
              f"{sum(chunk['accepted'] for chunk in chunks)} improved", flush=True)
        if not any(chunk["accepted"] for chunk in chunks):
            break
    for check in checks:
        check["final"] = check["attempts"][-1]["after"] if check["attempts"] else check["before"]
    report = {"policy": AUDIT_POLICY, "regions": checks,
              "remaining_matches": sum(check["final"]["confirmed"] for check in checks),
              "inconclusive_regions": sum(check["final"]["status"].startswith("inconclusive") for check in checks)}
    print(f"Residual audit completed: {report['remaining_matches']} matches remain, "
          f"{report['inconclusive_regions']} inconclusive regions", flush=True)
    write_json(output / "residual_audit.json", report)
    return current, rounds, report
