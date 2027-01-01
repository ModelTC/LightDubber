"""Upload a local video and download the dubbed video with both transcripts."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import errno
import hashlib
import sys
import json
import os
from pathlib import Path
import random
import socket
import tempfile
import time

import requests


def choose_worker(reservation=None, timeout=14400):
    """Select a ready worker, optionally reserving a free slot for a local submission."""
    base = int(os.getenv("DUB_PORT_BASE", "18320"))
    devices = os.getenv("DUB_GPUS", "0,1,2,3,4,5,6,7").split(",")
    urls = [f"http://127.0.0.1:{base + int(device)}" for device in devices]
    random.shuffle(urls)

    def probe(url):
        try:
            with requests.Session() as session:
                session.trust_env = False
                response = session.get(url + "/healthz", timeout=3)
                response.raise_for_status()
                pool = response.json()
                if pool["status"] == "ok":
                    return pool["busy_workers"], url, pool.get("total_workers", 1)
        except requests.RequestException:
            pass

    deadline = time.monotonic() + timeout
    with ThreadPoolExecutor(max_workers=len(urls)) as executor:
        while True:
            ready = [result for result in executor.map(probe, urls) if result is not None]
            if not ready:
                raise RuntimeError("No ready GPU worker at " + ", ".join(urls))
            ready.sort(key=lambda worker: worker[0])
            if reservation is None:
                return ready[0][1]
            for busy, url, total in ready:
                for slot in range(busy, total):
                    try:
                        reservation.bind(f"\0lightdubber-submit:{url}:{slot}")
                    except OSError as exc:
                        if exc.errno == errno.EADDRINUSE:
                            continue
                        raise
                    return url
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for an idle GPU worker")
            time.sleep(min(2, remaining))


def dub_video(source, target_language, output, api=None, source_language="auto", timeout=14400, output_mode="dubbing", target_audio=None, sync_lips=True, receipt=None, request_id=None, dubbing_input=None, attempt=0, progress_file=None, dub_stage=None,
              output_type="video", export_audio=False, input_subtitles=None, reviewed=False):
    if output_mode not in ("dubbing", "lipsync"):
        raise ValueError(f"Unknown output mode {output_mode!r}")
    source, output = Path(source), Path(output)
    if (output_mode == "lipsync") != bool(target_audio) or (target_audio and target_language):
        raise ValueError("Use target audio alone for lipsync and a target language for dubbing")
    deadline = time.monotonic() + timeout
    with requests.Session() as session, ExitStack() as reservation:
        state = {}
        if receipt:
            if not request_id or not api:
                raise ValueError("A durable request requires --request-id and --api")
            receipt = Path(receipt)
            receipt.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            import fcntl
            lock = reservation.enter_context(receipt.with_suffix(".lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX)
            if receipt.exists():
                state = json.loads(receipt.read_text())
                if state["request_id"] != request_id:
                    raise ValueError("Receipt belongs to another request")
        def persist(**values):
            state.update(values)
            if receipt:
                with tempfile.NamedTemporaryFile(mode="w", dir=receipt.parent, delete=False) as handle:
                    json.dump(state, handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(handle.name, receipt)

        if api:
            url = state.get("api", api.rstrip("/"))
        else:
            claim = reservation.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))
            url = choose_worker(claim, timeout)
        session.trust_env = False

        def request(method, path, **kwargs):
            response = session.request(method, url + path, timeout=(10, 120), **kwargs)
            if response.status_code in (408, 429, 502, 503, 504):
                raise requests.ConnectionError(f"Temporary upstream response {response.status_code}")
            if not response.ok:
                raise RuntimeError(f"{method} {path}: HTTP {response.status_code} {response.text[:400]}")
            return response

        if dub_stage == "finish" and not state.get("job_id"):
            raise RuntimeError("Missing translation receipt")
        if attempt < state.get("attempt", 0):
            raise RuntimeError("Stale dubbing attempt")
        if state.get("cookie"):
            session.headers["Cookie"] = "dub_session=" + state["cookie"]
        info = request("GET", "/api/bootstrap").json()
        if receipt:
            cookie = session.cookies[info.get("session_cookie", "dub_session")]
            if state.get("cookie") and cookie != state["cookie"]:
                raise RuntimeError("Upstream session expired; refusing to resubmit")
            # A new session gives a confirmed failed job a fresh upstream ID.
            # Lease recovery and ambiguous submissions must keep the original session.
            if dub_stage != "finish" and state.get("job_id") and attempt > state.get("attempt", 0):
                previous = request("GET", "/api/jobs/" + state["job_id"]).json()
                if previous["status"] in ("failed", "canceled"):
                    state.clear()
                    session.headers.pop("Cookie", None)
                    session.cookies.clear()
                    info = request("GET", "/api/bootstrap").json()
                    cookie = session.cookies[info.get("session_cookie", "dub_session")]
            persist(api=url, cookie=cookie, csrf=info["csrf_token"], request_id=request_id, attempt=attempt)
        targets = [entry["code"] for entry in info["languages"]]
        if output_mode == "dubbing" and target_language not in targets:
            raise ValueError(f"Unsupported dubbing target {target_language!r}. Available languages: {', '.join(targets)}")
        if source_language != "auto" and source_language not in {
                entry["code"] for entry in info.get("source_languages", info["languages"])}:
            raise ValueError(f"Unsupported source language {source_language!r}")
        session.headers["X-CSRF-Token"] = info["csrf_token"]

        def upload_file(path):
            upload = request("POST", "/api/uploads", json={"filename": path.name, "size": path.stat().st_size}).json()
            upload_path = "/api/uploads/" + upload["upload_id"]
            with path.open("rb") as video:
                offset = 0
                while chunk := video.read(upload["chunk_bytes"]):
                    result = request("PUT", upload_path, headers={"Upload-Offset": str(offset)}, data=chunk)
                    offset = result.json()["offset"]
            return upload["upload_id"]

        if state.get("job_id"):
            job = request("GET", "/api/jobs/" + state["job_id"]).json()
            if dub_stage == "finish" and (job["status"] == "translated" or
                    job["status"] in ("failed", "canceled") and attempt > state.get("finish_attempt", 0)):
                job = request("POST", "/api/jobs/" + job["id"] + "/continue").json()
                persist(finish_attempt=attempt)
        else:
            submission = state.get("submission")
            if submission is None:
                submission = {"upload_id": upload_file(source), "output_mode": output_mode}
                if target_audio:
                    submission["audio_upload_id"] = upload_file(Path(target_audio))
                else:
                    submission.update(target_language=target_language, source_language=source_language, sync_lips=sync_lips)
                if input_subtitles:
                    submission["input_subtitles"] = [json.loads(line) for line in input_subtitles.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
                if output_type == "audio":
                    submission.update(output_type="audio", sync_lips=False)
                if export_audio:
                    submission["export_audio"] = True
                if reviewed:
                    submission["reviewed"] = True
                if request_id:
                    submission["request_id"] = request_id
                persist(submission=submission)
            headers = {"X-Dub-Stage": dub_stage} if dub_stage else {}
            if dubbing_input:
                submission = {**submission, "dubbing_input": dubbing_input}
                headers["Authorization"] = "Bearer " + os.environ["LIGHTDUBBER_JOB_TOKEN"]
            job = request("POST", "/api/jobs", json=submission, headers=headers, allow_redirects=False).json()
            persist(job_id=job["id"])
        print(f"{url}  job {job['id']}", flush=True)
        if api:
            deadline = time.monotonic() + timeout
        stage, last_print = None, 0
        while job["status"] in ("queued", "running"):
            activity = job.get("activity") or {}
            progress = (job["status"], job["stage"], activity.get("label"))
            if progress != stage or time.monotonic() - last_print >= 30:
                if not api and job["status"] == "running":
                    reservation.close()  # The job now counts towards busy_workers.
                print(" · ".join(filter(None, (activity.get("label", job["stage_label"]), activity.get("detail")))), flush=True)
                last_print = time.monotonic()
                stage = progress
                if progress_file:
                    progress_file.write_text(job["stage"] or job["status"])
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Job {job['id']} is still {job['status']}")
            time.sleep(2)
            job = request("GET", "/api/jobs/" + job["id"]).json()
        if not receipt:
            reservation.close()
        if dub_stage == "translate" and job["status"] in ("translated", "succeeded"):
            return job["id"]
        if job["status"] != "succeeded":
            raise RuntimeError(f"Job {job['id']} {job['status']}: {job['error']}")
        result_file = job["result_audio_file" if output_type == "audio" else "result_video_file"]
        output = output.with_suffix(Path(result_file).suffix)
        if output.resolve() == source.resolve() or (target_audio and output.resolve() == Path(target_audio).resolve()):
            raise ValueError("Choose an output path different from the source")
        output.parent.mkdir(parents=True, exist_ok=True)
        files = {result_file: output}
        if output_mode == "dubbing":
            files.update({"source.txt": output.with_suffix(".source.txt"), "translated.txt": output.with_suffix(".translated.txt")})
        if export_audio:
            files[job["result_audio_file"]] = output.with_suffix(".wav")
        if "translated.srt" in job["files"]:
            files["translated.srt"] = output.with_suffix(".srt")
        if any(p.resolve() == source.resolve() or target_audio and p.resolve() == Path(target_audio).resolve()
               for p in files.values()):
            raise ValueError("A delivery path would overwrite an input")
        with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
            for name in files:
                with request("GET", job["files"][name], stream=True) as response, (Path(temporary) / name).open("wb") as handle:
                    for chunk in response.iter_content(1024 * 1024):
                        handle.write(chunk)
            for name, destination in files.items():
                (Path(temporary) / name).replace(destination)
        persist(result={key: job[key] for key in ("result_video_file", "result_audio_file", "translation_skipped", "subtitle_track", "lipsync_report") if key in job})
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--request-id")
    parser.add_argument("--dub-stage", choices=("translate", "finish"))
    parser.add_argument("--progress-file", type=Path, help="Publish the current processing stage")
    parser.add_argument("--attempt", type=int, default=0, help="Explicit retry number for a saved receipt")
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--target-language", help="Target language code, e.g. en or ja")
    parser.add_argument("--output-mode", choices=("dubbing", "lipsync"), default="dubbing")
    parser.add_argument("--no-sync-lips", action="store_false", dest="sync_lips")
    parser.add_argument("--dubbing-input", choices=("speech", "soundtrack"), help="Input supplied by the configured server adapter")
    parser.add_argument("--target-audio", type=Path)
    parser.add_argument("--output-type", choices=("video", "audio"), default="video")
    parser.add_argument("--export-audio", action="store_true")
    parser.add_argument("--input-subtitles", type=Path, help="Sentence-level JSONL for lip sync")
    parser.add_argument("--reviewed", action="store_true", help="Use a reviewed soundtrack even in the original language")
    parser.add_argument("--source-language", default="auto")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--api", help="Single worker URL (default: reserve an idle local GPU worker)")
    parser.add_argument("--timeout", type=float, default=14400, help="Seconds to wait for an idle worker and job completion")
    parser.add_argument("--cancel", action="store_true", help="Cancel the upstream job recorded in --receipt")
    args = vars(parser.parse_args())
    if args.pop("cancel"):
        path = args["receipt"]
        if path and path.exists():
            state = json.loads(path.read_text())
            if state.get("submission"):
                owner = hashlib.sha256(state["cookie"].encode()).hexdigest()
                job_id = hashlib.sha256(f"{owner}:{state['request_id']}".encode()).hexdigest()[:32]
                with requests.Session() as session:
                    session.trust_env = False
                    response = session.post(f"{state['api']}/api/jobs/{job_id}/cancel", timeout=15,
                                            cookies={"dub_session": state["cookie"]}, headers={"X-CSRF-Token": state["csrf"]})
                    if response.status_code != 404:
                        response.raise_for_status()
    else:
        try:
            print(dub_video(**args))
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as error:
            print(error, file=sys.stderr)
            sys.exit(75)
        except (RuntimeError, ValueError, OSError) as error:
            sys.exit(str(error))
        except KeyboardInterrupt:
            sys.exit(130)
