"""Upload a local video and download the dubbed video with both transcripts."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import errno
import os
from pathlib import Path
import random
import socket
import tempfile
import time

import requests


def choose_worker(reservation=None, timeout=14400):
    """Select a ready worker, optionally reserving an idle port for a local submission."""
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
                    return pool["busy_workers"], url
        except requests.RequestException:
            pass

    deadline = time.monotonic() + timeout
    with ThreadPoolExecutor(max_workers=len(urls)) as executor:
        while True:
            ready = [result for result in executor.map(probe, urls) if result is not None]
            if not ready:
                raise RuntimeError("No ready GPU worker at " + ", ".join(urls))
            if reservation is None:
                return min(ready, key=lambda pair: pair[0])[1]
            for busy, url in ready:
                if busy:
                    continue
                try:
                    # Atomic across Linux clients, including the interval before the upload becomes a job.
                    reservation.bind("\0lightdubber-submit:" + url)
                except OSError as exc:
                    if exc.errno == errno.EADDRINUSE:
                        continue
                    raise
                return url
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for an idle GPU worker")
            time.sleep(min(2, remaining))


def dub_video(source, target_language, output, api=None, source_language="auto", timeout=14400, output_mode="dubbing", target_audio=None):
    if output_mode not in ("dubbing", "lipsync"):
        raise ValueError(f"Unknown output mode {output_mode!r}")
    source, output = Path(source), Path(output)
    if (output_mode == "lipsync") != bool(target_audio) or (target_audio and target_language):
        raise ValueError("Use target audio alone for lipsync and a target language for dubbing")
    deadline = time.monotonic() + timeout
    with requests.Session() as session, ExitStack() as reservation:
        if api:
            url = api.rstrip("/")
        else:
            claim = reservation.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))
            url = choose_worker(claim, timeout)
        session.trust_env = False

        def request(method, path, **kwargs):
            response = session.request(method, url + path, timeout=(10, 120), **kwargs)
            if not response.ok:
                raise RuntimeError(f"{method} {path}: HTTP {response.status_code} {response.text[:400]}")
            return response

        info = request("GET", "/api/bootstrap").json()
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

        submission = {"upload_id": upload_file(source), "output_mode": output_mode}
        if target_audio:
            submission["audio_upload_id"] = upload_file(Path(target_audio))
        else:
            submission.update(target_language=target_language, source_language=source_language)
        job = request("POST", "/api/jobs", json=submission).json()
        print(f"{url}  job {job['id']}", flush=True)
        if api:
            deadline = time.monotonic() + timeout
        stage = None
        while job["status"] in ("queued", "running"):
            progress = (job["status"], job["stage"])
            if progress != stage:
                print(f"{job['progress']}%  {job['stage_label']}", flush=True)
                stage = progress
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Job {job['id']} is still {job['status']}")
            time.sleep(2)
            job = request("GET", "/api/jobs/" + job["id"]).json()
        reservation.close()
        if job["status"] != "succeeded":
            raise RuntimeError(f"Job {job['id']} {job['status']}: {job['error']}")
        result_file = job["result_video_file"]
        output = output.with_suffix(Path(result_file).suffix)
        if output.resolve() == source.resolve() or (target_audio and output.resolve() == Path(target_audio).resolve()):
            raise ValueError("Choose an output path different from the source")
        output.parent.mkdir(parents=True, exist_ok=True)
        files = {result_file: output}
        if output_mode == "dubbing":
            files.update({"source.txt": output.with_suffix(".source.txt"), "translated.txt": output.with_suffix(".translated.txt")})
        with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
            for name in files:
                with request("GET", job["files"][name], stream=True) as response, (Path(temporary) / name).open("wb") as handle:
                    for chunk in response.iter_content(1024 * 1024):
                        handle.write(chunk)
            for name, destination in files.items():
                (Path(temporary) / name).replace(destination)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--target-language", help="Target language code, e.g. en or ja")
    parser.add_argument("--output-mode", choices=("dubbing", "lipsync"), default="dubbing")
    parser.add_argument("--target-audio", type=Path)
    parser.add_argument("--source-language", default="auto")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--api", help="Single worker URL (default: reserve an idle local GPU worker)")
    parser.add_argument("--timeout", type=float, default=14400, help="Seconds to wait for an idle worker and job completion")
    print(dub_video(**vars(parser.parse_args())))
