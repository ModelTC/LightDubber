"""Media inspection helpers."""

import json
import subprocess


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path),
    ]))


def timeline_audio_filter(rate):
    """Reconstruct PCM on packet presentation times, including gaps and overlaps."""
    return f"aresample={rate}:async=1:first_pts=0:min_hard_comp=0.001"
