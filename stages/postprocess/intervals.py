"""Half-open intervals on the timeline of the delivered video."""

from collections import defaultdict
from itertools import groupby


def intervals(values, fps, *, reasons=False):
    rows = []
    for value, run in groupby(enumerate(values), key=lambda item: item[1]):
        if value:
            start = next(run)[0]
            end = max((i for i, _ in run), default=start) + 1
            row = {"start": start / fps, "end": end / fps}
            if reasons:
                row.update(value if isinstance(value, dict) else {"reason": value})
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
    coverage = defaultdict(set)
    visible = defaultdict(set)
    for job in plan["jobs"]:
        for uid in job.get("utterance_ids") or [job.get("utterance_id")]:
            if uid:
                rendered_job = job["action"] != "audio_only"
                coverage[uid].add(rendered_job)
                if rendered_job and job.get("person_id") and job.get("shot_id"):
                    visible[uid, job["person_id"]].add(job["shot_id"])

    for job in plan["jobs"]:
        if job["action"] == "audio_only":
            reason = job.get("reason", "")
            if reason not in {"no_safe_continuous_track", "missing_core_face_track", "no_target_match",
                              "unbound_speaker", "unresolved_speaker_audio_translated", "no_safe_edit_interval",
                              "protected_dialogue_overlap", "preserve_original_audio", "offscreen",
                              "shot_change", "occluded_face", "tracking_failed"}:
                reason = "mouth_edit_unavailable"
            if reason == "missing_core_face_track" and job.get("shot_id"):
                # A cut is observable. Occlusion and off-screen speech need explicit evidence.
                shots = visible.get((job.get("utterance_id"), job.get("person_id")))
                if shots:
                    reason = {"reason": reason, "context": "tracking_failed" if job["shot_id"] in shots else "shot_change"}
            for span in job.get("target_speech_intervals") or [job.get("target_interval") or job.get("source_interval")]:
                mark(span, reason)
    for span in rendered:
        mark(span, None)
    report = {"rendered": rendered, "audio_only": intervals(remaining, fps, reasons=True)}
    # Composition records disjoint pasted intervals, excluding padding used for inference.
    if "frames" in composition:
        report["total_frames"] = composition["frames"]
        report["rendered_frames"] = sum(round(r["end"] * fps) - round(r["start"] * fps) for r in rendered)
    accepted = plan.get("matching", {}).get("accepted_replacement_ids")
    if accepted is not None:
        report["lines"] = {
            "dubbed": len(accepted),
            "full": sum(coverage[uid] == {True} for uid in accepted),
            "partial": sum(len(coverage[uid]) == 2 for uid in accepted),
        }
    return report
