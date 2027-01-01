"""Small, per-stage progress snapshots shared by batch jobs and editable runs."""

import json
import math
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


STAGES = {
    "prepare": "准备视频", "vision": "定位正在说话的人", "identity": "跨镜头追踪人物",
    "fusion": "绑定人物与台词", "source_separation": "分离人声与背景音",
    "source_timing": "校验对白时间", "speech": "准备翻译与配音", "audio_mix": "混合配音与背景音",
    "target": "准备口型片段", "rois": "定位嘴部区域", "render": "同步口型",
    "compose": "合成并导出视频", "adaptive_duration": "按配音调整画面时长", "report": "整理结果",
    "audio_nemotron3": "识别对白与说话人", "speaker_diarization": "识别原声和配音中的说话人",
    "speaker_vision": "定位原片说话人", "source": "读取原片", "recognition": "识别对白",
    "speakers": "识别说话人", "faces": "追踪人物", "binding": "匹配说话人", "face_edit": "定位人物",
    "dialogue_edit": "整理台词", "separation": "分离人声与背景音", "translation": "翻译台词",
    "translation_edit": "整理译文", "tts": "生成配音", "mix": "合成音轨", "lip_plan": "准备口型",
    "tbdub": "同步口型", "rewrite": "按时长改译", "retake": "重新配音", "review": "审校整段对白",
    "align": "对齐配音和字幕", "load": "加载模型", "load_translation": "加载并预热翻译模型",
    "load_render": "加载并预热口型模型", "load_tts": "加载配音模型", "retry": "请求失败，正在重试",
    "fp8": "首次转换口型权重", "release": "释放显存",
}


def snapshot(log):
    if log:
        try:
            data = json.loads(Path(log).with_suffix(".progress.json").read_text())
            if not isinstance(data, dict) or not isinstance(data.get("step"), str):
                return {}
            if not isinstance(data.get("at"), (int, float)) or not math.isfinite(data["at"]):
                return {}
            if "total" in data and not (isinstance(data.get("done"), int) and isinstance(data["total"], int)
                                        and 0 <= data["done"] <= data["total"]):
                return {}
            return data
        except (OSError, ValueError):
            pass
    return {}


def publish(step, done=None, total=None, *, attempt=None, log=None):
    log = log or os.getenv("DUB_STAGE_LOG")
    if not log:
        return
    event = {"step": step, "at": time.time()}
    if total:
        event.update(done=done, total=total)
    if attempt:
        event["attempt"] = attempt
    path = Path(log).with_suffix(".progress.json")
    # Requests, warmup and microbatches may finish on different worker threads.
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
            json.dump(event, out)
        tmp.replace(path)
    except OSError:
        # A progress snapshot is optional. Keep the original inference result or error.
        if tmp:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


@contextmanager
def loading(step="load", log=None):
    log = log or os.getenv("DUB_STAGE_LOG")
    previous = snapshot(log)
    publish(step, log=log)
    try:
        yield
    finally:
        if previous and snapshot(log).get("step") == step:
            publish(previous["step"], previous.get("done"), previous.get("total"),
                    attempt=previous.get("attempt"), log=log)


def activity(log, fallback, started, *, now=None, label=None, updated=None):
    now = time.time() if now is None else now
    data = snapshot(log)
    if data.get("at", 0) < started:
        data = {}
    step = data.get("step", fallback)
    elapsed = max(0, int(now - started))
    updated = data.get("at", updated or started)
    age = max(0, int(now - updated))
    kind = ("loading" if step.startswith("load") or step == "fp8" else
            "retry" if step in {"rewrite", "retake", "retry"} else "running")
    label = label or STAGES.get(step, "正在处理")
    if "total" in data:
        label += f" {data['done']}/{data['total']}"
    if data.get("attempt"):
        label += f" · 第 {data['attempt']} 轮"
    detail = f"已用 {elapsed // 60}:{elapsed % 60:02d} · {age} 秒前更新"
    # Silence is a reason to check logs, never proof that inference has stopped.
    if age >= 180:
        detail += " · 暂无新进度，可查看日志"
    elif kind == "loading" and os.getenv("DUB_STAGED") == "1":
        detail += " · 低显存模式按需加载，首次运行需要预热"
    return {**data, "step": step, "label": label, "detail": detail, "kind": kind,
            "elapsed_seconds": elapsed, "updated_at": updated, "quiet_seconds": age, "stale": age >= 180}
