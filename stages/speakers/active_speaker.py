"""UniTalk-LoCoNet: score a tracked face against original audio and nearby faces."""

import random
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from typing import NamedTuple

import cv2
import numpy as np
import torch
from scipy.ndimage import uniform_filter1d
from stages.speakers.models.loconet import mel_features, audio_config

ASD_POLICY = "unitalk_loconet_tight_context3_v1"
MAX_WINDOW_FRAMES = 500
CONTEXT_FRAMES = 25


def context_tracks(target, tracks, center):
    """Official validation layout: target first, then repeat context up to 3 faces."""
    candidates = [track for track in sorted(tracks, key=lambda item: item["id"])
                  if track["id"] != target["id"] and track["shot_id"] == target["shot_id"]
                  and center in track["frames"]]
    rng = random.Random(42)
    rng.shuffle(candidates)
    selected = [target, *candidates[:2]]
    while len(selected) < 3:
        selected.append(rng.choice(selected[1:] or selected))
    return selected


def context_pixels_batch(windows, frame_dir, executor):
    """Decode each shared source frame once and fill all requesting face slots."""
    output = []
    requests = defaultdict(list)
    for selected, frames in windows:
        pixels = np.zeros((3, len(frames), 112, 112), dtype=np.uint8)
        output.append(pixels)
        faces = {}
        for slot, track in enumerate(selected):
            key = track["id"]
            if key not in faces:
                raw = np.asarray(track["bboxes"])
                boxes = np.stack([np.interp(frames, track["frames"], raw[:, axis]) for axis in range(4)], axis=1)
                visible = np.ones(len(frames), dtype=bool) if slot == 0 else np.isin(frames, track["frames"])
                faces[key] = (np.rint(boxes).astype(int), visible, [])
            faces[key][2].append(slot)
        for i, frame in enumerate(frames):
            requests[frame].append((i, pixels, faces))

    def fill(frame):
        image = cv2.imread(str(frame_dir / f"{frame:07d}.jpg"))
        if image is None:
            raise OSError(f"Missing analysis frame {frame}")
        crops = {}
        for i, pixels, faces in requests[frame]:
            for key, (boxes, visible, slots) in faces.items():
                if not visible[i]:
                    continue
                if key not in crops:
                    x1, y1, x2, y2 = boxes[i]
                    crop = image[max(0, y1):min(image.shape[0], y2), max(0, x1):min(image.shape[1], x2)]
                    if not crop.size:
                        raise ValueError(f"Empty face crop: {key} at frame {frame}")
                    crops[key] = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (112, 112))
                pixels[slots, i] = crops[key]

    for _ in executor.map(fill, requests):
        pass
    return output


def audio_features(waveform, frames):
    """Match LoCoNet's PCM16 log-mel preprocessing, with 4 audio frames per frame."""
    if waveform.ndim != 1 or waveform.dtype != np.int16:
        raise ValueError("UniTalk-LoCoNet requires mono 16-kHz PCM16 original audio")
    start, needed = int(frames[0]) * 640, len(frames) * 640 + 240
    audio = waveform[start:start + needed]
    audio = np.pad(audio, (0, max(0, needed - len(audio))))
    features = mel_features.log_mel_spectrogram(
        audio, audio_sample_rate=16000, log_offset=audio_config.LOG_OFFSET,
        window_length_secs=audio_config.STFT_WINDOW_LENGTH_SECONDS,
        hop_length_secs=audio_config.STFT_HOP_LENGTH_SECONDS,
        num_mel_bins=audio_config.NUM_MEL_BINS, lower_edge_hertz=audio_config.MEL_MIN_HZ,
        upper_edge_hertz=audio_config.MEL_MAX_HZ)
    count = len(frames) * 4
    if len(features) < count:
        features = np.pad(features, ((0, count - len(features)), (0, 0)), mode="wrap")
    return features[:count]


