"""Persist browser sessions, shared uploads and the classic job queue in SQLite."""

import hashlib
import json
import logging
import math
import os
import secrets
import shutil
import sqlite3
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException

from runtime.config import ROOT

COOKIE = "dub_session"


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("DUB_DATA_DIR", ROOT / "outputs/web")))
    config: Path = field(default_factory=lambda: Path(os.environ.get("DUB_CONFIG", ROOT / "config.local.json")))
    gpus: tuple[int, ...] = field(default_factory=lambda: tuple(int(value) for value in os.environ.get("DUB_GPUS", "0").split(",")))
    jobs_per_gpu: int = field(default_factory=lambda: int(os.environ.get("DUB_JOBS_PER_GPU", "4")))
    keep_final_only: bool = field(default_factory=lambda: os.getenv("DUB_KEEP_FINAL_ONLY") == "1")
    python: str = field(default_factory=lambda: os.environ.get("DUB_PYTHON", sys.executable))
    max_upload_bytes: int = field(default_factory=lambda: int(os.environ.get("DUB_MAX_UPLOAD_MB", "1024")) * 1024**2)
    max_duration_seconds: float = field(default_factory=lambda: float(os.environ.get("DUB_MAX_DURATION_SECONDS", "0")))
    min_free_bytes: int = field(default_factory=lambda: int(os.environ.get("DUB_MIN_FREE_GB", "20")) * 1024**3)
    max_pending: int = field(default_factory=lambda: int(os.environ.get("DUB_MAX_PENDING", "8")))
    session_pending: int = field(default_factory=lambda: int(os.environ.get("DUB_SESSION_PENDING", "4")))
    chunk_bytes: int = field(default_factory=lambda: int(os.environ.get("DUB_UPLOAD_CHUNK_MB", "8")) * 1024**2)
    max_concurrent_uploads: int = field(default_factory=lambda: int(os.environ.get("DUB_MAX_CONCURRENT_UPLOADS", "16")))
    upload_ttl_seconds: int = 3600

    def __post_init__(self):
        self.data_dir = self.data_dir.resolve()
        self.config = self.config.resolve()
        if (not self.gpus or len(set(self.gpus)) != len(self.gpus) or min(self.gpus) < 0 or
                min(self.jobs_per_gpu, self.max_upload_bytes, self.chunk_bytes, self.max_pending, self.session_pending, self.max_concurrent_uploads) <= 0 or
                not math.isfinite(self.max_duration_seconds) or self.max_duration_seconds < 0):
            raise ValueError("GPU and queue/upload limits must be valid; duration limit must be nonnegative")


