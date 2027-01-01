"""Owner-scoped previews of artifacts emitted by trusted node implementations."""

import hashlib
import json
import mimetypes
import threading
from collections import OrderedDict
from pathlib import Path

from runtime.progress import activity
from studio.review import binding_warnings, node_summary

_INDEXES = OrderedDict()
_INDEX_LOCK = threading.Lock()
_INDEX_LIMIT = 8
_SUMMARIES = OrderedDict()
_SUMMARY_LIMIT = 512

class MissingPreview(ValueError):
    """A previous output is missing or outside this workflow's media scope."""


def read_object(path):
    if path.is_file():
        return json.loads(path.read_text())
    return {}


class RunArtifacts:
    def __init__(self, store, workflow_id, run_id):
        self.directory = store.run_directory(workflow_id, run_id)
        self.root = store.directory(workflow_id).resolve()
        self.imported = store.uploads.output(workflow_id) if (self.root / "translation.json").is_file() else None
        self.prefix = f"/api/studio/workflows/{workflow_id}/runs/{run_id}"
        self.request = read_object(self.directory / "request.json")
        self.sources = {str(Path(p).resolve()) for p in self.request.get("sources", {}).values()}
        self.paths = {}
        self.artifact_ids = {}

    def register(self, value, detail=False):
        if not isinstance(value, str):
            return None
        path = Path(value)
        if not path.is_absolute():
            return None
        path = path.resolve()
        if not (path.is_relative_to(self.root) or str(path) in self.sources or
                self.imported and path.is_relative_to(self.imported)) or not path.is_file():
            return None
        identity = hashlib.sha256(str(path).encode()).hexdigest()[:24]
        self.paths[identity] = path
        self.artifact_ids[value] = identity
        media_type = mimetypes.guess_type(path.name)[0] or (
            "video/mp4" if str(path) in self.sources else "application/octet-stream"
        )
        kind = "json" if path.suffix == ".json" else media_type.split("/")[0]
        attempt = next((parent for parent in path.parents if parent.name.startswith("attempt-")), None)
        item = {
            "id": identity,
            "name": path.name,
            "label": str(path.relative_to(attempt)) if attempt else path.name,
            "kind": kind,
            "url": f"{self.prefix}/artifacts/{identity}",
            "size": path.stat().st_size,
        }
        if detail and path.suffix == ".json" and path.stat().st_size <= 4 * 1024**2:
            item["data"] = read_object(path)
        return item

    def collect(self, value, result):
        if isinstance(value, dict):
            for child in value.values():
                self.collect(child, result)
        elif isinstance(value, list):
            for child in value:
                self.collect(child, result)
        else:
            item = self.register(value)
            if item and item["id"] not in result:
                result[item["id"]] = item
                if item["kind"] == "json":
                    self.collect(read_object(self.paths[item["id"]]), result)

    def manifest(self, path):
        item = self.register(str(path))
        if not item or item["kind"] != "json":
            raise MissingPreview("该结果文件不可用，可重新运行此节点生成预览")
        return read_object(self.paths[item["id"]])

    def port(self, value, detail=False):
        if isinstance(value, str) and Path(value).is_absolute():
            return self.register(value, detail=detail)
        return value

    def separation_preview(self, path):
        from stages.separation.history import separation_history

        history = separation_history(path, load_manifest=self.manifest)
        rounds = [
            {
                "number": item["pass"],
                "tracks": {
                    role: self.register(record["path"])
                    for role, record in {"input": item["input"], **item["outputs"]}.items()
                },
            }
            for item in history["passes"]
        ]
        return {"rounds": rounds, "added": history["added_passes"]}

    def frame_url(self, video, time):
        return f"{self.prefix}/frame?artifact={video['id']}&time={time:.6f}"

    def render_previews(self, doc):
        video = self.register(doc.get("source_video"))
        fps = doc.get("fps")
        previews = {}
        for job in doc.get("jobs", []):
            if job.get("status") != "complete" or not job.get("frame_directory"):
                continue
            first, last = job["start_frame"], job["end_frame"]
            if first >= last:
                continue
            # PNG numbering starts at the full model window, including its context.
            frame = (job.get("edit_start_frame", first) + job.get("edit_end_frame", last) - 1) // 2
            image = self.register(str(Path(job["frame_directory"]) / f"{frame - first:06d}.png"))
            if image:
                preview = {"frame_index": frame, "frame": image, "source": video}
                if video and fps:
                    preview["source_frame_url"] = self.frame_url(video, frame / fps)
                previews[job["id"]] = preview
        return previews

    def comparison(self, outputs):
        report = self.register(outputs.get("report"))
        if not report:
            return None
        marker = self.register(str(self.paths[report["id"]].with_name("compose.json")))
        if marker:
            doc = read_object(self.paths[marker["id"]])
            if doc.get("status") == "complete" and doc.get("video") == outputs.get("video"):
                return self.register(doc.get("comparison"))
        return None

    def summary(self, kind, outputs):
        if kind == "SourceVideo" and outputs.get("video"):
            return {"result_summary": "原片已就绪" if self.register(outputs["video"]) else "原片文件不可用"}
        document = next((self.register(v) for v in outputs.values()
                         if isinstance(v, str) and v.endswith(".json")), None)
        if not document:
            return {"result_summary": "结果文件不可用，可重新运行此节点"} if outputs else {}
        path = self.paths[document["id"]]
        stat = path.stat()
        key = (str(self.root), kind, str(path), stat.st_ino, stat.st_mtime_ns, stat.st_size)
        with _INDEX_LOCK:
            cached = _SUMMARIES.get(key)
            if cached is not None:
                _SUMMARIES.move_to_end(key)
        if cached is None:
            try:
                cached = node_summary(kind, read_object(path), self.manifest, path)
            except MissingPreview as error:
                return {"result_summary": str(error)}
            with _INDEX_LOCK:
                _SUMMARIES[key] = cached
                if len(_SUMMARIES) > _SUMMARY_LIMIT:
                    _SUMMARIES.popitem(last=False)
        label, sample = cached
        summary = {"result_summary": label} if label else {}
        if sample:
            item = dict(sample)
            video = self.register(item.pop("video"))
            if video:
                item["frame_url"] = self.frame_url(video, item["frame_time"])
            summary["binding_sample"] = item
        return summary

    def snapshot(self, row=None):
        state = read_object(self.directory / "result.json") or read_object(self.directory / "progress.json")
        if row and row["status"] in {"canceled", "failed", "interrupted"}:
            for node in state.get("nodes", {}).values():
                if node["status"] == "running":
                    node["status"] = row["status"]
        return state

    def language_required(self):
        state = self.snapshot()
        if "translation_skipped" in state:
            return state["translation_skipped"]
        # Older reviews ran all the way to the mix even when every line was kept.
        outputs = state.get("nodes", {}).get("translation_edit", {}).get("outputs", {})
        if not outputs.get("translation"):
            return False
        try:
            rows = self.manifest(outputs["translation"]).get("utterances", [])
        except (MissingPreview, OSError, json.JSONDecodeError):
            return False
        speech = [row for row in rows if row.get("human_speech", True)]
        return bool(speech) and all(
            row.get("status") == "preserve_original" and row.get("reason") == "source_already_in_target_language"
            and not row.get("target_text") and not row.get("manual_translation") for row in speech
        )

    def node(self, row, node_id):
        nodes = self.snapshot(row).get("nodes", {})
        if node_id not in nodes:
            return None
        node = nodes[node_id]
        artifacts = {}
        outputs = {}
        for port, value in node.get("outputs", {}).items():
            outputs[port] = self.port(value, detail=True)
            self.collect(value, artifacts)
        graph = json.loads(row["graph"])
        inputs = {}
        for edge in graph["edges"]:
            if edge["target"] == node_id:
                value = nodes.get(edge["source"], {}).get("outputs", {}).get(edge["source_port"])
                inputs[edge["target_port"]] = self.port(value, detail=True)
                self.collect(value, artifacts)
        log = self.register(node.get("log"))
        previews = {}
        node_type = next((item["type"] for item in graph.get("nodes", []) if item["id"] == node_id), None)
        if node_type in {"Separation", "RefineSeparation"} and outputs.get("audio"):
            try:
                previews["separation_preview"] = self.separation_preview(node["outputs"]["audio"])
            except MissingPreview as error:
                previews["preview_notice"] = str(error)
        media_input = inputs.get("media")
        if isinstance(media_input, dict) and media_input.get("kind") == "json":
            media = media_input.get("data") or self.manifest(self.paths[media_input["id"]])
            previews["preview_video"] = self.register(media.get("working_video"))
            previews["preview_audio"] = self.register(media.get("analysis_audio"))
        if node_type == "TBDub" and outputs.get("render"):
            descriptor = outputs["render"]
            manifest = descriptor.get("data") or self.manifest(node["outputs"]["render"])
            previews["render_previews"] = self.render_previews(manifest)
        if node_type == "Compose":
            previews["comparison_video"] = self.comparison(node.get("outputs", {}))
        # Face boxes and frame indices refer to the analysis video on the 25 fps timeline.
        for port in ("media", "plan", "translation"):
            item = outputs.get(port)
            if not isinstance(item, dict) or item.get("kind") != "json":
                continue
            document = item.get("data") or self.manifest(node["outputs"][port])
            if port == "translation" and document.get("source_plan"):
                try:
                    document = self.manifest(document["source_plan"])
                except MissingPreview as error:
                    previews["preview_notice"] = str(error)
                    continue
            if port == "plan" and node_type in {"SpeakerBinding", "FaceEdit", "DialogueEdit"}:
                previews["binding_warnings"] = binding_warnings(document)
            video = document.get("working_video") if port == "media" else document.get("source_video")
            if video:
                previews["preview_video"] = self.register(video)
        return {
            **node,
            **self.summary(node_type, node.get("outputs", {})),
            **previews,
            "outputs": outputs,
            "inputs": inputs,
            "artifacts": list(artifacts.values()),
            "artifact_ids": self.artifact_ids,
            "log_url": log["url"] if log else None,
        }

    def index(self):
        state_path = self.directory / "result.json"
        if not state_path.is_file():
            state_path = self.directory / "progress.json"
        if not state_path.is_file():
            return
        stamp = state_path.stat()
        key = (str(self.root), str(state_path), stamp.st_ino, stamp.st_mtime_ns, stamp.st_size,
               tuple(sorted(self.sources)))
        with _INDEX_LOCK:
            cached = _INDEXES.get(key)
            if cached is not None:
                _INDEXES.move_to_end(key)
                self.paths.update(cached)
                return
        artifacts = {}
        for node in self.snapshot().get("nodes", {}).values():
            outputs = node.get("outputs", {})
            self.collect(outputs, artifacts)
            if isinstance(outputs.get("render"), str) and outputs["render"].endswith(".json") and self.register(outputs["render"]):
                self.render_previews(self.manifest(outputs["render"]))
            if outputs.get("report") and outputs.get("video"):
                self.comparison(outputs)
            self.register(node.get("log"))
        with _INDEX_LOCK:
            _INDEXES[key] = dict(self.paths)
            _INDEXES.move_to_end(key)
            while len(_INDEXES) > _INDEX_LIMIT:
                _INDEXES.popitem(last=False)

    def path_for(self, artifact_id):
        self.index()
        path = self.paths.get(artifact_id)
        # Cached indexes save traversal; every request still resolves and checks
        # the requested file against this owner's workflow and uploaded sources.
        item = self.register(str(path)) if path is not None else None
        return self.paths[artifact_id] if item and item["id"] == artifact_id else None

    def state(self, row):
        state = self.snapshot(row)
        # The executor publishes complete state snapshots after every node.
        nodes = state.get("nodes", {})
        graph = json.loads(row["graph"])
        kinds = {spec["id"]: spec["type"] for spec in graph.get("nodes", [])}
        for node_id, node in nodes.items():
            if node_id in kinds:
                node.update(self.summary(kinds[node_id], node.get("outputs", {})))
            if kinds.get(node_id) == "Compose" and node["status"] in ("cached", "succeeded"):
                report = node.get("outputs", {}).get("report")
                if self.register(report):
                    path = Path(report).resolve()
                    if self.imported and path.is_relative_to(self.imported):
                        source = self.register(str(self.imported / "report.json"))
                        if source:
                            path = self.paths[source["id"]]
                    data = read_object(path)
                    if details := data.get("lipsync_report"):
                        if "translated" in data:
                            details.setdefault("lines", {})["translated"] = data["translated"]
                        node["lipsync_report"] = details
            outputs = {}
            for port, value in node.get("outputs", {}).items():
                outputs[port] = self.port(value)
            node["outputs"] = outputs
            node.pop("artifacts", None)
            node.pop("signatures", None)
            path = node.pop("log", None)
            log = self.register(path)
            if row["status"] == "running" and node["status"] == "running":
                state["activity"] = activity(path if path and Path(path).resolve().is_relative_to(self.root) else None,
                                             node_id, row["updated_at"])
            node["log_url"] = log["url"] if log else None
        for node_id, node in nodes.items():
            node["inputs"] = {
                edge["target_port"]: nodes.get(edge["source"], {}).get("outputs", {}).get(edge["source_port"])
                for edge in graph["edges"]
                if edge["target"] == node_id
            }
        failure = read_object(self.directory / "failure.json")
        return {
            **state,
            "id": row["id"],
            "workflow_id": row["workflow_id"],
            "revision": row["revision"],
            "current_revision": row.get("current_revision", row["revision"]),
            "is_current_revision": row["revision"] == row.get("current_revision", row["revision"]),
            "target": row.get("target"),
            "status": row["status"],
            "nodes": nodes,
            "error": failure.get("error", state.get("error")),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