def inference_windows(length, max_frames=MAX_WINDOW_FRAMES, context=CONTEXT_FRAMES):
    """Keep short tracks intact; bound long-track attention without dropping frames."""
    core = length if length <= max_frames else max_frames - 2 * context
    for first in range(0, length, core):
        last = min(length, first + core)
        yield first, last, max(0, first-context), min(length, last+context)


class ScoreWindow(NamedTuple):
    track: dict
    first: int
    last: int
    left: int
    selected: list
    frames: np.ndarray


def window_batches(windows):
    batch = []
    packed_frames = 0
    for window in sorted(windows, key=lambda w: (len(w.frames), w.frames[0])):
        # The spatial frontend packs three face slots per window and inserts
        # two zero frames between windows to isolate the temporal convolution.
        size = 3 * len(window.frames)
        if batch and (len(batch) == 4 or packed_frames + 2 + size > 3 * MAX_WINDOW_FRAMES):
            yield batch
            batch = []
            packed_frames = 0
        packed_frames += size + (2 if batch else 0)
        batch.append(window)
    if batch:
        yield batch


@torch.inference_mode()
def score_tracks(targets, tracks, model, classifier, waveform, frame_dir, device):
    """Score bounded batches of independent windows and yield completed tracks."""
    dtype = next(model.parameters()).dtype
    pending, logits, remaining = [], {}, {}
    for track in targets:
        origin = track["frames"][0]
        length = track["frames"][-1] - origin + 1
        logits[track["id"]] = np.empty((length, 2), dtype=np.float32)
        track["asd_windows"] = []
        for first, last, left, right in inference_windows(length):
            frames = np.arange(origin + left, origin + right)
            selected = context_tracks(track, tracks, int(frames[len(frames)//2]))
            track["asd_windows"].append({"first_frame": int(frames[0]), "end_frame": int(frames[-1])+1,
                                         "context_tracks": [row["id"] for row in selected]})
            pending.append(ScoreWindow(track, first, last, left, selected, frames))
        remaining[track["id"]] = len(track["asd_windows"])

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="face-crops") as executor:
        for batch in window_batches(pending):
            pixels = context_pixels_batch([(w.selected, w.frames) for w in batch], frame_dir, executor)
            visual = model.forward_visual_windows([torch.as_tensor(p, dtype=dtype, device=device) for p in pixels])
            for length, rows in groupby(enumerate(batch), key=lambda row: len(row[1].frames)):
                rows = list(rows)
                audio = {}
                for _, window in rows:
                    frames = window.frames
                    if frames[0] not in audio:
                        audio[frames[0]] = audio_features(waveform, frames)
                features = np.stack([audio[w.frames[0]] for _, w in rows])
                a = model.forward_audio_frontend(torch.as_tensor(features, dtype=dtype, device=device)[:, None])
                v = model.forward_visual_temporal(torch.cat([visual[i] for i, _ in rows]))
                a, v = model.forward_cross_attention(a.repeat_interleave(3, dim=0), v)
                output = model.forward_audio_visual_backend(a, v, len(rows), 3)
                scores = classifier(output).reshape(len(rows), 3, length, 2)[:, 0].cpu().numpy()
                for (_, window), score in zip(rows, scores):
                    track, first, last, left, _, _ = window
                    key = track["id"]
                    logits[key][first:last] = score[first-left:last-left]
                    remaining[key] -= 1
                    if remaining[key] == 0:
                        values = logits.pop(key)
                        if not np.isfinite(values).all():
                            raise ValueError(f"Non-finite UniTalk-LoCoNet output: {key}")
                        smooth = uniform_filter1d(values, size=5, axis=0, mode="nearest")
                        positions = np.asarray(track["frames"]) - track["frames"][0]
                        track.update(asd_scores=smooth[positions, 1].tolist(), asd_status="scored",
                                     asd_probability=torch.from_numpy(smooth[positions]).softmax(-1)[:, 1].tolist())
                        yield track


def score_track(track, tracks, model, classifier, waveform, frame_dir, device):
    """Score one target with the same window policy used for a group of tracks."""
    list(score_tracks([track], tracks, model, classifier, waveform, frame_dir, device))
