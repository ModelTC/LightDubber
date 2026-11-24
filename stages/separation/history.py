"""Serializable separation history, without loading an audio or model runtime."""

from copy import deepcopy
import json
from pathlib import Path


HISTORY_FIELDS = ("passes", "total_passes", "added_passes", "timeline", "clone_reference")


def read_manifest(path):
    return json.loads(path.read_text())


def separation_history(manifest_path, *, load_manifest=None):
    """Read cumulative rounds; a supplied loader controls access to every manifest.

    Older manifests number only their own rounds. Follow their parent references
    to reconstruct the same history that new manifests store directly.
    """
    load = load_manifest or read_manifest
    path = Path(manifest_path).resolve()
    pending, visited = [], set()
    history = {"passes": [], "clone_reference": None}
    previous = None
    while True:
        if path in visited:
            raise ValueError("Separation history contains a manifest cycle")
        visited.add(path)
        document = load(path)
        metadata = document["metadata"]
        if "total_passes" in metadata:
            history = {key: deepcopy(metadata[key]) for key in HISTORY_FIELDS}
            previous = metadata["outputs"]["background"]
            break
        pending.append((path, document))
        parent = metadata.get("source_manifest")
        if parent is None:
            break
        path = Path(parent["path"]).resolve()

    for path, document in reversed(pending):
        metadata = document["metadata"]
        if previous is None:
            previous = metadata["outputs"]["original"]
        rounds = metadata.get("passes")
        if rounds is None:
            # Recipe 3 produced one separation before per-round previews existed.
            rounds = [{"seed": metadata["chunks"][0]["seed"], "chunks": metadata["chunks"],
                       "outputs": {name: metadata["outputs"][name]
                                   for name in ("speech", "background", "removal")}}]
        for record in rounds:
            item = deepcopy(record)
            item.update({"pass": len(history["passes"]) + 1, "input": deepcopy(previous),
                         "manifest_path": str(path), "description": metadata["description"]})
            history["passes"].append(item)
            previous = item["outputs"]["background"]
        if history["clone_reference"] is None:
            history["clone_reference"] = {
                **metadata["outputs"]["speech"], "pass": 1, "manifest_path": str(path)}
        history.update({
            "total_passes": len(history["passes"]), "added_passes": len(rounds),
            "timeline": {"sample_rate": document["sample_rate"],
                         "samples": round(document["duration"] * document["sample_rate"]),
                         "channels": 2, "time_origin_seconds": 0.},
        })
        previous = metadata["outputs"]["background"]
    return history
