"""Open a completed local dub as the first immutable revision of a Studio workflow."""

import json
import secrets
import threading
import time

from fastapi import HTTPException

from runtime.paths import JobPaths
from stages.lipsync.reuse import remember
from workflow.engine import execute, read_json, write_json
from workflow.nodes import TTS
from workflow.speech import line_cache, remember_lines
from workflow.templates import default_graph

_import_lock = threading.Lock()


def available(job, output):
    paths = JobPaths(output)
    return (job["status"] == "succeeded" and job["delivery"] is None and job["output_mode"] == "dubbing"
            and job["sync_lips"] and not job["dubbing_input"]
            and all(path.is_file() for path in (paths.final, paths.timed_plan, paths.source_audio_manifest,
                                                paths.dialogue, paths.speech / "assembly_request.json")))


def snapshot(root, paths, source, graph, config):
    request = read_json(paths.speech / "assembly_request.json")
    dialogue = read_json(paths.dialogue)
    # The final script includes duration fitting and review. Retain the original speaking windows.
    generated = {"duration_fit_complete", "duration_attempts", "selected_take", "selected_version"}
    lines = [{k: v for k, v in row.items() if k not in generated and (k == "tts_seed_index" or not k.startswith("tts_"))}
             for row in request["records"]]
    translation = {"source_plan": str(paths.timed_plan), "source_manifest": str(paths.source_audio_manifest),
                   "source_language": dialogue["source_language"], "target_language": dialogue["target_language"],
                   "utterances": lines}
    write_json(root / "translation.json", translation)
    write_json(root / "faces.json", {"vision": paths.vision, "identity": paths.identity})
    outputs = {
        "source": {"video": source}, "prepare": {"media": paths.media},
        "recognition": {"recognition": paths.recognition}, "faces": {"faces": root / "faces.json"},
        "binding": {"plan": paths.timed_plan}, "face_edit": {"plan": paths.timed_plan},
        "dialogue_edit": {"plan": paths.timed_plan}, "separation": {"audio": paths.source_audio_manifest},
        "translation": {"translation": root / "translation.json"},
        "translation_edit": {"translation": root / "translation.json"},
        "tts": {"dialogue": paths.dialogue}, "mix": {"mix": paths.audio_mix},
        "lip_plan": {"plan": paths.native_plan}, "tbdub": {"render": paths.render_manifest},
        "compose": {"video": paths.final, "report": paths.final.with_suffix(".json")},
    }
    result = execute(graph, config, root, lambda _: source, imported=outputs)
    if result["status"] != "succeeded":
        raise ValueError(result["error"])
    remember_lines(line_cache(root, translation, paths.source_audio_manifest, config, **TTS.defaults()), dialogue)
    for segment in read_json(paths.render_manifest).get("jobs", []):
        remember(root / "lip_segments", segment)
    return result


def open_job(store, job, config):
    # The job ID is server-generated and owner-checked. Reopening never replaces edits.
    workflow_id = job["id"]
    output = store.uploads.output(workflow_id)
    if not available(job, output):
        raise HTTPException(409, "此任务没有可校对的本地翻译记录")
    with _import_lock:
        job = store.uploads.job(workflow_id, job["owner"])
        with store.uploads.connection() as db:
            if db.execute("SELECT 1 FROM workflows WHERE id=? AND owner=?", (workflow_id, job["owner"])).fetchone():
                return workflow_id
        root = store.directory(workflow_id)
        source = store.uploads.upload_path(job["upload_id"])
        graph = default_graph(job["upload_id"], job["target_language"])
        nodes = {node["id"]: node["params"] for node in graph["nodes"]}
        nodes["recognition"]["language"] = job["source_language"]
        run_id = secrets.token_hex(16)
        directory = store.run_directory(workflow_id, run_id)
        try:
            result = snapshot(root, JobPaths(output), source, graph, config)
            write_json(directory / "request.json", {"sources": {job["upload_id"]: source}})
            write_json(directory / "result.json", result)
        except (OSError, ValueError, KeyError) as error:
            raise HTTPException(409, "校对所需的文件缺失或不兼容，请重新翻译") from error
        now = time.time()
        with store.uploads.connection(write=True) as db:
            row = db.execute("SELECT owner FROM jobs WHERE id=?", (workflow_id,)).fetchone()
            if not row or row["owner"] != job["owner"]:
                raise HTTPException(409, "项目已更改，请刷新页面")
            db.execute("INSERT INTO workflows VALUES (?,?,?,?,?,?)",
                       (workflow_id, job["owner"], job["filename"][:120], 1, json.dumps(graph), now))
            db.execute("INSERT INTO workflow_runs VALUES (?,?,?,?,?,?,?,?,?)",
                       (run_id, workflow_id, 1, json.dumps(graph), None, "succeeded", None, now, now))
        return workflow_id
