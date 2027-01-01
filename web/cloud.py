"""Workbench entry points shared by GPU and CPU-only installations."""

import secrets
import subprocess
import threading
import time
from http.client import HTTPException as NetworkError
from typing import Literal

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from runtime.config import ROOT
from runtime.languages import DUBBING_LANGUAGES, SOURCE_LANGUAGES, target_languages
from scripts.platform_api import ApiError, Client
from web.cloud_tasks import Projects
from web.store import Settings, Store
from web.uploads import STATIC, create_upload_app

SAMPLES = {
    "dialogue.mp4": ROOT / "examples/dialogue.mp4",
    **{name: ROOT / "docs/demos" / name for name in
       ("cake.en.jpg", "counter.en.mp4", "counter.es.jpg", "interview.zh.mp4", "interview.en.jpg")},
}
MODELS = {"seed": "SeedAudioDub", "lightdubber-api": "LightDubber"}


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dub: Literal["local", "seed", "lightdubber-api"]
    lipsync: Literal["local", "api", "off"]


class Options(Route):
    upload_id: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    parent: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    source: str = "auto"
    target: str
    output_type: Literal["video", "audio"] = "video"
    review: bool = False
    revision: int | None = None


class Edits(BaseModel):
    revision: int
    lines: list[str] = Field(min_length=1, max_length=5000)


def discover(key):
    client = Client(api_key=key)
    # Model specs are public. Check the key on an authenticated, read-only endpoint.
    client.call("task/list", page_size=1)
    specs = client.call("model/specs", task="dub")["specs"]
    targets = {s["model_cls"]: s["parameters"]["target_language"]["options"] for s in specs
               if s["model_cls"] in MODELS.values() and "output_type" in s["parameters"]}
    return {name: targets[model] for name, model in MODELS.items() if model in targets}


def connection_error(error):
    if isinstance(error, ApiError) and error.status in (401, 403):
        return HTTPException(403, "API Key 无效或无权使用此服务。请在设置中重新连接。")
    if isinstance(error, ApiError) and error.status in (400, 422):
        return HTTPException(422, "云端不支持这组参数，请检查语言和视频格式。")
    return HTTPException(502, "无法连接 LightX2V，请稍后重试。")


