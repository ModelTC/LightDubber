"""Build the existing TBDub render contract from a video and one replacement soundtrack."""

from contextlib import ExitStack
from itertools import groupby
from pathlib import Path
import subprocess

import cv2
import numpy as np
import webrtcvad

from stages.postprocess.intervals import intervals as time_spans
from runtime.models import is_enabled
from runtime.utils import read_json, write_json
from stages.lipsync.crop import bound_face_box, detect_landmarks
from stages.lipsync.model import load_landmarker
from stages.lipsync.plan import MAX_VISUAL_WINDOW_SECONDS
from stages.lipsync.speaker_binding import bind_replacement, turn_frames
from stages.lipsync.timeline import roi_records, write_drive


def active_frames(samples):
    # WebRTC accepts 20 ms packets. Two packets share one normalized video frame.
    vad = webrtcvad.Vad(2)
    packets = samples.reshape(-1, 320)
    voiced = [vad.is_speech(packet.tobytes(), 16000) for packet in packets]
    return np.asarray(voiced).reshape(-1, 2).any(axis=1)


def confirm_ambiguous_tracks(video, visible, speech, landmarker):
    """Cross-check competing face tracks with the existing facial landmark model."""
    ambiguous = [i for i, faces in enumerate(visible) if speech[i] and len(faces) > 1]
    if not ambiguous:
        return set()

    confirmed = set()
    with ExitStack() as resources:
        model = load_landmarker(landmarker)
        if not is_enabled():
            resources.enter_context(model)
        capture = cv2.VideoCapture(video)
        resources.callback(capture.release)
        capture.set(cv2.CAP_PROP_POS_FRAMES, ambiguous[0])
        for i in range(ambiguous[0], ambiguous[-1] + 1):
            if not capture.grab():
                # Leave competing detections in place when the evidence is incomplete.
                return set()
            faces = visible[i]
            if not speech[i] or len(faces) < 2 or all(track in confirmed for track, _ in faces):
                continue
            ok, pixels = capture.retrieve()
            if not ok:
                return set()
            height, width = pixels.shape[:2]
            for track, bbox in faces:
                if track in confirmed:
                    continue
                box = bound_face_box({"bbox": bbox}, width, height)
                if detect_landmarks(model, pixels, box) is not None:
                    confirmed.add(track)
    return confirmed


def visible_windows(vision, speech, landmarker=None):
    """Keep pauses inside a visible face track; break at cuts or uncertain faces."""
    visible = [[] for _ in range(vision["frames"])]
    for track in vision["tracks"]:
        for frame, bbox in zip(track["frames"], track["bboxes"]):
            visible[frame].append((track["id"], bbox))
    if landmarker is not None:
        confirmed = confirm_ambiguous_tracks(vision["video_path"], visible, speech, landmarker)
        for i, faces in enumerate(visible):
            if len(faces) > 1:
                visible[i] = [face for face in faces if face[0] in confirmed] or faces
    keys = [faces[0][0] if len(faces) == 1 else None for faces in visible]
    for track, group in groupby(enumerate(keys), key=lambda item: item[1]):
        if track is not None:
            records = [{"frame": i, "bbox": visible[i][0][1], "observed": True} for i, _ in group]
            yield from timed_windows(records, speech, vision["fps"])


def timed_windows(records, speech, fps):
    """Keep audio context through pauses within a continuous visual track."""
    limit = int(MAX_VISUAL_WINDOW_SECONDS * fps)
    for _, group in groupby(enumerate(records), key=lambda item: item[1]["frame"] - item[0]):
        continuous = [record for _, record in group]
        for offset in range(0, len(continuous), limit):
            window = continuous[offset:offset + limit]
            start, end = window[0]["frame"], window[-1]["frame"] + 1
            intervals = []
            for voiced, voiced_frames in groupby(range(start, end), key=speech.__getitem__):
                if voiced:
                    span = list(voiced_frames)
                    intervals.append({"start": span[0] / fps, "end": (span[-1] + 1) / fps})
            if intervals:
                yield start, end, window, intervals


def speaker_windows(vision, identity, target_labels, target_to_person):
    people = {}
    for track in vision["tracks"]:
        person = identity["track_to_person"][track["id"]]
        people.setdefault(person, []).append({**track, "person_id": person})
    # Keep the same identity through short detection gaps and across cuts.
    # roi_records only interpolates between observed anchors in the same shot.
    for person, tracks in people.items():
        speech = [target_to_person.get(label) == person for label in target_labels]
        if not any(speech):
            continue
        for shot in vision["shots"]:
            start, end = shot["start_frame"], shot["end_frame"]
            if not any(speech[start:end]):
                continue
            records = roi_records({"tracks": tracks}, person, shot["id"], start, end)
            for window in timed_windows(records, speech, vision["fps"]):
                yield f"{person}_{shot['id']}", *window, person


