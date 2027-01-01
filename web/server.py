"""One-click video translation UI, job endpoints and resident GPU workers."""

import asyncio
import fcntl
import hashlib
import json
import logging
import math
import os
import secrets
import shutil
import signal
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from importlib import import_module
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from runtime.config import ROOT, load_config
from runtime.languages import target_languages, SOURCE_LANGUAGES
from runtime.progress import STAGES, activity
from runtime.scheduler import socket_name
from runtime.utils import write_json
from web.service_profile import PROFILE_LABEL, job_models, service_profile
from web.store import Settings, Store
from web.uploads import STATIC, VIDEO_EXTENSIONS, create_upload_app, probe_video, require_upload_space

ARTIFACTS = {"mixed.wav", "final.mp4", "comparison.mp4", "source.txt", "translated.txt", "translated.srt", "report.json"}
PROGRESS_STAGES = ["prepare", "vision", "identity", "audio_nemotron3", "fusion", "source_separation",
                   "source_timing", "speech", "audio_mix", "target", "rois", "render", "compose", "report"]
STATS = ("translated", "preserved_original", "lip_edited", "partial_lip_edited", "audio_only")


class Retarget(BaseModel):
    target_language: str


class Cue(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str = Field(min_length=1, max_length=4096)


class JobInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    upload_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    source_language: str = Field(default="auto", pattern="^(auto|" + "|".join(SOURCE_LANGUAGES) + ")$")
    audio_upload_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    target_language: str | None = Field(default=None, description="See /api/bootstrap target_languages.dubbing for this service")
    output_mode: str = Field(default="dubbing", pattern=r"^(dubbing|lipsync)$")
    sync_lips: bool = True
    output_type: str = Field(default="video", pattern="^(audio|video)$")
    export_audio: bool = False
    reviewed: bool = False
    input_subtitles: list[Cue] | None = Field(default=None, min_length=1, max_length=5000)
    dubbing_input: str | None = Field(default=None, pattern="^(speech|soundtrack)$")
    request_id: str | None = Field(default=None, min_length=1, max_length=128)
    profile: str = Field(default="modern", pattern=r"^modern$")
    duration_mode: str = Field(default="fixed", pattern=r"^fixed$")


def read_json(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def public_completeness(report):
    if "audio_completeness" not in report:
        return None
    return {key: report["audio_completeness"][key] for key in
            ("recognized_dialogue", "replaced_dialogue", "preserved_target_language", "delivered_dialogue",
             "unreplaced_ids", "scope") if key in report["audio_completeness"]}


def public_video_result(report, state):
    result = {}
    if report.get("translation_skipped") == "auto_detected_same_as_target":
        result["translation_skipped"] = report["translation_skipped"]
        result["other_detected_languages"] = report.get("other_detected_languages", [])
    if report.get("content_verification") == "disabled":
        result["content_verification"] = "disabled"
    if report.get("video_mode") in {"lip_edited", "partially_lip_edited", "audio_only", "preserve_original", "subtitles"}:
        result["video_mode"] = report["video_mode"]
    return result


def result_video_name(row, state):
    if json.loads(row["options"]).get("output_type") == "audio":
        return "mixed.wav"
    if state.get("result_mode") != "passthrough_original":
        return "final.mp4"
    suffix = Path(row["filename"]).suffix.lower()
    return "final" + (suffix if suffix in VIDEO_EXTENSIONS else ".bin")


def resume_after_detection(output, row):
    state = read_json(output / "run.json")
    if state.get("result_mode") != "passthrough_original" or state["detected_source_language"] == row["target_language"]:
        return
    # Keep only language-independent checkpoints. A passthrough result includes a copy of the original.
    for name in ARTIFACTS | {result_video_name(row, state)}:
        (output / name).unlink(missing_ok=True)
    state["request"]["config"]["target_language"] = row["target_language"]
    completed = [step for step in state["completed"] if step in ("prepare", "audio_nemotron3")]
    write_json(output / "run.json", {"request": state["request"], "completed": completed, "status": "running"})


def completed_details(row, state, report, output):
    details = {"result_video_file": result_video_name(row, state),
               "stats": {key: report.get(key, 0) for key in STATS},
               "stage_seconds": state.get("stage_seconds", {}), **public_video_result(report, state)}
    if details["result_video_file"] == "mixed.wav":
        details["result_audio_file"] = details.pop("result_video_file")
    elif json.loads(row["options"]).get("export_audio"):
        details["result_audio_file"] = "mixed.wav"
    if "lipsync_report" in report:
        details["lipsync_report"] = report["lipsync_report"]
    if "subtitle_track" in report:
        details["subtitle_track"] = report["subtitle_track"]
    if row["source_language"] == "auto":
        detected = report.get("source_language") or state.get("detected_source_language")
        if detected in SOURCE_LANGUAGES:
            details["detected_source_language"] = detected
        languages = report.get("source_languages") or state.get("detected_source_languages", ())
        if languages:
            details["detected_source_languages"] = [code for code in languages if code in SOURCE_LANGUAGES]
    if not details.get("result_video_file") or state.get("result_mode") == "passthrough_original" or report.get("video_mode") == "subtitles":
        details["output_duration"] = row["duration"]
    else:
        timing = read_json(output / ("adaptive_duration.json" if row["duration_mode"] == "adaptive_video" else "compose.json"))
        if isinstance(timing.get("duration"), (int, float)):
            details["output_duration"] = timing["duration"]
    completeness = public_completeness(report)
    if completeness is not None:
        details["audio_completeness"] = completeness
    if timings := report.get("speech_timings"):
        details["speech_timings"] = {key: timings[key] for key in (
            "translation_seconds", "translation_wall_seconds", "translation_requests",
            "tts_seconds", "tts_batches", "tts_requested_utterances", "tts_cache_hits",
            "qwen_microbatches", "qwen_microbatch_rows"
        ) if key in timings}
    if "translation_review" in report:
        review = report["translation_review"]
        if row["delivery"] is not None and isinstance(review, dict):
            review = {k: review[k] for k in ("status", "policy") if k in review}
        details["translation_review"] = review
    return details


class Worker:
    def __init__(self, store):
        self.store = store
        self.settings = store.settings
        self.stop = threading.Event()
        self.wakeup = threading.Event()
        self.process_lock = threading.Lock()
        self.processes = {}
        self.active_jobs = {}
        self.slots = tuple(range(self.settings.jobs_per_gpu * len(self.settings.gpus)))
        self.ready = {slot: False for slot in self.slots}
        self.model_process = None
        self.model_socket = socket_name(self.settings.data_dir)
        self.threads = []
        self.lock_file = None
        self.studio = None

    def start(self):
        # 一个 HTTP 进程管理整个 GPU 池，不能再由 uvicorn 复制模型。
        self.lock_file = (self.settings.data_dir / "worker.lock").open("a")
        try:
            fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock_file.close()
            raise RuntimeError("Another worker owns this queue; start uvicorn with --workers 1") from None
        with self.store.connection(write=True) as db:
            db.execute("UPDATE jobs SET status='failed', error=?, updated_at=? WHERE status IN ('running','queued') AND profile!='modern'",
                       ("旧流程已停用，请重新提交视频", time.time()))
            db.execute("UPDATE jobs SET status='failed', error=?, updated_at=? "
                       "WHERE status IN ('running','queued') AND duration_mode!='fixed'",
                       ("旧版画面变速模式已停用，请重新提交视频", time.time()))
            db.execute("UPDATE jobs SET status='failed', error=?, updated_at=? WHERE status='running' AND recoveries>=1",
                       ("任务多次被服务重启中断，请重新上传", time.time()))
            db.execute("UPDATE jobs SET status='queued', recoveries=recoveries+1, updated_at=? WHERE status='running'", (time.time(),))
            placeholders = ",".join("?" for _ in self.settings.gpus)
            db.execute(f"UPDATE jobs SET assigned_gpu=NULL WHERE status='queued' AND assigned_gpu IS NOT NULL "
                       f"AND assigned_gpu NOT IN ({placeholders})", self.settings.gpus)
            if self.studio:
                db.execute("UPDATE workflow_runs SET status='interrupted' WHERE status IN ('preparing','running','queued','canceling')")
        self.store.recover_cleanup()
        thread = threading.Thread(target=self.start_models, name="model-scheduler", daemon=True)
        self.threads.append(thread)
        thread.start()

    def start_models(self):
        log_path = self.settings.data_dir / "model_scheduler.log"
        command = [self.settings.python, "-m", "runtime.scheduler", "--config", str(self.settings.config),
                   "--gpus", ",".join(map(str, self.settings.gpus)), "--socket", self.model_socket,
                   "--directory", str(self.settings.data_dir / "resident")]
        try:
            with log_path.open("ab") as log:
                with self.process_lock:
                    if self.stop.is_set():
                        return
                    self.model_process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=log,
                        text=True, start_new_session=True, pass_fds=(self.lock_file.fileno(),),
                        env={**os.environ, "PYTHONUNBUFFERED": "1"})
                ready = self.receive(self.model_process)
                if ready["type"] != "ready":
                    raise RuntimeError("Shared GPU pool did not finish model warmup")
                (self.settings.data_dir / "resident_models.json").write_text(json.dumps(ready["models"], indent=2))
                for slot in self.slots:
                    thread = threading.Thread(target=self.run, args=(slot,), name=f"dubbing-job-{slot}", daemon=True)
                    self.threads.append(thread)
                    thread.start()
                code = self.model_process.wait()
                if not self.stop.is_set():
                    raise RuntimeError(f"Shared GPU pool exited ({code}); inspect {log_path}")
        except Exception:
            if not self.stop.is_set():
                logging.exception("Shared model scheduler stopped")
                self.stop.set()
                with self.process_lock:
                    processes = list(self.processes.values())
                for process in processes:
                    self.terminate(process)
        finally:
            if self.model_process is not None:
                self.terminate(self.model_process)
                self.model_process.stdout.close()

    def close(self):
        self.stop.set()
        self.wakeup.set()
        if self.studio:
            self.studio.close()
        with self.process_lock:
            processes = list(self.processes.values())
        for process in processes:
            self.terminate(process)
        if self.model_process is not None:
            self.terminate(self.model_process)
        for thread in self.threads:
            thread.join(timeout=10)
        if self.lock_file is not None:
            self.lock_file.close()

    @staticmethod
    def terminate(process):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=5)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                pass
        # The pipeline can exit before a model subprocess handles SIGTERM.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)

    def resume(self, job_id, owner):
        store = self.store
        store.job(job_id, owner)
        root = store.output(job_id).parent
        with self.process_lock, store.connection(write=True) as db:
            row = db.execute("SELECT * FROM jobs WHERE id=? AND owner=?", (job_id, owner)).fetchone()
            if not row:
                raise HTTPException(404, "任务不存在")
            status = row["status"]
            if status in ("translated", "failed", "canceled"):
                if job_id in self.active_jobs.values():
                    raise HTTPException(503, "上次任务正在结束")
                store.capacity(db, owner)
                if status == "translated" and (root / "translate-only").exists():
                    (root / "translate-only").replace(root / "finish-only")
                if not (root / "finish-only").is_file():
                    inputs = (row["upload_id"], row["audio_upload_id"])
                    if (row["dubbing_input"] or row["delivery"] is not None or status == "translated"
                            or any(not store.upload_path(uid).is_file() for uid in inputs if uid)):
                        raise HTTPException(409, "任务所需的素材已不可用")
                (root / ".cancel").unlink(missing_ok=True)
                db.execute("UPDATE jobs SET status='queued', error='', recoveries=0, updated_at=? WHERE id=?",
                           (time.time(), job_id))
        self.wakeup.set()

    def cancel(self, job_id, owner):
        row = self.store.job(job_id, owner)
        with self.process_lock:
            process = next((self.processes[slot] for slot, active in self.active_jobs.items() if active == job_id), None)
            with self.store.connection(write=True) as db:
                changed = db.execute("UPDATE jobs SET status='canceled', updated_at=? WHERE id=? AND owner=? AND status IN ('queued','running','translated')", (time.time(), job_id, owner)).rowcount
                if not changed:
                    return
                if row["delivery"] is not None and process is not None:
                    (self.store.output(job_id).parent / ".cancel").touch()
        self.store.release_inputs(job_id)
        if row["delivery"] is not None:
            if process is None:
                self.store.release_files(job_id)
        elif process is not None:
            self.terminate(process)
        self.wakeup.set()

    def command(self, slot):
        request_gpu = self.settings.gpus[slot % len(self.settings.gpus)]
        return [self.settings.python, "-m", "runtime.worker", "--config", str(self.settings.config), "--gpu", str(request_gpu)]

    def status(self):
        with self.process_lock:
            return {"total_workers": len(self.slots), "ready_workers": sum(self.ready.values()),
                    "model_gpus": list(self.settings.gpus), "busy_workers": len(self.active_jobs),
                    "workers": [{"slot": slot, "ready": self.ready[slot], "busy": slot in self.active_jobs}
                                for slot in self.slots]}

    def claim(self, slot):
        with self.store.connection(write=True) as db:
            row = db.execute("SELECT j.*, u.filename FROM jobs j JOIN uploads u ON u.id=j.upload_id "
                             "WHERE j.status='queued' ORDER BY j.created_at LIMIT 1").fetchone()
            if self.studio:
                gpu = self.settings.gpus[slot % len(self.settings.gpus)]
                if run := self.studio.claim(db, gpu, row["created_at"] if row else math.inf):
                    return run
            if row is not None:
                # Retain the original request identity when resuming. GPU stages
                # themselves are dynamically dispatched and have no job affinity.
                gpu = row["assigned_gpu"] if row["assigned_gpu"] is not None else self.settings.gpus[slot % len(self.settings.gpus)]
                db.execute("UPDATE jobs SET status='running', assigned_gpu=?, updated_at=? WHERE id=?", (gpu, time.time(), row["id"]))
                row = {**row, "assigned_gpu": gpu}
            return row

    @staticmethod
    def receive(process):
        line = process.stdout.readline()
        if not line:
            raise RuntimeError("Video worker exited without a reply")
        return json.loads(line)

    def run_one(self, row, slot, process):
        job_id = row["id"]
        if shutil.disk_usage(self.settings.data_dir).free < self.settings.min_free_bytes:
            raise RuntimeError("Insufficient disk space to start a queued job")
        request = {**json.loads(row["options"]), "type": "run", "id": job_id, "source": str(self.store.upload_path(row["upload_id"])),
                   "dubbing_input": row["dubbing_input"], "source_filename": row["filename"], "keep_final_only": row["delivery"] is not None,
                   "output": str(self.store.output(job_id)), "source_language": row["source_language"],
                   "target_language": row["target_language"], "output_mode": row["output_mode"], "sync_lips": bool(row["sync_lips"]), "resume": True, "gpu": row["assigned_gpu"]}
        if row["audio_upload_id"]:
            request["target_audio"] = str(self.store.upload_path(row["audio_upload_id"]))
        with self.process_lock:
            if self.stop.is_set() or self.store.job(job_id)["status"] == "canceled":
                return
            self.store.output(job_id).parent.mkdir(exist_ok=True, mode=0o700)
            if row["delivery"] is None and row["source_language"] == "auto" and row["output_mode"] == "dubbing":
                resume_after_detection(self.store.output(job_id), row)
            self.active_jobs[slot] = job_id
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.flush()
        result = self.receive(process)
        if result["type"] != "done" or result["id"] != job_id:
            raise RuntimeError("Video worker replied to another job")
        if self.stop.is_set():
            return  # Leave interrupted work resumable for the next startup.
        output = self.store.output(job_id)
        state, report = read_json(output / "run.json"), read_json(output / "report.json")
        video = output / result_video_name(row, state)
        if result["ok"] and state.get("status") == "translated":
            with self.process_lock:
                with self.store.connection(write=True) as db:
                    db.execute("UPDATE jobs SET status='translated', updated_at=? WHERE id=? AND status='running'",
                               (time.time(), job_id))
                self.active_jobs.pop(slot, None)
            self.store.release_inputs(job_id)
            self.store.release_files(job_id)
            return
        success = result["ok"] and video.is_file() and video.stat().st_size > 0 and report.get("status") == "complete"
        if json.loads(row["options"]).get("export_audio"):
            success = success and (output / "mixed.wav").is_file()
        delivery = row["delivery"]
        if delivery is not None and success:
            artifacts = [video] if row["output_mode"] == "lipsync" else [video, output / "source.txt", output / "translated.txt"]
            success = all(path.is_file() and not path.is_symlink()
                          for path in artifacts)
            if success:
                summary = completed_details(row, state, report, output)
                summary["original_video_file"] = self.store.original_name(row["filename"])
                summary["models"] = job_models(state, {"models": []}, row["output_mode"])
                delivery = json.dumps(summary, ensure_ascii=False)
        if not result["ok"]:
            logging.error("Dubbing job %s failed: %s", job_id, result.get("error", ""))
        error = ""
        if not success:
            incomplete = read_json(output / "speech" / "incomplete.json")
            if incomplete.get("stage") == "duration_fit":
                count = len(incomplete.get("missing_dialogue", []))
                error = f"{count} 句译音在语速上限内放不进原时间线。请检查台词或尝试其他目标语种。"
            else:
                stage = STAGES.get(state.get("stage"), "任务初始化或交付")
                resume = "点击「继续处理」可复用已完成的步骤。" if delivery is None and not row["dubbing_input"] else ""
                error = f"「{stage}」未完成。{resume}请检查磁盘空间和服务日志。"
        with self.process_lock:
            with self.store.connection(write=True) as db:
                db.execute("UPDATE jobs SET status=?, error=?, delivery=?, updated_at=? WHERE id=? AND status='running'",
                           ("succeeded" if success else "failed", error, delivery, time.time(), job_id))
            self.active_jobs.pop(slot, None)
        self.store.release_files(job_id)

    def run(self, slot):
        log_path = self.settings.data_dir / f"worker_slot{slot}.log"
        while not self.stop.is_set():
            warmed = False
            process = None
            row = None
            try:
                with log_path.open("ab") as log:
                    descriptors = (self.lock_file.fileno(),)
                    with self.process_lock:
                        if self.stop.is_set():
                            break
                        process = subprocess.Popen(self.command(slot), cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=log, text=True, encoding="utf-8", bufsize=1, start_new_session=True, pass_fds=descriptors,
                            env={**os.environ, "CUDA_VISIBLE_DEVICES": "", "PYTHONUNBUFFERED": "1",
                                 "DUB_STAGE_SOCKET": self.model_socket,
                                 "DUB_WORKER_LOCK_FD": str(self.lock_file.fileno())})
                        self.processes[slot] = process
                    if self.receive(process)["type"] != "ready":
                        raise RuntimeError("Video worker did not initialize")
                    with self.process_lock:
                        self.ready[slot] = True
                    warmed = True
                    while not self.stop.is_set():
                        self.wakeup.clear()
                        if slot == 0:
                            self.store.expire_translations()
                        row = self.claim(slot)
                        if row is None:
                            self.wakeup.wait(1)
                            continue
                        if "workflow_id" in row.keys():
                            run, row = row, None
                            with self.process_lock:
                                self.active_jobs[slot] = run["id"]
                            self.studio.run(run)
                            with self.process_lock:
                                self.active_jobs.pop(slot, None)
                            continue
                        self.run_one(row, slot, process)
                        row = None
            except Exception:
                canceled = row is not None and self.store.job(row["id"])["status"] == "canceled"
                if not self.stop.is_set() and not canceled:
                    logging.exception("Video worker slot %s failed", slot)
                    if row is not None:
                        with self.store.connection(write=True) as db:
                            db.execute("UPDATE jobs SET status='failed', error=?, updated_at=? WHERE id=? AND status='running'",
                                       ("任务执行异常，请联系管理员查看服务日志", time.time(), row["id"]))
            finally:
                with self.process_lock:
                    self.ready[slot] = False
                    self.active_jobs.pop(slot, None)
                    self.processes.pop(slot, None)
                if process is not None:
                    self.terminate(process)
                    process.stdin.close()
                    process.stdout.close()
                if row is not None:
                    try:
                        self.store.release_files(row["id"])
                    except OSError:
                        logging.exception("Cannot reclaim files for job %s", row["id"])
            if not warmed:
                break
            self.stop.wait(1)


