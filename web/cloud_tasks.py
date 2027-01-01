"""Run one confirmed cloud step and reuse the local queues for the other step."""

import json
import logging
import mimetypes
import os
import secrets
import threading
import time
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse

from runtime.progress import activity
from runtime.utils import read_json
from scripts.hybrid import platform_request, run_cloud, subtitle_file
from scripts.platform_api import ApiError, Client, CloudTaskFailed, DownloadInterrupted, PriceChanged
from stages.postprocess.subtitles import read_subtitles, write_jsonl, write_subtitles
from web.uploads import VIDEO_EXTENSIONS, probe_video, require_upload_space

AUDIO = ("result.wav", "result.srt", "result.jsonl", "result.source.jsonl")
FILES = {"mixed.wav": "result.wav", "final.mp4": "result.mp4", "translated.srt": "result.srt"}
ACTIVE = ("queued", "running", "canceling")
logger = logging.getLogger(__name__)


def cloud_params(plan):
    if plan["step"] == "lipsync":
        return platform_request("local", "api", None, "video")
    lips = "off" if plan["review"] else plan["lipsync"]
    output = "audio" if plan["review"] else plan["output_type"]
    extra = ["subtitles.srt", "subtitles.jsonl"]
    if output == "video" and lips != "local":
        extra.append("audio")
    if plan["dub"] == "seed" and not plan.get("texts"):
        extra.append("subtitles_source.jsonl")
    params = platform_request(plan["dub"], lips, plan["target"], output, extra)
    params["source_language"] = plan["source"]
    return params


def link(path, destination):
    if not destination.exists():
        os.link(path, destination)


