"""Transfer isolated CLI jobs and archive completed videos in a browser session."""

import hashlib
from pathlib import Path
import secrets
import time

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from web.uploads import VIDEO_EXTENSIONS, probe_video


class Code(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=r"^[a-zA-Z0-9_-]{24}$")


class Archive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    upload_id: str = Field(pattern=r"^[a-f0-9]{32}$")


def digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def transferable(db, job, owner, worker):
    row = db.execute("SELECT * FROM jobs WHERE id=? AND owner=?", (job, owner)).fetchone()
    if not row:
        raise HTTPException(404, "任务不存在")
    if (row["status"] not in ("succeeded", "failed", "canceled") or row["delivery"] is not None
            or row["dubbing_input"] or row["output_mode"] == "archive" or job in worker.active_jobs.values()):
        raise HTTPException(409, "请等待本地任务结束后再导入")
    # Each CLI request owns a fresh session. Never transfer shared workflow inputs.
    if (db.execute("SELECT 1 FROM jobs WHERE owner=? AND id!=?", (owner, job)).fetchone()
            or db.execute("SELECT 1 FROM workflows WHERE owner=?", (owner,)).fetchone()
            or db.execute("SELECT 1 FROM cloud_projects WHERE owner=?", (owner,)).fetchone()):
        raise HTTPException(409, "只能导入独立的命令行项目")
    return row


def mount_imports(app):
    store, worker = app.state.store, app.state.worker
    with store.connection(write=True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS import_codes (
            job TEXT PRIMARY KEY, owner TEXT NOT NULL, token TEXT UNIQUE NOT NULL, expires REAL NOT NULL)""")

    @app.post("/api/jobs/{job_id}/import-code")
    def issue(job_id: str, request: Request):
        owner = store.session(request, mutate=True)
        with worker.process_lock, store.connection(write=True) as db:
            transferable(db, job_id, owner, worker)
            code = secrets.token_urlsafe(18)
            db.execute("DELETE FROM import_codes WHERE expires<=?", (time.time(),))
            db.execute("INSERT OR REPLACE INTO import_codes VALUES (?,?,?,?)",
                       (job_id, owner, digest(code), time.time() + 600))
        return {"code": code}

    @app.post("/api/imports")
    def accept(body: Code, request: Request):
        owner = store.session(request, mutate=True)
        with worker.process_lock, store.connection(write=True) as db:
            ticket = db.execute("SELECT * FROM import_codes WHERE token=? AND expires>?",
                                (digest(body.code), time.time())).fetchone()
            if not ticket or ticket["owner"] == owner:
                raise HTTPException(404, "导入码无效或已过期，请在命令行重新生成")
            job, prior = ticket["job"], ticket["owner"]
            row = transferable(db, job, prior, worker)
            for upload in (row["upload_id"], row["audio_upload_id"]):
                if upload:
                    store.upload(db, upload, prior)
                    db.execute("UPDATE uploads SET owner=? WHERE id=?", (owner, upload))
            db.execute("UPDATE jobs SET owner=? WHERE id=?", (owner, job))
            db.execute("DELETE FROM import_codes WHERE job=?", (job,))
        return {"id": job}

    @app.post("/api/imports/video")
    def archive(body: Archive, request: Request):
        owner = store.session(request, mutate=True)
        with store.connection() as db:
            upload = store.upload(db, body.upload_id, owner)
            if (upload["status"] != "uploading" or upload["offset"] != upload["size"]
                    or Path(upload["filename"]).suffix.lower() not in VIDEO_EXTENSIONS):
                raise HTTPException(409, "请先上传完整的成片")
        duration = probe_video(store.upload_path(body.upload_id), store.settings, require_audio=False)
        now, job = time.time(), secrets.token_hex(16)
        with store.connection(write=True) as db:
            claimed = db.execute("UPDATE uploads SET status='submitted' WHERE id=? AND owner=? AND status='uploading'",
                                 (body.upload_id, owner))
            if not claimed.rowcount:
                raise HTTPException(409, "该上传已经使用")
            db.execute("""INSERT INTO jobs (id,owner,upload_id,output_mode,source_language,target_language,
                          duration,status,sync_lips,created_at,updated_at)
                          VALUES (?,?,?,'archive','auto','',?,'succeeded',0,?,?)""",
                       (job, owner, body.upload_id, duration, now, now))
        return {"id": job}