def create_app(settings=None, start_worker=True, *, enable_studio=False):
    settings = settings or Settings()
    store = Store(settings)
    worker = Worker(store)
    probe_slots = threading.BoundedSemaphore(len(settings.gpus))

    config = load_config(settings.config)
    adapter = import_module(config["dubbing_adapter"]) if config.get("dubbing_adapter") else None
    targets = target_languages(config["tts_backend"])
    profile = service_profile(config)

    @asynccontextmanager
    async def lifespan(app):
        if start_worker:
            if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
                raise RuntimeError("ffmpeg and ffprobe must be installed")
            if not profile["available"]:
                raise RuntimeError(profile["reason"])
            worker.start()
        try:
            yield
        finally:
            if start_worker:
                await asyncio.to_thread(worker.close)

    app = create_upload_app(store, profile, worker.status, lifespan, targets)
    app.state.worker = worker
    review = config["tts_backend"] == "qwen3tts" and not adapter and not settings.keep_final_only
    if enable_studio or review:
        from studio.import_job import available
        from studio.server import mount
        mount(app, store, worker, review)

    def public_job(row):
        output = store.output(row["id"])
        state = read_json(output / "run.json")
        stage = state.get("stage", "") if row["status"] != "queued" else ""
        completed = set(state.get("completed", []))
        stage_order = state.get("stage_order", PROGRESS_STAGES)
        finished = len(completed.intersection(stage_order))
        progress = round(100 * finished / max(1, len(stage_order)))
        compact = row["delivery"] is not None
        files = {} if compact else {"source": f"/api/jobs/{row['id']}/source"}
        with store.connection() as db:
            queue_position = db.execute("SELECT count(*) FROM jobs WHERE status='queued' AND created_at<=?", (row["created_at"],)).fetchone()[0] if row["status"] == "queued" else 0
        public = {key: row[key] for key in ("id", "status", "filename", "source_language", "target_language", "output_mode", "profile", "duration_mode", "duration", "created_at", "updated_at", "error")} | {
            "stages_done": finished, "stages_total": len(stage_order),
            "stage": stage, "stage_label": STAGES.get(stage, "等待处理"), "progress": progress,
            "sync_lips": bool(row["sync_lips"]), "queue_position": queue_position, "stats": {}, "files": files,
            "profile_label": "视频对口型" if row["output_mode"] == "lipsync" else PROFILE_LABEL,
            "models": job_models(state, profile, row["output_mode"]),
        }
        if row["output_mode"] == "archive":
            files["video"] = files.pop("source")
            public.update(profile_label="导入成片", result_video_file="video", progress=100, can_review=False)
            return public
        public["can_resume"] = (not compact and not row["dubbing_input"] and row["status"] in ("failed", "canceled")
                                and store.upload_path(row["upload_id"]).is_file())
        if row["status"] == "running":
            log = output / state["stage_log"] if state.get("stage_log") else None
            public["activity"] = activity(log, stage, row["updated_at"])
            public["stage_label"] = public["activity"]["label"]
        if compact and row["status"] == "succeeded" and row["upload_status"] != "released":
            public.update(status="running", stage="report", stage_label="正在清理临时文件")
        elif row["status"] == "succeeded":
            details = (json.loads(row["delivery"]) if compact else
                       completed_details(row, state, read_json(output / "report.json"), output))
            public["can_review"] = bool(review and available(row, output))
            public.update(details, stage="report", stage_label=STAGES["report"], progress=100)
            result_name = details.get("result_video_file") or details["result_audio_file"]
            allowed = {"source.txt", "translated.txt", "translated.srt", "mixed.wav", result_name} if compact else ARTIFACTS | {result_name}
            if compact:
                original = output / store.original_name(row["filename"])
                if original.is_file() and not original.is_symlink():
                    files["source"] = f"/api/jobs/{row['id']}/source"
            files.update({name: f"/api/jobs/{row['id']}/files/{name}" for name in sorted(allowed) if (output / name).is_file()})
        elif row["source_language"] == "auto":
            if state.get("detected_source_language") in SOURCE_LANGUAGES:
                public["detected_source_language"] = state["detected_source_language"]
            if state.get("detected_source_languages"):
                public["detected_source_languages"] = [c for c in state["detected_source_languages"] if c in SOURCE_LANGUAGES]
        return public

    @app.get("/healthz")
    def health():
        if start_worker and any(not thread.is_alive() for thread in worker.threads):
            raise HTTPException(503, "部分模型进程启动失败，请查看服务日志")
        pool = worker.status()
        return {"status": "ok" if not start_worker or pool["ready_workers"] == pool["total_workers"] else "warming", **pool}

    @app.post("/api/jobs", status_code=201)
    def submit_job(body: JobInput, request: Request):
        return enqueue(body, store.session(request, mutate=True), request.headers)

    def enqueue(body, owner, headers=None):
        lipsync = body.output_mode == "lipsync"
        if body.output_type == "audio":
            if "sync_lips" in body.model_fields_set and body.sync_lips:
                raise HTTPException(422, "Audio output cannot include lip sync")
            body.sync_lips = False
        if body.reviewed and body.dubbing_input != "soundtrack":
            raise HTTPException(422, "Reviewed subtitles require a supplied soundtrack")
        if (body.input_subtitles and not lipsync) or (lipsync and body.export_audio):
            raise HTTPException(422, "Unsupported audio or subtitle option for this mode")
        fields = {"input_subtitles", "output_type", "export_audio", "reviewed"}
        options = json.dumps(body.model_dump(include=fields, exclude_defaults=True), sort_keys=True)
        if lipsync:
            if not body.sync_lips:
                raise HTTPException(422, "视频对口型需要启用口型同步")
            if not body.audio_upload_id or body.audio_upload_id == body.upload_id or body.target_language:
                raise HTTPException(422, "对口型需要单独的目标音频，无需目标语言")
        elif body.target_language not in targets:
            raise HTTPException(422, "当前配音后端不支持该目标语种，请查询 /api/bootstrap")
        elif body.audio_upload_id or body.source_language == body.target_language:
            raise HTTPException(422, "译制需要不同的目标语种")
        if body.dubbing_input:
            if not adapter or lipsync or not body.request_id:
                raise HTTPException(422, "External dubbing input unavailable")
        elif adapter and not lipsync:
            raise HTTPException(403, "Missing dubbing input")
        if not profile["available"]:
            raise HTTPException(503, profile["reason"])
        upload_ids = [body.upload_id, body.audio_upload_id] if lipsync else [body.upload_id]

        job_id = (hashlib.sha256(f"{owner}:{body.request_id}".encode()).hexdigest()[:32]
                  if body.request_id else secrets.token_hex(16))

        def existing_job(db):
            if not body.request_id:
                return None
            row = db.execute("SELECT * FROM jobs WHERE id=? AND owner=?", (job_id, owner)).fetchone()
            if row is None:
                return None
            expected = body.model_dump(exclude=fields | {"request_id"})
            expected["options"] = options
            expected["target_language"] = body.target_language or ""
            if any(row[key] != value for key, value in expected.items()):
                raise HTTPException(409, "请求标识已用于不同任务")
            return public_job(store.job(job_id, owner))

        def check_uploads(db):
            for upload_id in upload_ids:
                row = store.upload(db, upload_id, owner)
                if row["status"] != "uploading" or row["offset"] != row["size"]:
                    raise HTTPException(409, "上传未完成或已提交")

        with store.connection() as db:
            if previous := existing_job(db):
                return previous
            check_uploads(db)
        with probe_slots:
            if lipsync:
                duration = probe_video(store.upload_path(body.upload_id), settings, require_audio=False)
                audio_duration = probe_video(store.upload_path(body.audio_upload_id), settings, audio_only=True)
                duration = min(duration, audio_duration)
                previous = 0
                for cue in body.input_subtitles or ():
                    if not previous <= cue.start < cue.end <= duration + .001:
                        raise HTTPException(422, "Subtitle outside the shared audio/video timeline")
                    previous = cue.end
            else:
                duration = probe_video(store.upload_path(body.upload_id), settings)
        require_upload_space(settings)
        now = time.time()
        with store.connection(write=True) as db:
            if previous := existing_job(db):
                return previous
            check_uploads(db)
            store.capacity(db, owner)
            db.execute("INSERT INTO jobs (id,owner,upload_id,audio_upload_id,source_language,target_language,output_mode,profile,duration_mode,duration,created_at,updated_at,delivery,sync_lips,dubbing_input,options) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (job_id, owner, body.upload_id, body.audio_upload_id, body.source_language, body.target_language or "",
                        body.output_mode, body.profile, body.duration_mode, duration, now, now, "{}" if settings.keep_final_only else None, int(body.sync_lips), body.dubbing_input, options))
            if body.dubbing_input:
                inputs = store.output(job_id).parent / "dubbing-input"
                inputs.mkdir(mode=0o700, parents=True, exist_ok=True)
                try:
                    adapter.prepare(config, body, headers, store.upload_path(body.upload_id), inputs)
                    if body.dubbing_input == "speech" and headers.get("X-Dub-Stage") == "translate":
                        (inputs.parent / "translate-only").touch()
                except Exception:
                    store.release_inputs(job_id)
                    raise
            db.executemany("UPDATE uploads SET status='submitted' WHERE id=?", [(value,) for value in upload_ids])
        worker.wakeup.set()
        return public_job(store.job(job_id, owner))

    @app.get("/api/jobs")
    def list_jobs(request: Request):
        owner = store.session(request)
        with store.connection() as db:
            rows = db.execute("SELECT j.*,u.filename,u.status AS upload_status FROM jobs j JOIN uploads u ON u.id=j.upload_id WHERE j.owner=? ORDER BY created_at DESC", (owner,)).fetchall()
        return {"jobs": [public_job(row) for row in rows], "service": worker.status()}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, request: Request):
        return public_job(store.job(job_id, store.session(request)))

    @app.post("/api/jobs/{job_id}/retranslate", status_code=202)
    def retranslate(job_id: str, body: Retarget, request: Request):
        owner = store.session(request, mutate=True)
        with worker.process_lock, store.connection(write=True) as db:
            row = store.job(job_id, owner)
            output = store.output(job_id)
            if (not review or row["status"] != "succeeded" or row["delivery"] is not None
                    or row["source_language"] != "auto" or row["output_mode"] != "dubbing"
                    or job_id in worker.active_jobs.values()
                    or read_json(output / "run.json").get("result_mode") != "passthrough_original"
                    or read_json(output / "report.json").get("translation_skipped") != "auto_detected_same_as_target"):
                raise HTTPException(409, "当前任务无法更换目标语言")
            if body.target_language not in targets or body.target_language == row["target_language"]:
                raise HTTPException(422, "请选择其他目标语言")
            store.capacity(db, owner)
            db.execute("UPDATE jobs SET target_language=?,status='queued',error='',recoveries=0,updated_at=? WHERE id=?",
                       (body.target_language, time.time(), job_id))
        worker.wakeup.set()
        return public_job(store.job(job_id, owner))

    @app.post("/api/jobs/{job_id}/continue")
    def continue_job(job_id: str, request: Request):
        owner = store.session(request, mutate=True)
        worker.resume(job_id, owner)
        return public_job(store.job(job_id, owner))

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str, request: Request):
        owner = store.session(request, mutate=True)
        await asyncio.to_thread(worker.cancel, job_id, owner)
        return public_job(store.job(job_id, owner))

    @app.get("/api/jobs/{job_id}/files/{filename}")
    def get_file(job_id: str, filename: str, request: Request):
        row = store.job(job_id, store.session(request))
        output = store.output(job_id)
        state = read_json(output / "run.json")
        if row["status"] != "succeeded" or row["delivery"] is not None and row["upload_status"] != "released":
            raise HTTPException(404, "文件不存在")
        if row["delivery"] is None:
            result_name = result_video_name(row, state)
            allowed = ARTIFACTS | {result_name}
            passthrough = state.get("result_mode") == "passthrough_original"
        else:
            details = json.loads(row["delivery"])
            result_name = details.get("result_video_file") or details["result_audio_file"]
            passthrough = details.get("translation_skipped") == "auto_detected_same_as_target"
            allowed = {result_name, "source.txt", "translated.txt", "translated.srt", "mixed.wav"}
        if filename not in allowed:
            raise HTTPException(404, "文件不存在")
        path = output / filename
        if not path.is_file() or path.is_symlink():
            raise HTTPException(404, "文件不存在")
        if filename == "report.json":
            report = read_json(path)
            models = job_models(state, profile, row["output_mode"])
            public = {key: report[key] for key in ("status", "automatic", "human_review_required", "source_language", "source_languages",
                                                   "target_language", "translation_review", "time_compression_policy", "max_tempo", "delivery_policy", *STATS) if key in report}
            if timing := report.get("timing_fit"):
                public["timing_fit"] = {key: timing[key] for key in ("policy", "max_tempo", "max_applied_tempo",
                                                                    "preferred_max_tempo", "accelerated_utterances",
                                                                    "borrowed_pause_utterances", "forced_speed_utterances",
                                                                    "padded_utterances")
                                        if key in timing}
            public.update(public_video_result(report, state))
            completeness = public_completeness(report)
            if completeness is not None:
                public["audio_completeness"] = completeness
            public.update(profile=row["profile"], output_mode=row["output_mode"], duration_mode=row["duration_mode"],
                          profile_label="视频对口型" if row["output_mode"] == "lipsync" else PROFILE_LABEL,
                          models=models)
            public["stage_seconds"] = state.get("stage_seconds", {})
            public["video"] = f"/api/jobs/{job_id}/files/{result_name}"
            public["utterances"] = [{key: row[key] for key in ("id", "source_text", "target_text", "audio", "video",
                                                               "source_language", "source_interval", "speaker_id",
                                                               "translatable_speech", "translation_review", "max_tempo",
                                                               "preferred_max_tempo", "time_compression", "timing_fallback",
                                                               "silence_padding_seconds", "duration_attempts",
                                                               "selected_version", "selected_take") if key in row}
                                     for row in report.get("utterances", [])]
            for row, published in zip(report.get("utterances", []), public["utterances"]):
                reason = row.get("video_reason", "")
                if reason:
                    published["video_reason"] = reason if reason in {"no_target_match", "unbound_speaker", "missing_core_face_track"} else "mouth_edit_unavailable"
            return JSONResponse(public, headers={"Content-Disposition": 'attachment; filename="report.json"'})
        media_type = {".wav": "audio/wav", ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
                      ".mkv": "video/x-matroska", ".avi": "video/x-msvideo", ".m4v": "video/mp4"}.get(path.suffix, "text/plain; charset=utf-8")
        video = filename == result_name or filename == "comparison.mp4"
        download_name = row["filename"] if filename == result_name and passthrough and filename != "mixed.wav" else filename
        return FileResponse(path, media_type=media_type, filename=download_name,
                            content_disposition_type="inline" if video else "attachment")

    @app.get("/api/jobs/{job_id}/source")
    def get_source(job_id: str, request: Request):
        row = store.job(job_id, store.session(request))
        path = store.upload_path(row["upload_id"])
        if row["delivery"] is not None:
            if row["status"] != "succeeded" or row["upload_status"] != "released":
                raise HTTPException(404, "文件不存在")
            path = store.output(job_id) / store.original_name(row["filename"])
        if not path.is_file() or path.is_symlink():
            raise HTTPException(404, "文件不存在")
        media_type = {".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo"}.get(Path(row["filename"]).suffix.lower(), "video/mp4")
        return FileResponse(path, media_type=media_type,
                            filename=row["filename"], content_disposition_type="inline")

    if review:
        from web.cloud import mount
        from web.projects import mount_imports
        mount(app, enqueue)
        mount_imports(app)

    @app.get("/classic" if review else "/")
    def index():
        return FileResponse(STATIC / "index.html")

    return app