class Projects:
    def __init__(self, app, enqueue):
        self.store = app.state.store
        self.state = app.state
        self.enqueue = enqueue
        self.root = self.store.settings.data_dir / "cloud"
        self.root.mkdir(exist_ok=True, mode=0o700)
        self.active = {}
        self.lock = threading.Lock()
        with self.store.connection(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS cloud_projects (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, status TEXT NOT NULL, updated REAL NOT NULL,
                data TEXT NOT NULL, child TEXT, revision INTEGER DEFAULT 1, edits TEXT)""")
            db.execute("UPDATE cloud_projects SET status='interrupted' WHERE status IN ('queued','running','canceling')")
        self.store.cloud = True

    def row(self, owner, project):
        with self.store.connection() as db:
            row = db.execute("SELECT * FROM cloud_projects WHERE owner=? AND id=?", (owner, project)).fetchone()
        if row is None:
            raise HTTPException(404, "项目不存在")
        return row

    def plan(self, owner, body, client):
        plan = body.model_dump()
        if body.parent:
            row = self.row(owner, body.parent)
            parent = json.loads(row["data"])
            retarget = parent.get("translation_skipped", False)
            if row["status"] != "succeeded" or body.upload_id or any(
                    plan[k] != parent[k] for k in ("source", "dub", "lipsync", "output_type")):
                raise HTTPException(409, "请从原项目打开校对页")
            plan.update(upload_id=parent["upload_id"], workflow_id=parent.get("workflow_id"))
            if retarget:
                if body.review != parent["review"]:
                    raise HTTPException(409, "请保留原任务的校对设置")
                if body.target == parent["target"]:
                    raise HTTPException(422, "请选择其他目标语言")
                plan.update(retarget=True, revision=parent["revision"] if body.dub == "local" else row["revision"])
            elif body.review or body.target != parent["target"]:
                raise HTTPException(409, "请从原项目打开校对页")
            elif body.dub != "local":
                if body.revision != row["revision"]:
                    raise HTTPException(409, "译文已更新，请刷新页面")
                if row["edits"]:
                    plan["texts"] = json.loads(row["edits"])
                elif parent["review"]:
                    plan["reuse"] = True
                else:
                    raise HTTPException(422, "译文没有变化，无需再次配音")
        with self.store.connection() as db:
            upload = self.store.upload(db, plan["upload_id"], owner)
            if upload["status"] != ("submitted" if body.parent else "uploading") or upload["size"] != upload["offset"]:
                raise HTTPException(409, "视频上传未完成或已提交")
        if Path(upload["filename"]).suffix.lower() not in VIDEO_EXTENSIONS:
            raise HTTPException(422, "请选择视频文件")
        video = self.store.upload_path(plan["upload_id"])
        plan.update(filename=upload["filename"], duration=probe_video(video, self.store.settings))
        if body.dub == "local" or plan.get("reuse"):
            step = "local" if body.review or body.lipsync == "local" else "lipsync"
        else:
            step = "both" if body.lipsync == "api" and not body.review else "dub"
        plan["step"] = step
        # Only technical metadata is needed to quote. No video, audio or edited text leaves the server.
        plan["credits"] = 0 if step == "local" else client.quote(cloud_params(plan), video)
        return plan

    def start(self, owner, project, plan, key):
        require_upload_space(self.store.settings)
        with self.store.connection(write=True) as db:
            self.store.capacity(db, owner)
            if plan["parent"] and plan["dub"] != "local":
                current = db.execute("SELECT revision FROM cloud_projects WHERE id=? AND owner=?",
                                     (plan["parent"], owner)).fetchone()
                if not current or current["revision"] != plan["revision"]:
                    raise HTTPException(409, "译文已更新，请重新询价")
            elif not plan["parent"]:
                changed = db.execute("UPDATE uploads SET status='submitted' WHERE owner=? AND id=? "
                                     "AND status='uploading' AND size=offset", (owner, plan["upload_id"]))
                if not changed.rowcount:
                    raise HTTPException(409, "视频已提交，请在最近项目中查看")
            db.execute("INSERT INTO cloud_projects (id,owner,status,updated,data) VALUES (?,?,?,?,?)",
                       (project, owner, "queued", time.time(), json.dumps(plan)))
        self.launch(owner, project, plan, key)
        return {"id": project}

    def launch(self, owner, project, plan, key, retry_failed=False):
        cancel = threading.Event()
        with self.lock:
            self.active[project] = cancel
        thread = threading.Thread(target=self.run, args=(owner, project, plan, key, cancel, retry_failed), daemon=True)
        thread.start()

    def resume(self, owner, project, key, retry_failed=False, confirm_submit=False, approved_credits=None):
        row = self.row(owner, project)
        action = self.public(row)["resume"]
        if not action or retry_failed != (action == "retry") or confirm_submit != (action == "submit"):
            raise HTTPException(409, "任务状态已变化，请刷新后再试")
        if action not in ("local", "mix") and not key:
            raise HTTPException(403, "请重新连接原来的 API Key")
        plan = json.loads(row["data"])
        if approved_credits != plan.get("updated_credits"):
            raise HTTPException(409, "报价已变化，请刷新后确认最新费用")
        if approved_credits is not None:
            plan["credits"] = plan.pop("updated_credits")
        if action in ("retry", "poll", "download"):
            plan["require_receipt"] = True
        with self.store.connection(write=True) as db:
            self.store.capacity(db, owner)
            if not db.execute("UPDATE cloud_projects SET status='queued',data=? WHERE id=? AND status=? AND updated=?",
                              (json.dumps(plan), project, row["status"], row["updated"])).rowcount:
                raise HTTPException(409, "任务已在处理或已完成")
        self.launch(owner, project, plan, key, retry_failed)
        return {"id": project}

    def cancel(self, owner, project):
        self.row(owner, project)
        with self.lock:
            if event := self.active.get(project):
                event.set()
                with self.store.connection(write=True) as db:
                    db.execute("UPDATE cloud_projects SET status='canceling' WHERE id=? AND status IN ('queued','running')",
                               (project,))
        return self.get(owner, project)

    def run(self, owner, project, plan, key, cancel, retry_failed=False):
        folder = self.root / project
        plan.pop("error", None)

        plan["started_at"] = time.time()

        def update(stage, status="running", child=None, *, downloading=False):
            if status == "running" and cancel.is_set():
                status = "canceling"
            plan.update(stage_label=stage, progress=100 if status == "succeeded" else 0, downloading=downloading)
            with self.store.connection(write=True) as db:
                db.execute("UPDATE cloud_projects SET data=?,status=?,updated=?,child=? WHERE id=?",
                           (json.dumps(plan), status, time.time(), child, project))

        try:
            folder.mkdir(exist_ok=True, mode=0o700)
            media = {"input_video": self.store.upload_path(plan["upload_id"])}
            receipt = folder / "receipt.json"
            if plan.get("require_receipt") and not plan.get("local_lips") and not receipt.is_file():
                raise HTTPException(409, "原任务回执丢失，已停止提交。请在云端核对任务。")
            if plan["dub"] == "local" and not receipt.exists():
                self.mix(owner, folder, plan, update, cancel)
                if plan.get("translation_skipped"):
                    update("待选择语言", "succeeded")
                    return
            if plan["parent"] and plan["dub"] != "local" and not plan.get("retarget"):
                original = self.root / plan["parent"]
                for name in AUDIO if plan.get("reuse") else ("result.source.jsonl",):
                    if (original / name).is_file():
                        link(original / name, folder / name)
            if cancel.is_set():
                raise InterruptedError
            step = plan["step"]
            if step != "local" and not plan.get("local_lips"):
                params = cloud_params(plan)
                if step == "lipsync":
                    media["input_audio"] = folder / "result.wav"
                    params["input_subtitles"] = subtitle_file(folder / "result.jsonl")
                if plan.get("texts"):
                    track = read_subtitles(self.root / plan["parent"] / "result.jsonl")
                    srt = folder / "review.srt"
                    write_subtitles(srt, [(r["start"], r["end"], t) for r, t in zip(track, plan["texts"], strict=True)])
                    params["dubbing_config"] = {"custom_subtitle": subtitle_file(srt)}
                label = {"both": "云端翻配与口型同步", "lipsync": "云端口型同步", "dub": "云端翻配"}
                update(label[step])

                def downloading(key, index, total):
                    name = {"video": "成片", "audio": "配音", "lipsync_report": "口型报告"}.get(key, "字幕")
                    update(f"正在下载{name}（{index}/{total}）", downloading=True)

                def status_changed(status):
                    plan["require_receipt"] = True
                    if status == "SUBMITTING":
                        update("提交云端任务")
                    elif status in ("CREATED", "PENDING", "RUNNING"):
                        update(label[step] if status == "RUNNING" else "云端排队中")

                client = Client(api_key=key, download_cache=folder / ".downloads")
                translated = run_cloud(client, params, media, folder / "result.mp4", receipt,
                                       yes=True, max_credits=plan["credits"], cancel=cancel,
                                       retry_failed=retry_failed, on_file=downloading, on_status=status_changed,
                                       require_receipt=plan.get("require_receipt", False))
                if not translated:
                    plan["translation_skipped"] = True
                elif "lipsync_report" in params.get("include", ()):
                    report = read_json(folder / "result.lipsync.json")
                    plan["video_mode"] = ("audio_only" if not report["rendered"] else
                                          "partially_lip_edited" if report["audio_only"] else "lip_edited")
                elif plan["lipsync"] == "off":
                    plan["video_mode"] = "audio_only"
            if plan["dub"] != "local" and not plan.get("translation_skipped") and (folder / "result.jsonl").is_file():
                # Hosted captions may split a line into several timed cues.
                plan["subtitle_count"] = len(read_subtitles(folder / "result.jsonl"))
            if not plan["review"] and plan["lipsync"] == "local" and not plan.get("translation_skipped"):
                self.lips(owner, folder, plan, update, cancel)
            update("待选择语言" if plan.get("translation_skipped") else "已完成", "succeeded")
        except InterruptedError:
            update("已取消", "canceled")
        except Exception as exc:  # noqa: BLE001 - a worker must always record a terminal state
            # Public API errors and signed download URLs may contain private data.
            logger.warning("Project %s stopped at %s (%s)", project, plan.get("stage_label"), type(exc).__name__)
            if isinstance(exc, ApiError) and exc.status in (401, 403):
                message = "API Key 无效或无权使用此服务，请在设置中重新连接。"
            elif isinstance(exc, ApiError) and exc.status == 402:
                message = "积分不足，请检查 LightX2V 账户余额。"
            elif isinstance(exc, PriceChanged):
                plan["updated_credits"] = exc.credits
                message = f"报价从 {plan['credits']} 积分变为 {exc.credits} 积分。确认后再继续。"
            elif isinstance(exc, DownloadInterrupted):
                message = "云端已完成，继续下载不会重复扣费。"
            elif isinstance(exc, CloudTaskFailed):
                message = "云端处理超时。" if exc.timed_out else "云端任务未完成。"
                message += "请核对任务状态和积分，重试前会再次确认。"
            elif isinstance(exc, HTTPException):
                message = exc.detail
            else:
                message = "处理未完成，请检查连接和任务状态。"
            plan["error"] = message
            update("处理失败", "failed")
        finally:
            with self.lock:
                if self.active.get(project) is cancel:
                    self.active.pop(project, None)

    def mix(self, owner, folder, plan, update, cancel):
        from studio.artifacts import RunArtifacts
        from studio.routes import RunInput
        from workflow.templates import default_graph

        studio = self.state.studio
        if not plan.get("workflow_id"):
            graph = default_graph(plan["upload_id"], plan["target"])
            next(n for n in graph["nodes"] if n["id"] == "recognition")["params"]["language"] = plan["source"]
            workflow = studio.store.save(owner, plan["filename"][:120], graph)
            plan.update(workflow_id=workflow["id"], revision=workflow["revision"])
        wid = plan["workflow_id"]
        if plan.get("retarget") and not plan.get("retargeted"):
            workflow = studio.store.get(wid, owner)
            graph = workflow["graph"]
            translation = next(n for n in graph["nodes"] if n["id"] == "translation")
            translation["params"]["target_language"] = plan["target"]
            plan["revision"] = studio.store.save(owner, workflow["name"], graph, wid, plan["revision"])["revision"]
            plan["retargeted"] = True
        update("本地翻译与配音", child=wid)
        check = not plan["parent"] or plan.get("retarget", False)
        run = plan.get("run_id")
        if not run or studio.queue.run_status(run) not in ("preparing", *ACTIVE, "succeeded"):
            run = studio.start(wid, RunInput(target="mix", revision=plan["revision"], check_language=check), owner)
        plan["run_id"] = run
        update("本地翻译与配音", child=wid)
        while studio.queue.run_status(run) in ("preparing", *ACTIVE):
            if cancel.is_set():
                studio.queue.cancel(run)
                raise InterruptedError
            time.sleep(1)
        if studio.queue.run_status(run) != "succeeded":
            raise HTTPException(409, "本地翻配未完成，请在「最近项目」里重试。")
        artifacts = RunArtifacts(studio.store, wid, run)
        if artifacts.language_required():
            plan["translation_skipped"] = True
            return
        nodes = read_json(artifacts.directory / "result.json")["nodes"]
        mix = artifacts.manifest(nodes["mix"]["outputs"]["mix"])
        dialogue = artifacts.manifest(nodes["tts"]["outputs"]["dialogue"])
        if not artifacts.register(mix["mixed_audio_path"]):
            raise ValueError("Missing mix")
        link(mix["mixed_audio_path"], folder / "result.wav")
        accepted = set(mix["metadata"]["accepted_replacement_ids"])
        cues = [(r["start"], r["end"], r["target_text"]) for r in dialogue["utterances"] if r["id"] in accepted]
        plan["stats"] = {"translated": sum(r.get("status") == "translated" or r["id"] in accepted
                                          for r in dialogue["utterances"]), "dubbed": len(cues)}
        track = write_subtitles(folder / "result.srt", cues)
        write_jsonl(folder / "result.jsonl", track["segments"])

    def lips(self, owner, folder, plan, update, cancel):
        from web.server import JobInput

        if cancel.is_set():
            raise InterruptedError
        plan["local_lips"] = True
        update("本地口型同步", child=folder.name)
        if not plan.get("job_id"):
            # Hand the local queue private links, so a rerender never consumes the original upload.
            def attach(source, name):
                upload = secrets.token_hex(16)
                path = self.store.upload_path(upload)
                path.parent.mkdir(mode=0o700)
                link(source, path)
                size = path.stat().st_size
                with self.store.connection(write=True) as db:
                    db.execute("INSERT INTO uploads (id,owner,filename,size,offset,created_at) VALUES (?,?,?,?,?,?)",
                               (upload, owner, name, size, size, time.time()))
                return upload

            cues = read_subtitles(folder / "result.jsonl")
            body = JobInput(output_mode="lipsync", input_subtitles=cues,
                            upload_id=attach(self.store.upload_path(plan["upload_id"]), plan["filename"]),
                            audio_upload_id=attach(folder / "result.wav", "mix.wav"))
            plan["job_id"] = self.enqueue(body, owner)["id"]
        else:
            self.state.worker.resume(plan["job_id"], owner)
        job = plan["job_id"]
        update("本地口型同步", child=job)
        while (row := self.store.job(job, owner))["status"] in ACTIVE:
            if cancel.is_set():
                self.state.worker.cancel(job, owner)
                raise InterruptedError
            time.sleep(1)
        if row["status"] != "succeeded":
            raise HTTPException(409, "本地口型同步未完成，云端配音已保留。")
        output = self.store.output(job)
        report = read_json(output / "report.json")
        plan["video_mode"] = report.get("video_mode")
        if report.get("lipsync_report"):
            link(output / "report.json", folder / "local-report.json")
        link(output / "final.mp4", folder / "result.mp4")

    def progress(self, row, data):
        child = row["child"]
        if child and child == data.get("workflow_id") and data.get("run_id"):
            from studio.artifacts import RunArtifacts
            store = self.state.studio.store
            run = store.run(child, data["run_id"], row["owner"])
            current = RunArtifacts(store, child, run["id"]).state(run).get("activity")
            if current:
                return current
        if child and child == data.get("job_id"):
            job = self.store.job(child, row["owner"])
            output = self.store.output(child)
            if job["status"] == "running" and (output / "run.json").is_file():
                state = read_json(output / "run.json")
                log = output / state["stage_log"] if state.get("stage_log") else None
                return activity(log, state.get("stage", "render"), job["updated_at"])
        return activity(None, "cloud", data.get("started_at", row["updated"]),
                        label=data.get("stage_label"), updated=row["updated"])

    def public(self, row):
        data = json.loads(row["data"])
        project = row["id"]
        folder = self.root / project
        prefix = f"/api/cloud/projects/{project}/files/"
        files = {"source": prefix + "source"}
        done = row["status"] == "succeeded"
        if row["status"] == "running":
            data["activity"] = self.progress(row, data)
        if done:
            files.update({k: prefix + k for k, name in FILES.items() if (folder / name).is_file()})
            if (folder / "local-report.json").is_file():
                data["lipsync_report"] = read_json(folder / "local-report.json").get("lipsync_report")
            elif (folder / "result.lipsync.json").is_file():
                data["lipsync_report"] = read_json(folder / "result.lipsync.json")
            if data.get("translation_skipped") and data["output_type"] == "video":
                files["final.mp4"] = files["source"]
        receipt = folder / "receipt.json"
        resumable = None
        if row["status"] in ("failed", "interrupted", "canceled"):
            if data.get("local_lips"):
                resumable = "local"
            elif receipt.is_file():
                try:
                    saved = read_json(receipt)
                except (OSError, ValueError):
                    saved = None
                if (isinstance(saved, dict) and saved.get("digest") and (saved.get("task_id") or saved.get("key"))
                        and isinstance(saved.get("status", ""), str)):
                    status = saved.get("status")
                    if status not in ("CANCEL", "REJECT"):
                        resumable = {"FAILED": "retry", "SUCCEED": "download"}.get(status, "poll")
                else:
                    data["receipt_unknown"] = True
                    data["error"] = "云端任务回执损坏，请先在平台核对任务。"
            elif data.get("require_receipt"):
                data["receipt_unknown"] = True
                data["error"] = "原任务回执丢失，请先在平台核对任务。"
            else:
                resumable = "mix" if data["step"] == "local" else "submit"
        if resumable not in ("submit", "retry"):
            data.pop("updated_credits", None)
        data.pop("require_receipt", None)
        data.pop("texts", None)
        data.pop("upload_id", None)
        return {**data, "id": project, "status": row["status"], "updated_at": row["updated"],
                "resume": resumable, "files": files, "source_language": data["source"], "target_language": data["target"],
                "can_review": done and not data.get("translation_skipped") and (folder / "result.jsonl").is_file(),
                "result_video_file": "final.mp4" if "final.mp4" in files else None, "result_audio_file": "mixed.wav"}

    def get(self, owner, project):
        return self.public(self.row(owner, project))

    def list(self, owner):
        with self.store.connection() as db:
            rows = db.execute("SELECT * FROM cloud_projects WHERE owner=? ORDER BY updated DESC", (owner,)).fetchall()
        return [self.public(row) for row in rows]

    def file(self, owner, project, name):
        data = self.get(owner, project)
        if name not in data["files"]:
            raise HTTPException(404, "文件不存在")
        if data["files"][name] == data["files"]["source"]:
            upload = json.loads(self.row(owner, project)["data"])["upload_id"]
            return FileResponse(self.store.upload_path(upload), media_type=mimetypes.guess_type(data["filename"])[0] or "video/mp4")
        return FileResponse(self.root / project / FILES[name])

    def script(self, owner, project):
        row = self.row(owner, project)
        if not self.public(row)["can_review"]:
            raise HTTPException(409, "没有可供校对的译文")
        folder = self.root / project
        track = read_subtitles(folder / "result.jsonl")
        source = folder / "result.source.jsonl"
        original = read_subtitles(source) if source.exists() else []
        edits = json.loads(row["edits"]) if row["edits"] else [t["text"] for t in track]
        lines = []
        for i, cue in enumerate(track):
            raw = original[i] if i < len(original) and len(original) == len(track) else next(
                (s for s in original if s["start"] < cue["end"] and cue["start"] < s["end"]), {})
            lines.append({"start": raw.get("start", cue["start"]), "end": raw.get("end", cue["end"]),
                          "text": raw.get("text", ""), "dubStart": cue["start"], "dubEnd": cue["end"],
                          "voiced": cue["text"], "target": edits[i]})
        return {"lines": lines, "revision": row["revision"]}

    def save(self, owner, project, body):
        row = self.row(owner, project)
        if json.loads(row["data"])["dub"] != "seed" or not self.public(row)["can_review"]:
            raise HTTPException(409, "此项目不支持重新翻配")
        track = read_subtitles(self.root / project / "result.jsonl")
        lines = [line.strip() for line in body.lines]
        if len(lines) != len(track) or any(not line or len(line) > 4096 or "\n\n" in line for line in lines):
            raise HTTPException(422, "请检查空白或过长的台词")
        edits = None if lines == [r["text"] for r in track] else json.dumps(lines)
        with self.store.connection(write=True) as db:
            changed = db.execute("UPDATE cloud_projects SET revision=revision+1,edits=? WHERE id=? AND revision=?",
                                 (edits, project, body.revision))
            if not changed.rowcount:
                raise HTTPException(409, "译文已更新，请刷新页面")
        return {"revision": body.revision + 1}
