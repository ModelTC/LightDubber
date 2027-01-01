"""Workflow CRUD, execution and artifact previews for the node canvas."""

import json
import math
import subprocess
import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from runtime.utils import write_json
from runtime.config import load_config
from studio.artifacts import RunArtifacts
from workflow.registry import catalog
from workflow.engine import validate_graph
from workflow.templates import default_graph


class WorkflowInput(BaseModel):
    name: str = Field(default="新工作流", min_length=1, max_length=120)
    graph: dict
    revision: int | None = None


class RunInput(BaseModel):
    target: str | None = None
    revision: int | None = None
    check_language: bool = False


class StudioRoutes:
    def __init__(self, store, queue):
        self.store, self.queue = store, queue
        self.router = APIRouter(prefix="/api/studio")
        self.router.add_api_route("/catalog", self.catalog, methods=["GET"])
        self.router.add_api_route("/workflows", self.list, methods=["GET"])
        self.router.add_api_route("/workflows", self.create, methods=["PUT"], status_code=201)
        self.router.add_api_route("/workflows/{workflow_id}", self.get, methods=["GET"])
        self.router.add_api_route("/workflows/{workflow_id}", self.save, methods=["PUT"])
        self.router.add_api_route("/workflows/{workflow_id}/run", self.run, methods=["POST"], status_code=202)
        self.router.add_api_route("/workflows/{workflow_id}/versions", self.versions, methods=["GET"])
        self.router.add_api_route("/workflows/{workflow_id}/runs/{run_id}", self.state, methods=["GET"])
        self.router.add_api_route("/workflows/{workflow_id}/runs/{run_id}/graph", self.run_graph, methods=["GET"])
        self.router.add_api_route(
            "/workflows/{workflow_id}/runs/{run_id}/nodes/{node_id}", self.node, methods=["GET"]
        )
        self.router.add_api_route(
            "/workflows/{workflow_id}/runs/{run_id}/cancel", self.cancel, methods=["POST"]
        )
        self.router.add_api_route(
            "/workflows/{workflow_id}/runs/{run_id}/artifacts/{artifact_id}", self.artifact, methods=["GET"]
        )
        self.router.add_api_route("/workflows/{workflow_id}/runs/{run_id}/frame", self.frame, methods=["GET"])
        self.router.add_api_route("/uploads/{upload_id}/source", self.source, methods=["GET"])

    def owner(self, request, mutate=False):
        return self.store.uploads.session(request, mutate)

    def catalog(self, request: Request):
        self.owner(request)
        return {"nodes": catalog(), "template": default_graph()}

    def list(self, request: Request):
        return {"workflows": self.store.list(self.owner(request))}

    def check_graph(self, graph, target=None, require_inputs=True):
        try:
            validate_graph(graph, target=target, require_inputs=require_inputs)
        except (ValueError, KeyError, TypeError) as error:
            raise HTTPException(422, str(error)) from None

    def create(self, body: WorkflowInput, request: Request):
        owner = self.owner(request, True)
        self.check_graph(body.graph, require_inputs=False)
        return self.store.save(owner, body.name, body.graph)

    def get(self, workflow_id: str, request: Request):
        return self.store.get(workflow_id, self.owner(request))

    def save(self, workflow_id: str, body: WorkflowInput, request: Request):
        owner = self.owner(request, True)
        self.check_graph(body.graph, require_inputs=False)
        return self.store.save(owner, body.name, body.graph, workflow_id, body.revision)

    def sources(self, workflow, owner, target=None):
        sources = {}
        nodes, _, selected = validate_graph(workflow["graph"], target=target)
        with self.store.uploads.connection() as db:
            for node_id in selected:
                node = nodes[node_id]
                if node["type"] != "SourceVideo":
                    continue
                upload_id = node["params"].get("upload_id")
                row = self.store.uploads.upload(db, upload_id, owner)
                if row["offset"] != row["size"] or row["status"] == "discarded":
                    raise HTTPException(409, "请先完成视频上传")
                sources[upload_id] = str(self.store.uploads.upload_path(upload_id))
        return sources

    def run(self, workflow_id: str, body: RunInput, request: Request):
        owner = self.owner(request, True)
        run_id = self.start(workflow_id, body, owner)
        return self.state(workflow_id, run_id, request)

    def start(self, workflow_id, body, owner):
        workflow = self.store.get(workflow_id, owner)
        if body.revision is not None and body.revision != workflow["revision"]:
            raise HTTPException(409, "工作流已被其他窗口修改，请重新加载后运行")
        self.check_graph(workflow["graph"], body.target)
        sources = self.sources(workflow, owner, body.target)
        config = load_config(self.queue.config_path)
        run_id = self.store.enqueue(workflow, body.target, sources)
        directory = self.store.run_directory(workflow_id, run_id)
        try:
            directory.mkdir(parents=True, exist_ok=True)
            write_json(
                directory / "request.json",
                {
                    "graph": workflow["graph"],
                    "target": body.target,
                    "check_language": body.check_language and body.target == "mix",
                    "sources": sources,
                    "cache_directory": str(self.store.directory(workflow_id)),
                    "config": config,
                },
            )
            self.store.publish_run(run_id)
        except Exception:
            self.store.fail_preparation(run_id)
            raise
        self.queue.wakeup.set()
        return run_id

    def versions(self, workflow_id: str, request: Request):
        self.store.get(workflow_id, self.owner(request))
        with self.store.uploads.connection() as db:
            rows = db.execute("""SELECT id, revision, updated_at FROM workflow_runs
                                 WHERE workflow_id=? AND status='succeeded' AND (target IS NULL OR target='compose')
                                 ORDER BY created_at DESC""", (workflow_id,)).fetchall()
        seen, versions = set(), []
        for row in rows:
            try:
                artifacts = RunArtifacts(self.store, workflow_id, row["id"])
                node = artifacts.snapshot().get("nodes", {}).get("compose", {})
                video = artifacts.register(node.get("outputs", {}).get("video"))
                if video and video["id"] not in seen:
                    seen.add(video["id"])
                    versions.append(dict(row, url=video["url"]))
            except (OSError, ValueError):
                continue
        return versions

    def state(self, workflow_id: str, run_id: str, request: Request):
        row = self.store.run(workflow_id, run_id, self.owner(request))
        return RunArtifacts(self.store, workflow_id, run_id).state(row)

    def run_graph(self, workflow_id: str, run_id: str, request: Request):
        row = self.store.run(workflow_id, run_id, self.owner(request))
        return {"id": row["id"], "revision": row["revision"], "target": row["target"],
                "graph": json.loads(row["graph"])}

    def node(self, workflow_id: str, run_id: str, node_id: str, request: Request):
        row = self.store.run(workflow_id, run_id, self.owner(request))
        node = RunArtifacts(self.store, workflow_id, run_id).node(row, node_id)
        if node is None:
            raise HTTPException(404, "节点尚未运行")
        return node

    def cancel(self, workflow_id: str, run_id: str, request: Request):
        self.store.run(workflow_id, run_id, self.owner(request, True))
        self.queue.cancel(run_id)
        return self.state(workflow_id, run_id, request)

    def artifact_path(self, workflow_id, run_id, artifact_id, request):
        self.store.run(workflow_id, run_id, self.owner(request))
        artifacts = RunArtifacts(self.store, workflow_id, run_id)
        path = artifacts.path_for(artifact_id)
        if path is None:
            raise HTTPException(404, "文件不存在")
        return path

    def artifact(self, workflow_id: str, run_id: str, artifact_id: str, request: Request):
        path = self.artifact_path(workflow_id, run_id, artifact_id, request)
        return FileResponse(
            path,
            media_type="video/mp4" if path.name == "source" else None,
            filename=path.name,
            content_disposition_type="inline",
        )

    def frame(self, workflow_id: str, run_id: str, artifact: str, time: float, request: Request):
        if not math.isfinite(time) or time < 0:
            raise HTTPException(422, "时间必须为非负秒数")
        path = self.artifact_path(workflow_id, run_id, artifact, request)
        destination = (
            self.store.run_directory(workflow_id, run_id) / "previews" / f"{artifact}-{time:.3f}.jpg"
        )
        destination.parent.mkdir(exist_ok=True)
        if not destination.exists():
            with tempfile.NamedTemporaryFile(prefix="frame-", suffix=".jpg", dir=destination.parent, delete=False) as file:
                temporary = Path(file.name)
            try:
                result = subprocess.run(
                    [
                        "ffmpeg", "-nostdin", "-v", "error", "-ss", str(time), "-i", str(path),
                        "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", "-y", str(temporary),
                    ],
                    capture_output=True,
                    timeout=30,
                )
                if result.returncode or not temporary.stat().st_size:
                    raise HTTPException(422, "无法读取该时间的视频帧")
                temporary.replace(destination)
            except subprocess.TimeoutExpired:
                raise HTTPException(422, "读取视频帧超时") from None
            finally:
                temporary.unlink(missing_ok=True)
        return FileResponse(destination, media_type="image/jpeg")

    def source(self, upload_id: str, request: Request):
        with self.store.uploads.connection() as db:
            self.store.uploads.upload(db, upload_id, self.owner(request))
        return FileResponse(self.store.uploads.upload_path(upload_id), media_type="video/mp4")
