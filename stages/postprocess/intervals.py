"""Half-open intervals on the timeline of the delivered video."""

from itertools import groupby


def intervals(values, fps, *, reasons=False):
    rows = []
    for value, run in groupby(enumerate(values), key=lambda item: item[1]):
        if value:
            start = next(run)[0]
            end = max((i for i, _ in run), default=start) + 1
            row = {"start": start / fps, "end": end / fps}
            if reasons:
                row["reason"] = value
            rows.append(row)
    return rows


def lip_report(composition, plan, cues):
    fps = plan["fps"]
    rendered = composition["rendered"]
    remaining = [None] * min(plan["frames"], round(composition["duration"] * fps))

    def mark(span, reason):
        if span:
            for i in range(max(0, round(span["start"] * fps)), min(len(remaining), round(span["end"] * fps))):
                remaining[i] = reason

    for span in cues or plan.get("speech_intervals", []):
        mark(span, "unmatched_speaker_or_face")
    for job in plan["jobs"]:
        if job["action"] == "audio_only":
            reason = job.get("reason", "")
            if reason not in {"no_safe_continuous_track", "missing_core_face_track", "no_target_match",
                              "unbound_speaker", "unresolved_speaker_audio_translated", "no_safe_edit_interval",
                              "protected_dialogue_overlap", "preserve_original_audio"}:
                reason = "mouth_edit_unavailable"
            for span in job.get("target_speech_intervals") or [job.get("target_interval") or job.get("source_interval")]:
                mark(span, reason)
    for span in rendered:
        mark(span, None)
    return {"rendered": rendered, "audio_only": intervals(remaining, fps, reasons=True)}
