"""Manage only the projects and files owned by the current browser session."""

from collections import Counter
from contextlib import nullcontext
import json
import os
import re
import shutil

from fastapi import HTTPException, Request

from web.store import remove_owned_path

ACTIVE = {"preparing", "queued", "running", "canceling", "translated"}
TABLES = {"jobs": "jobs", "workflows": "workflows", "cloud": "cloud_projects", "uploads": "uploads"}


def disk_usage(paths):
    seen = set()
    size = 0
    for path in paths:
        if path.is_symlink():
            continue
        for root, _, filenames in os.walk(path):
            for filename in filenames:
                try:
                    st = os.lstat(os.path.join(root, filename))
                except FileNotFoundError:
                    continue
                if (st.st_dev, st.st_ino) not in seen:
                    size += st.st_size
                    seen.add((st.st_dev, st.st_ino))
    return size


def inventory(db, owner, cloud):
    """Group derived jobs with their project. Count references from earlier revisions too."""
    projects = {}
    held = set()
    worker = getattr(cloud.state, "worker", None)
    busy = set(worker.active_jobs.copy().values()) if worker else set()

    def add(key, kind, name, blocked):
        item = projects.setdefault(key, {"name": name, "blocked": False, "refs": set()})
        item["refs"].add((kind, key))
        item["blocked"] |= blocked
        return item

    for row in db.execute("SELECT j.*,u.filename FROM jobs j JOIN uploads u ON u.id=j.upload_id WHERE j.owner=?", (owner,)):
        item = add(row["id"], "jobs", row["filename"], row["status"] in ACTIVE or row["id"] in busy)
        item["refs"].update(("uploads", uid) for uid in (row["upload_id"], row["audio_upload_id"]) if uid)

    if cloud.store.studio:
        for row in db.execute("""SELECT w.id,w.name,w.graph,r.status,r.graph AS history FROM workflows w
                                 LEFT JOIN workflow_runs r ON r.workflow_id=w.id WHERE w.owner=?""", (owner,)):
            item = add(row["id"], "workflows", row["name"], row["status"] in ACTIVE)
            for graph in (row["graph"], row["history"]):
                if graph:
                    for node in json.loads(graph)["nodes"]:
                        uid = node.get("params", {}).get("upload_id")
                        if isinstance(uid, str):
                            item["refs"].add(("uploads", uid))

    for row in db.execute("SELECT * FROM cloud_projects WHERE owner=?", (owner,)):
        plan = json.loads(row["data"])
        key = row["id"]
        blocked = row["status"] in ACTIVE or key in cloud.active
        if row["status"] in ("interrupted", "failed", "canceled"):
            status = cloud.public(row)
            blocked |= status["resume"] == "poll" or status.get("receipt_unknown", False)
        item = add(key, "cloud", plan["filename"], blocked)
        item["refs"].add(("uploads", plan["upload_id"]))
        held.add(plan.get("parent"))
        for child in (plan.get("workflow_id"), plan.get("job_id")):
            if child in projects and child != key:
                item["refs"].update(projects[child]["refs"])
                item["blocked"] |= projects[child]["blocked"]
                projects[child]["internal"] = True

    # A graph can reference only uploads owned by this session, even if it has never run.
    owned = {row[0] for row in db.execute("SELECT id FROM uploads WHERE owner=? AND status='submitted'", (owner,))}
    visible = {key: p for key, p in projects.items() if not p.get("internal")}
    refs = Counter(ref for p in visible.values() for ref in p["refs"])
    for key, p in visible.items():
        p["blocked"] |= key in held
        p["refs"] = {(kind, uid) for kind, uid in p["refs"] if refs[kind, uid] == 1
                     and re.fullmatch(r"[a-f0-9]{32}", uid) and (kind != "uploads" or uid in owned)}
    return visible


def mount_storage(app, cloud):
    store = cloud.store
    root = store.settings.data_dir
    with store.connection(write=True) as db:
        db.execute("CREATE TABLE IF NOT EXISTS pending_cleanup (kind TEXT, id TEXT, PRIMARY KEY(kind,id))")

    def reclaim():
        with store.connection(write=True) as db:
            for kind, uid in db.execute("SELECT * FROM pending_cleanup").fetchall():
                if kind not in TABLES or not re.fullmatch(r"[a-f0-9]{32}", uid):
                    continue
                if not db.execute(f"SELECT 1 FROM {TABLES[kind]} WHERE id=?", (uid,)).fetchone():
                    try:
                        remove_owned_path(root / kind / uid)
                    except OSError:
                        continue
                db.execute("DELETE FROM pending_cleanup WHERE kind=? AND id=?", (kind, uid))

    reclaim()

    @app.get("/api/projects/storage")
    def storage(request: Request):
        owner = store.session(request)
        with store.connection() as db:
            projects = inventory(db, owner, cloud)
        return {"free": shutil.disk_usage(root).free, "projects": [
            {"id": key, "name": p["name"], "deletable": not p["blocked"],
             "bytes": disk_usage(root / kind / uid for kind, uid in p["refs"])}
            for key, p in projects.items()]}

    @app.delete("/api/projects/{project}")
    def delete_project(project: str, request: Request):
        owner = store.session(request, mutate=True)
        worker = getattr(app.state, "worker", None)
        with worker.process_lock if worker else nullcontext(), store.connection(write=True) as db:
            item = inventory(db, owner, cloud).get(project)
            if not item:
                raise HTTPException(404, "项目不存在")
            if item["blocked"]:
                raise HTTPException(409, "请先结束任务、确认云端状态或清理依赖此项目的版本")
            for kind, uid in item["refs"]:
                changed = db.execute(f"DELETE FROM {TABLES[kind]} WHERE id=? AND owner=?", (uid, owner))
                if not changed.rowcount:
                    raise HTTPException(409, "项目已更新，请刷新页面")
                if kind == "workflows":
                    db.execute("DELETE FROM workflow_runs WHERE workflow_id=?", (uid,))
                if kind == "jobs" and store.studio:
                    db.execute("DELETE FROM import_codes WHERE job=?", (uid,))
                db.execute("INSERT OR IGNORE INTO pending_cleanup VALUES (?,?)", (kind, uid))
        reclaim()
        return {"deleted": project}