def mount(app, enqueue=None):
    local = enqueue is not None
    store = app.state.store
    from web.storage import mount_storage

    projects = Projects(app, enqueue)
    mount_storage(app, projects)
    defaults = {"dub": "local", "lipsync": "local"} if local else {"dub": "seed", "lipsync": "api"}
    sessions = {}
    lock = threading.Lock()

    def session(owner):
        with lock:
            now = time.monotonic()
            for name in [k for k, v in sessions.items() if now > v["expires"]]:
                del sessions[name]
            data = sessions.setdefault(owner, {"defaults": defaults})
            data["expires"] = now + 8 * 3600
            return data

    def preferences(data):
        targets = data.get("targets", {})
        counts = {name: len(codes) for name, codes in targets.items()}
        if not targets:
            counts = {"seed": 30, "lightdubber-api": len(target_languages("lightx2v"))}
        return {"local": local, "connected": bool(data.get("key")), "defaults": data["defaults"],
                "targets": targets, "target_counts": counts}

    def check_route(route):
        if not local and (route.dub == "local" or route.lipsync == "local"):
            raise HTTPException(422, "当前工作台没有启动本地模型")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "workbench/index.html")

    @app.get("/samples/{name}")
    def sample(name: str):
        path = SAMPLES.get(name)
        if not path or not path.is_file():
            raise HTTPException(404, "未安装此示例")
        return FileResponse(path)

    @app.get("/api/cloud/session")
    def settings(request: Request):
        result = preferences(session(store.session(request)))
        result["samples"] = [k for k, path in SAMPLES.items() if path.is_file()]
        return result

    @app.post("/api/cloud/session")
    def connect(body: Route, request: Request):
        owner = store.session(request, mutate=True)
        check_route(body)
        data = session(owner)
        # Keep credentials out of request-model validation errors, URLs and persistent storage.
        key = request.headers.get("x-lightx2v-key", "").strip()
        if key:
            if not key.isascii() or not key.isprintable() or len(key) > 512:
                raise HTTPException(422, "请检查 API Key 格式")
            try:
                targets = discover(key)
            except (OSError, NetworkError, RuntimeError, ValueError, KeyError) as exc:
                raise connection_error(exc) from None
            if not targets:
                raise HTTPException(502, "此服务暂不支持云端翻配")
            data = {"key": key, "targets": targets, "expires": data["expires"]}
        if (body.dub != "local" and body.dub not in data.get("targets", {})
                or body.lipsync == "api" and not data.get("key")):
            raise HTTPException(422, "请先连接支持所选模型的 LightX2V API Key")
        with lock:
            sessions[owner] = {**data, "defaults": body.model_dump(), "quotes": {}}
            return preferences(sessions[owner])

    @app.delete("/api/cloud/session")
    def disconnect(request: Request):
        owner = store.session(request, mutate=True)
        with lock:
            sessions.pop(owner, None)
        return preferences(session(owner))

    @app.post("/api/cloud/quote")
    def quote(body: Options, request: Request):
        owner = store.session(request, mutate=True)
        check_route(body)
        data = session(owner)
        if not data.get("key"):
            raise HTTPException(403, "请先在设置中连接 LightX2V API Key")
        languages = DUBBING_LANGUAGES if body.dub == "local" else data["targets"].get(body.dub, ())
        if body.target not in languages or body.source not in ("auto", *SOURCE_LANGUAGES) or body.target == body.source:
            raise HTTPException(422, "请检查原视频语言和目标语言")
        if (body.dub == "local" and body.lipsync != "api" or
                body.review and body.lipsync == "off" or body.output_type == "audio" and body.lipsync != "off"):
            raise HTTPException(422, "请检查翻配和口型设置")
        try:
            plan = projects.plan(owner, body, Client(api_key=data["key"]))
        except (OSError, NetworkError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            if isinstance(exc, ApiError) and exc.status in (401, 403):
                with lock:
                    if sessions.get(owner) is data:
                        del sessions[owner]
            raise connection_error(exc) from None
        ticket = secrets.token_hex(16)
        with lock:
            now = time.monotonic()
            quotes = {k: v for k, v in data.get("quotes", {}).items() if now < v[0]}
            if len(quotes) >= 8:
                del quotes[next(iter(quotes))]
            quotes[ticket] = (now + 600, plan)
            data["quotes"] = quotes
        return {"ticket": ticket, "credits": plan["credits"], "step": plan["step"]}

    @app.post("/api/cloud/confirm/{ticket}", status_code=202)
    def confirm(ticket: str, request: Request):
        owner = store.session(request, mutate=True)
        data = session(owner)
        with lock:
            expiry, plan = data.get("quotes", {}).pop(ticket, (0, None))
            if time.monotonic() >= expiry or data is not sessions.get(owner):
                raise HTTPException(409, "报价已过期或已使用，请重新询价")
        return projects.start(owner, ticket, plan, data["key"])

    @app.get("/api/cloud/projects")
    def history(request: Request):
        return projects.list(store.session(request))

    @app.get("/api/cloud/projects/{project}")
    def detail(project: str, request: Request):
        return projects.get(store.session(request), project)

    @app.post("/api/cloud/projects/{project}/cancel")
    def cancel(project: str, request: Request):
        return projects.cancel(store.session(request, mutate=True), project)

    @app.post("/api/cloud/projects/{project}/resume")
    def resume(project: str, request: Request, retry_failed: bool = False, confirm_submit: bool = False,
               approved_credits: float | None = None):
        owner = store.session(request, mutate=True)
        return projects.resume(owner, project, session(owner).get("key"), retry_failed, confirm_submit, approved_credits)

    @app.get("/api/cloud/projects/{project}/script")
    def script(project: str, request: Request):
        return projects.script(store.session(request), project)

    @app.put("/api/cloud/projects/{project}/script")
    def save(project: str, body: Edits, request: Request):
        return projects.save(store.session(request, mutate=True), project, body)

    @app.get("/api/cloud/projects/{project}/files/{name}")
    def file(project: str, name: str, request: Request):
        return projects.file(store.session(request), project, name)


def create_app(settings=None):
    """No model config, scheduler, CUDA or PyTorch required."""
    store = Store(settings or Settings(), cookie="dub_cloud_session")
    profile = {"id": "cloud", "label": "云端翻译", "available": True, "models": []}

    def health():
        return {"status": "ok", "backend": "cloud", "total_workers": 0, "ready_workers": 0}

    app = create_upload_app(store, profile, health, None, targets={})
    app.get("/healthz")(health)
    mount(app)
    return app