class Store:
    studio = False
    cloud = False

    def __init__(self, settings, cookie=COOKIE):
        self.settings = settings
        self.legacy_cookie = cookie
        for directory in (settings.data_dir, settings.data_dir / "uploads", settings.data_dir / "jobs"):
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            directory.chmod(0o700)
        self.path = settings.data_dir / "queue.sqlite3"
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS instance AS SELECT lower(hex(randomblob(8))) AS id;
                CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, csrf TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS uploads (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, filename TEXT NOT NULL,
                    size INTEGER NOT NULL, offset INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'uploading', created_at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, upload_id TEXT UNIQUE NOT NULL,
                    source_language TEXT NOT NULL, target_language TEXT NOT NULL,
                    duration_mode TEXT NOT NULL DEFAULT 'fixed',
                    profile TEXT NOT NULL DEFAULT 'modern', assigned_gpu INTEGER,
                    duration REAL NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
                    created_at REAL NOT NULL, updated_at REAL NOT NULL,
                    recoveries INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '');
            """)
            # Cookies span ports. Keep the name stable across restarts and SSH forwards.
            self.cookie = f"{cookie}_{db.execute('SELECT id FROM instance').fetchone()[0]}"
        with self.connection(write=True) as db:
            columns = {column["name"] for column in db.execute("PRAGMA table_info(jobs)")}
            if "output_mode" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN output_mode TEXT NOT NULL DEFAULT 'dubbing'")
            if "audio_upload_id" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN audio_upload_id TEXT")
            if "sync_lips" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN sync_lips INTEGER NOT NULL DEFAULT 1")
            if "options" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN options TEXT NOT NULL DEFAULT '{}'")
            if "dubbing_input" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN dubbing_input TEXT")
            if "delivery" not in columns:
                # NULL retains the existing job's artifacts. Compact jobs start with an empty summary.
                db.execute("ALTER TABLE jobs ADD COLUMN delivery TEXT")
        self.path.chmod(0o600)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def job(self, job_id, owner=None):
        with self.connection() as db:
            row = db.execute("SELECT j.*, u.filename, u.status AS upload_status FROM jobs j JOIN uploads u ON u.id=j.upload_id WHERE j.id=?", (job_id,)).fetchone()
        if row is None or owner is not None and row["owner"] != owner:
            raise HTTPException(404, "任务不存在")
        return row

    def upload(self, db, upload_id, owner):
        row = db.execute("SELECT * FROM uploads WHERE id=? AND owner=?", (upload_id, owner)).fetchone()
        if row is None:
            raise HTTPException(404, "上传不存在")
        return row

    def upload_path(self, upload_id):
        return self.settings.data_dir / "uploads" / upload_id / "source"

    def append_upload(self, upload_id, owner, offset, data):
        with self.connection(write=True) as db:
            row = self.upload(db, upload_id, owner)
            if row["status"] != "uploading" or offset != row["offset"]:
                raise HTTPException(409, "上传偏移或状态不匹配，请重新上传")
            if offset + len(data) > row["size"]:
                raise HTTPException(413, "上传内容超过申报文件大小")
            with self.upload_path(upload_id).open("r+b") as handle:
                handle.truncate(offset)
                handle.seek(offset)
                handle.write(data)
            offset += len(data)
            db.execute("UPDATE uploads SET offset=?,created_at=? WHERE id=?", (offset, time.time(), upload_id))
        return offset

    def output(self, job_id):
        return self.settings.data_dir / "jobs" / job_id / "output"

    @staticmethod
    def original_name(filename):
        return "original" + Path(filename).suffix.lower()

    def release_inputs(self, job_id):
        remove_owned_path(self.output(job_id).parent / "dubbing-input")

    def expire_translations(self):
        now = time.time()
        if now - getattr(self, "_last_expiry", 0) < 300:
            return
        self._last_expiry = now
        with self.connection(write=True) as db:
            rows = db.execute("SELECT j.id FROM jobs j JOIN uploads u ON u.id=j.upload_id "
                              "WHERE j.status IN ('translated','failed','canceled') AND j.dubbing_input='speech' "
                              "AND j.updated_at<? AND u.status!='released'", (now - 86400,)).fetchall()
            for row in rows:
                db.execute("UPDATE jobs SET status='failed' WHERE id=? AND status='translated'", (row["id"],))
                (self.output(row["id"]).parent / "finish-only").unlink(missing_ok=True)
        for row in rows:
            self.release_files(row["id"])

    def release_files(self, job_id):
        """Reclaim a terminal compact job. Its database summary is committed before any unlink."""
        row = self.job(job_id)
        if row["status"] not in ("succeeded", "failed", "canceled"):
            return
        output = self.output(job_id)
        if row["dubbing_input"]:
            self.release_inputs(job_id)
        if row["status"] != "succeeded" and (output.parent / "finish-only").exists():
            return
        if row["delivery"] is None or row["upload_status"] == "released":
            return
        succeeded = row["status"] == "succeeded"
        if succeeded:
            delivery = json.loads(row["delivery"])
            keep = {delivery.get("result_video_file") or delivery["result_audio_file"]}
            if "result_audio_file" in delivery:
                keep.add(delivery["result_audio_file"])
            if row["output_mode"] != "lipsync":
                keep.update(("source.txt", "translated.txt"))
                if (output / "translated.srt").is_file():
                    keep.add("translated.srt")
            original = output / self.original_name(row["filename"])
            upload = self.upload_path(row["upload_id"])
            outputs_ready = not (output.parent.is_symlink() or output.is_symlink()) and all(
                (output / name).is_file() and not (output / name).is_symlink() for name in keep)
            if outputs_ready:
                if upload.is_file() and not upload.is_symlink():
                    # The job is already committed. A restart after this atomic move resumes cleanup.
                    upload.replace(original)
                if original.is_file() and not original.is_symlink():
                    keep.add(original.name)
                elif delivery.get("original_video_file"):
                    outputs_ready = False
            if not outputs_ready:
                with self.connection(write=True) as db:
                    db.execute("UPDATE jobs SET status='failed', error=?, updated_at=? WHERE id=?",
                               ("交付文件缺失，请重新提交", time.time(), job_id))
                succeeded = False
        if succeeded:
            for path in output.iterdir():
                if path.name not in keep:
                    remove_owned_path(path)
            for path in output.parent.iterdir():
                if path != output:
                    remove_owned_path(path)
        else:
            remove_owned_path(output.parent)
        if row["audio_upload_id"]:
            remove_owned_path(self.upload_path(row["audio_upload_id"]).parent)
        remove_owned_path(self.upload_path(row["upload_id"]).parent)
        with self.connection(write=True) as db:
            db.execute("UPDATE uploads SET status='released' WHERE id IN (?,?)", (row["upload_id"], row["audio_upload_id"]))

    def recover_cleanup(self):
        # Retained jobs keep their output but release task credentials on every terminal path.
        for marker in (self.settings.data_dir / "jobs").glob("*/dubbing-input"):
            with self.connection() as db:
                row = db.execute("SELECT status FROM jobs WHERE id=?", (marker.parent.name,)).fetchone()
                if row is None or row["status"] in ("translated", "succeeded", "failed", "canceled"):
                    remove_owned_path(marker)
        with self.connection() as db:
            rows = db.execute("SELECT j.id FROM jobs j JOIN uploads u ON u.id=j.upload_id "
                              "WHERE j.delivery IS NOT NULL AND j.status IN ('succeeded','failed','canceled') "
                              "AND u.status!='released'").fetchall()
        for row in rows:
            try:
                self.release_files(row["id"])
            except OSError:
                logging.exception("Cannot reclaim files for job %s", row["id"])

    def capacity(self, db, owner, include_uploads=False):
        pending = "SELECT owner FROM jobs WHERE status IN ('queued','running')"
        if self.cloud:
            pending += " UNION ALL SELECT owner FROM cloud_projects WHERE status IN ('queued','running','canceling') AND child IS NULL"
        if self.studio:
            pending += (" UNION ALL SELECT w.owner FROM workflow_runs r JOIN workflows w ON r.workflow_id=w.id"
                        " WHERE r.status IN ('preparing','queued','running','canceling')")
        if include_uploads:
            pending += " UNION ALL SELECT owner FROM uploads WHERE status='uploading'"
        rows = db.execute(pending).fetchall()
        if len(rows) >= self.settings.max_pending:
            raise HTTPException(429, "当前队列已满，请稍后再试")
        if sum(row["owner"] == owner for row in rows) >= self.settings.session_pending:
            raise HTTPException(429, f"每个浏览器最多同时处理 {self.settings.session_pending} 个视频，请等待已有任务完成")

    def expire_uploads(self, db):
        expired = db.execute("SELECT id FROM uploads WHERE status='uploading' AND created_at<?",
                             (time.time() - self.settings.upload_ttl_seconds,)).fetchall()
        for row in expired:
            # These paths were created by this service, never supplied by users.
            self.upload_path(row["id"]).unlink(missing_ok=True)
            db.execute("UPDATE uploads SET status='expired' WHERE id=?", (row["id"],))

    def session_token(self, request):
        # Older browsers and CLI receipts still use the original cookie name.
        return request.cookies.get(self.cookie, request.cookies.get(self.legacy_cookie, ""))

    def session(self, request, mutate=False):
        token = self.session_token(request)
        owner = hashlib.sha256(token.encode()).hexdigest()
        with self.connection() as db:
            row = db.execute("SELECT * FROM sessions WHERE id=?", (owner,)).fetchone()
        if row is None:
            raise HTTPException(401, "请刷新页面后重试")
        if mutate:
            origin = request.headers.get("origin")
            if request.headers.get("sec-fetch-site") == "cross-site" or origin and urlsplit(origin).netloc != request.headers.get("host"):
                raise HTTPException(403, "不允许跨站请求")
            if not secrets.compare_digest(request.headers.get("x-csrf-token", ""), row["csrf"]):
                raise HTTPException(403, "请求校验失败，请刷新页面")
        return owner


def remove_owned_path(path):
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
    else:
        shutil.rmtree(path)