def first_visible_person(vision, identity):
    """Choose a stable solo entrance before any ambiguous introduction."""
    track_to_person = identity["track_to_person"]
    if len(people := set(track_to_person.values())) == 1:
        return next(iter(people))

    minimum = vision.get("settings", {}).get("min_track_frames", 10)
    visible = [set() for _ in range(vision["frames"])]
    for track in vision["tracks"]:
        if len(track["frames"]) >= minimum:
            for frame in track["frames"]:
                visible[frame].add(track_to_person[track["id"]])
    for people, group in groupby(visible):
        if len(people) > 1:
            return None
        if people and sum(1 for _ in group) >= minimum:
            return next(iter(people))
    return None


def run_stage(*, vision, audio, output, landmarker=None, identity=None, diarization=None, cues=None):
    vision, output = read_json(vision), Path(output)
    frames, fps = vision["frames"], vision["fps"]
    duration = frames / fps
    decoder = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(audio), "-map", "0:a:0"]
    raw = subprocess.check_output(decoder + ["-t", str(duration), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"])
    mono = np.frombuffer(raw, dtype="<i2")
    expected = frames * 640
    if not len(mono):
        raise ValueError("Target audio contains no decodable samples")
    mono = np.pad(mono[:expected], (0, max(0, expected - len(mono))))
    soundtrack = output.parent / "soundtrack.wav"
    subprocess.run(decoder + ["-af", "apad", "-t", str(duration), "-c:a", "pcm_s24le", str(soundtrack)], check=True)
    drives = output.parent / "drives"
    drives.mkdir(exist_ok=True)
    binding = None
    turns = read_json(diarization) if diarization is not None else {"source": [], "target": []}
    identity = read_json(identity) if identity is not None else None
    if cues:
        turns["target"] = [dict(start=c["start"], end=c["end"], speaker_id=str(i)) for i, c in enumerate(cues)]
    match_speakers = identity is not None and bool(turns["source"])
    if cues or (match_speakers and turns["target"]):
        speech = np.zeros(frames, dtype=bool)
        for turn in turns["target"]:
            speech[turn_frames(turn, frames, fps)] = True
    else:
        speech = active_frames(mono)
    if match_speakers:
        if turns["target"]:
            labels, people, binding = bind_replacement(vision, identity, turns, timed=bool(cues))
            windows = speaker_windows(vision, identity, labels, people)
        else:
            windows = ()
            binding = {"unmatched_target_speakers": []}
        binding["mode"] = "timeline_speaker_binding"
    else:
        if identity is None:
            windows = ((None, *window, None) for window in visible_windows(vision, speech, landmarker))
        elif (person := first_visible_person(vision, identity)) is not None:
            labels = ["replacement" if voiced else None for voiced in speech]
            windows = speaker_windows(vision, identity, labels, {"replacement": person})
            binding = {"mode": "first_visible_person", "person_id": person, "unmatched_target_speakers": []}
        else:
            windows = ()
            binding = {"mode": "speaker_selection_required", "unmatched_target_speakers": []}
    covered = np.zeros(frames, dtype=bool)
    jobs = []
    for track, start, end, records, intervals, person in windows:
        job_id = f"lip_{start}_{end}" if track is None else f"lip_{track}_{start}_{end}"
        job = dict(id=job_id, action="tbdub", roi_mode="landmarks", roi_records=records,
                   start_frame=start, end_frame=end, edit_start_frame=start, edit_end_frame=end,
                   source_interval=None, target_speech_intervals=intervals, drive_guard_seconds=0,
                   edit_starts_at_shot_cut=False, edit_ends_at_shot_cut=False)
        path = drives / (job["id"] + ".wav")
        temporary = path.with_suffix(".partial.wav")
        temporary.unlink(missing_ok=True)
        if person is not None:
            job["person_id"] = person
        write_drive(temporary, mono, job, fps, speech_only=person is not None, guard_seconds=0)
        temporary.replace(path)
        for interval in intervals:
            covered[round(interval["start"] * fps):round(interval["end"] * fps)] = True
        job["drive_audio_path"] = str(path)
        jobs.append(job)
    plan = {"output_mode": "lipsync", "source_video": vision["video_path"], "target_audio_path": str(soundtrack),
            "fps": fps, "frames": frames, "jobs": jobs, "timed": bool(cues) or match_speakers,
            "speech_intervals": time_spans(speech, fps)}
    if binding is not None:
        binding["skipped_speech_frames"] = int(np.sum(np.asarray(speech) & ~covered))
        plan["speaker_binding"] = binding
    write_json(output, plan)
