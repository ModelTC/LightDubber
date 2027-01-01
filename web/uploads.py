"""Shared HTTP application for sessions, resumable uploads and static assets."""

import asyncio
import hashlib
import json
import logging
import math
import secrets
import shutil
import subprocess
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import ClientDisconnect

from runtime.languages import DUBBING_LANGUAGES, LANGUAGE_LABELS, SOURCE_LANGUAGES

STATIC = Path(__file__).parent / "static"
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
UPLOAD_COMMIT_BYTES = 2 * 1024**2


class UploadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0)


def probe_video(path, settings, *, require_audio=True, audio_only=False):
    try:
        result = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
                                 "-format_whitelist", "mov,matroska,webm,avi,wav,mp3,flac,ogg",
                                 "-show_streams", "-show_format", "-of", "json", str(path)],
                                capture_output=True, timeout=20, check=True)
        media = json.loads(result.stdout)
        streams = media["streams"]
        if require_audio and not any(stream["codec_type"] == "audio" for stream in streams):
            raise ValueError("missing audio")
        stream = next(s for s in streams if s["codec_type"] == ("audio" if audio_only else "video"))
        if not audio_only and min(stream["width"], stream["height"]) <= 0:
            raise ValueError("invalid dimensions")
        duration = float(media["format"]["duration"] if require_audio and not audio_only
                         else stream.get("duration") or media["format"]["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("invalid media")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, StopIteration, TypeError):
        raise HTTPException(422, "无法读取所需的音视频轨道") from None
    if settings.max_duration_seconds > 0 and duration > settings.max_duration_seconds:
        raise HTTPException(422, f"视频最长支持 {settings.max_duration_seconds:g} 秒")
    return duration


def require_upload_space(settings):
    if shutil.disk_usage(settings.data_dir).free < settings.min_free_bytes + settings.max_upload_bytes:
        raise HTTPException(507, "服务器可用磁盘不足，请稍后再试")


def create_upload_app(store, profile, status, lifespan, targets=DUBBING_LANGUAGES):
    settings = store.settings
    app = FastAPI(title="LightDubber", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.store = store
    upload_slots = asyncio.Semaphore(settings.max_concurrent_uploads)

    @app.middleware("http")
    async def security_headers(request, call_next):
        workflow = request.url.path.startswith(("/api/studio/", "/api/cloud/projects/"))
        if request.method in {"POST", "DELETE"} or (request.method == "PUT" and workflow):
            limit = 8 * 1024**2 if workflow else 16 * 1024
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > limit:
                    return JSONResponse({"detail": "请求内容过大"}, status_code=413)
                body.extend(chunk)
            request._body = bytes(body)
        response = await call_next(request)
        response.headers.update({"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                                 "X-Frame-Options": "DENY", "Cross-Origin-Resource-Policy": "same-origin",
                                 "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"})
        if request.url.path in {"/", "/studio", "/classic"} or request.url.path.startswith(("/api/", "/static/")):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.get("/api/bootstrap")
    def bootstrap(request: Request):
        token = store.session_token(request)
        owner = hashlib.sha256(token.encode()).hexdigest()
        with store.connection(write=True) as db:
            row = db.execute("SELECT * FROM sessions WHERE id=?", (owner,)).fetchone()
            if row is None:
                token = secrets.token_urlsafe(32)
                owner, csrf = hashlib.sha256(token.encode()).hexdigest(), secrets.token_urlsafe(32)
                db.execute("INSERT INTO sessions VALUES (?,?)", (owner, csrf))
            else:
                csrf = row["csrf"]
        def options(languages):
            return [{"code": code, "label": LANGUAGE_LABELS.get(code, languages[code])} for code in languages]

        dubbing = options(targets)
        response = JSONResponse({"csrf_token": csrf, "session_cookie": store.cookie,
                                 "languages": dubbing, "source_languages": options(SOURCE_LANGUAGES),
                                 "target_languages": {"dubbing": dubbing},
                                 "output_modes": ["dubbing", "lipsync"], "duration_modes": ["fixed"],
                                 "profiles": [profile], "default_profile": profile["id"],
                                 "service": status(),
                                 "limits": {"max_upload_bytes": settings.max_upload_bytes, "chunk_bytes": settings.chunk_bytes,
                                            "max_duration_seconds": settings.max_duration_seconds}})
        response.set_cookie(store.cookie, token, httponly=True, secure=request.url.scheme == "https", samesite="lax", max_age=30 * 86400)
        return response

    @app.post("/api/uploads", status_code=201)
    def init_upload(body: UploadInput, request: Request):
        owner = store.session(request, mutate=True)
        if body.size > settings.max_upload_bytes:
            raise HTTPException(413, "视频文件超过上传大小限制")
        filename = body.filename.replace("\\", "/").rsplit("/", 1)[-1]
        filename = "".join(character for character in filename if character.isprintable())
        if Path(filename).suffix.lower() not in VIDEO_EXTENSIONS | {".wav", ".mp3", ".m4a", ".flac", ".ogg"}:
            raise HTTPException(422, "不支持的音视频文件格式")
        require_upload_space(settings)
        upload_id = secrets.token_hex(16)
        with store.connection(write=True) as db:
            store.expire_uploads(db)
            store.capacity(db, owner, include_uploads=True)
            source = store.upload_path(upload_id)
            source.parent.mkdir(mode=0o700)
            source.touch(mode=0o600)
            db.execute("INSERT INTO uploads (id,owner,filename,size,created_at) VALUES (?,?,?,?,?)", (upload_id, owner, filename, body.size, time.time()))
        return {"upload_id": upload_id, "offset": 0, "chunk_bytes": settings.chunk_bytes}

    @app.put("/api/uploads/{upload_id}")
    async def upload_chunk(upload_id: str, request: Request):
        owner = store.session(request, mutate=True)
        try:
            offset = int(request.headers.get("upload-offset", "-1"))
        except ValueError:
            raise HTTPException(422, "Upload-Offset 必须是字节偏移") from None
        with store.connection() as db:
            row = store.upload(db, upload_id, owner)
            if row["status"] != "uploading" or offset != row["offset"]:
                raise HTTPException(409, "上传偏移或状态不匹配，请重新上传")
        async with upload_slots:
            received = 0
            pending = bytearray()
            committed = offset
            try:
                async for chunk in request.stream():
                    received += len(chunk)
                    if received > settings.chunk_bytes:
                        raise HTTPException(413, f"单个分块不能超过 {settings.chunk_bytes / 1024**2:g} MB")
                    pending.extend(chunk)
                    while len(pending) >= UPLOAD_COMMIT_BYTES:
                        require_upload_space(settings)
                        committed = store.append_upload(upload_id, owner, committed, pending[:UPLOAD_COMMIT_BYTES])
                        del pending[:UPLOAD_COMMIT_BYTES]
            except ClientDisconnect:
                logging.warning("Upload disconnected: id=%s received=%d committed=%d", upload_id, received, committed)
                return JSONResponse({"detail": "上传连接中断，已接收部分保留，可继续上传", "offset": committed}, status_code=499)
            if not received:
                raise HTTPException(422, "上传分块不能为空")
            if pending:
                require_upload_space(settings)
                committed = store.append_upload(upload_id, owner, committed, pending)
        return {"offset": committed}

    @app.get("/api/uploads/{upload_id}")
    def upload_status(upload_id: str, request: Request):
        with store.connection() as db:
            row = store.upload(db, upload_id, store.session(request))
        return {"upload_id": upload_id, "offset": row["offset"], "status": row["status"]}

    @app.delete("/api/uploads/{upload_id}")
    def discard_upload(upload_id: str, request: Request):
        owner = store.session(request, mutate=True)
        with store.connection(write=True) as db:
            row = store.upload(db, upload_id, owner)
            if row["status"] != "uploading":
                raise HTTPException(409, "已提交的上传不能删除")
            store.upload_path(upload_id).unlink(missing_ok=True)
            db.execute("UPDATE uploads SET status='discarded' WHERE id=?", (upload_id,))
        return {"status": "discarded"}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
