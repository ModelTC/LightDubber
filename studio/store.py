"""Persistent workflow revisions and run snapshots."""

import json
import secrets
import time

from fastapi import HTTPException


class WorkflowStore:
    def __init__(self, uploads):
        self.uploads = uploads
        self.root = uploads.settings.data_dir / "workflows"
        self.root.mkdir(parents=True, exist_ok=True)
        with uploads.connection(write=True) as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL,
                    revision INTEGER NOT NULL, graph TEXT NOT NULL, updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflow_runs (
                    id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    graph TEXT NOT NULL, target TEXT, status TEXT NOT NULL,
                    gpu INTEGER, created_at REAL NOT NULL, updated_at REAL NOT NULL
                );
            """
            )

    def get(self, workflow_id, owner):
        with self.uploads.connection() as db:
            row = db.execute(
                "SELECT * FROM workflows WHERE id=? AND owner=?", (workflow_id, owner)
            ).fetchone()
            if row is None:
                raise HTTPException(404, "工作流不存在")
            latest = db.execute(
                "SELECT id,status,revision,target FROM workflow_runs WHERE workflow_id=? ORDER BY created_at DESC LIMIT 1",
                (workflow_id,),
            ).fetchone()
        data = dict(row)
        data.pop("owner")
        data["graph"] = json.loads(data["graph"])
        data["latest_run"] = dict(latest) if latest else None
        return data

    def list(self, owner):
        with self.uploads.connection() as db:
            ids = [
                r[0]
                for r in db.execute(
                    "SELECT id FROM workflows WHERE owner=? ORDER BY updated_at DESC", (owner,)
                )
            ]
        return [self.get(i, owner) for i in ids]

    def save(self, owner, name, graph, workflow_id=None, revision=None):
        new = workflow_id is None
        workflow_id = workflow_id or secrets.token_hex(16)
        with self.uploads.connection(write=True) as db:
            if new:
                db.execute(
                    "INSERT INTO workflows VALUES (?,?,?,?,?,?)",
                    (workflow_id, owner, name, 1, json.dumps(graph), time.time()),
                )
            else:
                row = db.execute(
                    "SELECT revision FROM workflows WHERE id=? AND owner=?", (workflow_id, owner)
                ).fetchone()
                if row is None:
                    raise HTTPException(404, "工作流不存在")
                if row["revision"] != revision:
                    raise HTTPException(409, "工作流已被其他窗口修改，请重新加载")
                db.execute(
                    "UPDATE workflows SET name=?,revision=revision+1,graph=?,updated_at=? WHERE id=?",
                    (name, json.dumps(graph), time.time(), workflow_id),
                )
        return self.get(workflow_id, owner)

    def run(self, workflow_id, run_id, owner):
        workflow = self.get(workflow_id, owner)
        with self.uploads.connection() as db:
            row = db.execute(
                "SELECT * FROM workflow_runs WHERE id=? AND workflow_id=?", (run_id, workflow_id)
            ).fetchone()
        if row is None:
            raise HTTPException(404, "运行记录不存在")
        return {**dict(row), "current_revision": workflow["revision"]}

    def enqueue(self, workflow, target, sources=()):
        run_id = secrets.token_hex(16)
        now = time.time()
        with self.uploads.connection(write=True) as db:
            current = db.execute("SELECT revision,owner FROM workflows WHERE id=?", (workflow["id"],)).fetchone()
            if current is None or current["revision"] != workflow["revision"]:
                raise HTTPException(409, "工作流已被其他窗口修改，请重新加载后运行")
            active = db.execute(
                "SELECT id FROM workflow_runs WHERE workflow_id=? AND status IN ('preparing','queued','running','canceling')",
                (workflow["id"],),
            ).fetchone()
            if active:
                raise HTTPException(409, "该工作流正在运行")
            owner = current["owner"]
            pending = db.execute(
                "SELECT w.owner FROM workflow_runs r JOIN workflows w ON w.id=r.workflow_id "
                "WHERE r.status IN ('preparing','queued','running','canceling') "
                "UNION ALL SELECT owner FROM jobs WHERE status IN ('queued','running')"
            ).fetchall()
            settings = self.uploads.settings
            if len(pending) >= settings.max_pending:
                raise HTTPException(429, "当前队列已满，请稍后再试")
            if sum(row["owner"] == owner for row in pending) >= settings.session_pending:
                raise HTTPException(429, f"每个浏览器最多同时处理 {settings.session_pending} 个任务")
            for upload_id in sources:
                row = self.uploads.upload(db, upload_id, owner)
                if row["offset"] != row["size"] or row["status"] not in ("uploading", "submitted"):
                    raise HTTPException(409, "请先完成视频上传")
                path = self.uploads.upload_path(upload_id)
                if not path.is_file() or path.stat().st_size != row["size"]:
                    raise HTTPException(409, "视频文件不完整，请重新上传")
                db.execute("UPDATE uploads SET status='submitted' WHERE id=?", (upload_id,))
            db.execute(
                "INSERT INTO workflow_runs VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    workflow["id"],
                    workflow["revision"],
                    json.dumps(workflow["graph"]),
                    target,
                    "preparing",
                    None,
                    now,
                    now,
                ),
            )
        return run_id

    def directory(self, workflow_id):
        return self.root / workflow_id

    def run_directory(self, workflow_id, run_id):
        return self.directory(workflow_id) / "runs" / run_id

    def publish_run(self, run_id):
        """Make a prepared request runnable without reviving a canceled run."""
        with self.uploads.connection(write=True) as db:
            db.execute(
                "UPDATE workflow_runs SET status='queued',updated_at=? WHERE id=? AND status='preparing'",
                (time.time(), run_id),
            )

    def fail_preparation(self, run_id):
        with self.uploads.connection(write=True) as db:
            db.execute(
                "UPDATE workflow_runs SET status='failed',updated_at=? WHERE id=? AND status='preparing'",
                (time.time(), run_id),
            )
