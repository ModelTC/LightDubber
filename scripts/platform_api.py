"""LightX2V task API. No model runtime is needed for a hosted job."""

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
from http.client import HTTPException
import subprocess
import shutil
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid


class DownloadInterrupted(RuntimeError):
    pass


class PriceChanged(RuntimeError):
    def __init__(self, credits):
        super().__init__("The current price exceeds the approved estimate")
        self.credits = credits


class CloudTaskFailed(RuntimeError):
    def __init__(self, task, message):
        super().__init__(message)
        self.timed_out = any("timeout" in str(row.get("fail_msg", "")).lower()
                             for row in task.get("subtasks") or [] if isinstance(row, dict))


class ApiError(RuntimeError):
    def __init__(self, path, status, message):
        super().__init__(f"{path} returned HTTP {status}: {str(message)[:240]}")
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def probe(path, kind):
    result = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_entries",
                             "stream=codec_type,width,height,start_time,duration:format=duration",
                             "-of", "json", str(path.resolve())], capture_output=True, timeout=30, check=True)
    data = json.loads(result.stdout)
    streams = [s for s in data["streams"] if s["codec_type"] in ("video", "audio")]
    name = "video" if kind == "v" else "audio"
    stream = next((s for s in streams if s["codec_type"] == name), None)
    if not stream:
        raise ValueError(f"Expected a {name} track in {path}")
    # Older ffprobe versions count MP4 encoder padding in the container duration.
    if all(s.get("duration") for s in streams):
        starts = [float(s.get("start_time", 0)) for s in streams]
        seconds = max(t + float(s["duration"]) for s, t in zip(streams, starts)) - min(starts)
    else:
        seconds = float(data["format"]["duration"])
    if kind == "a":
        return seconds
    return dict(duration_seconds=seconds, width=stream["width"], height=stream["height"])


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as tmp:
        json.dump(data, tmp, indent=2, ensure_ascii=False)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


class Client:
    def __init__(self, base=None, *, api_key=None, download_cache=None):
        self.download_cache = download_cache
        self.base = (base or os.getenv("LIGHTX2V_API_URL") or "https://x2v.light-ai.top").rstrip("/")
        url = urlsplit(self.base)
        if not url.hostname or url.username or url.password or url.query or url.fragment or not (
            url.scheme == "https" or url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("Use an HTTPS API address or a loopback test server")
        self.key = os.getenv("LIGHTX2V_API_KEY") if api_key is None else api_key
        if not self.key:
            raise ValueError("Set LIGHTX2V_API_KEY for the selected cloud step")
        self.http = build_opener(NoRedirect())

    def call(self, path, body=None, *, key=None, **query):
        url = self.base + "/api/v1/" + path
        if query:
            url += "?" + urlencode(query)
        headers = {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        delays = (0, 1, 3, 6, 12, 24) if body is None else (0, 1, 3)
        for delay in delays:
            time.sleep(delay)
            try:
                with self.http.open(Request(url, data, headers), timeout=180) as response:
                    return json.load(response)
            except HTTPError as exc:
                if delay != delays[-1] and (exc.code == 429 or body is None and exc.code in (502, 503, 504)):
                    exc.close()
                    continue
                try:
                    message = json.loads(exc.read(8192)).get("message", "")
                except (ValueError, AttributeError):
                    message = ""
                raise ApiError(path, exc.code, message) from None
            except (OSError, HTTPException):
                if body is not None or delay == delays[-1]:
                    raise

    def download(self, file, target, *, task_id=None):
        url = file["url"]
        if url.startswith("./"):
            url = url[1:]
        if url.startswith("/"):
            url = self.base + url
        elif url.startswith("assets/"):
            url = self.base + "/" + url
        if not url.startswith(self.base + "/assets/task/result?"):
            raise ValueError("Unexpected result URL")
        target.parent.mkdir(parents=True, exist_ok=True)
        # Result URLs are short-lived and already signed. Never send the API key here.
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            part = Path(folder) / "download"
            with part.open("wb") as out:
                size = self._copy_result(url, out, target.name)
            if size and part.stat().st_size < size:
                cache = Path(folder)
                if task_id:
                    root = Path(os.getenv("XDG_STATE_HOME", Path.home() / ".local/state"))
                    identity = json.dumps([self.base, task_id, target.name, size])
                    cache = (self.download_cache or root / "lightdubber/downloads") / hashlib.sha256(identity.encode()).hexdigest()
                    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
                stride = (size + 3) // 4

                def fill(offset):
                    chunk = cache / str(offset)
                    stop = min(size, offset + stride)
                    with chunk.open("ab") as out:
                        if out.tell() > stop - offset:
                            raise ValueError(f"Invalid cached range: {chunk}")
                        if out.tell() < stop - offset:
                            self._copy_result(url, out, target.name, size, stop, offset)
                    return chunk

                with ThreadPoolExecutor(max_workers=4) as pool:
                    chunks = list(pool.map(fill, range(0, size, stride)))
                with part.open("wb") as out:
                    for chunk in chunks:
                        with chunk.open("rb") as src:
                            shutil.copyfileobj(src, out)
                if part.stat().st_size != size:
                    raise RuntimeError(f"Incomplete download: {target.name}")
                for chunk in chunks:
                    chunk.unlink()
                if task_id:
                    cache.rmdir()
            part.replace(target)

    def _copy_result(self, url, out, name, size=None, stop=None, offset=0):
        stalls = 0
        while stalls < 5:
            start = offset + out.tell()
            request = Request(url, headers={"Range": f"bytes={start}-{stop - 1}"}) if start or stop else url
            try:
                with self.http.open(request, timeout=min(60, 20 * (stalls + 1))) as response:
                    if start or stop:
                        span = f"bytes {start}-{stop - 1}/{size}"
                        if response.status != 206 or response.headers.get("Content-Range") != span:
                            raise RuntimeError(f"Invalid byte range for {name}")
                    elif "Content-Length" in response.headers:
                        size = stop = int(response.headers["Content-Length"])
                        # Large files can be resumed in independent ranges on a slow connection.
                        if size > 2 << 20 and response.headers.get("Accept-Ranges") == "bytes":
                            return size
                    while data := response.read1(64 * 1024):
                        if stop is not None and offset + out.tell() + len(data) > stop:
                            raise RuntimeError(f"Oversized download: {name}")
                        out.write(data)
                    if out.tell() and stop in (None, offset + out.tell()):
                        return size
                    if response.headers.get("Accept-Ranges") != "bytes":
                        break
            except HTTPError as exc:
                exc.close()
                if exc.code == 401:
                    raise DownloadInterrupted(f"Expired download link for {name}. Rerun to resume.") from None
                if exc.code not in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"HTTP {exc.code} downloading {name}") from None
            except (OSError, HTTPException):
                if stop is None:
                    out.seek(0)
                    out.truncate()
            if stop and offset + out.tell() == stop:
                return size
            stalls = stalls + 1 if offset + out.tell() == start else 0
            time.sleep(min(3, stalls))
        raise DownloadInterrupted(f"Incomplete download: {name}. Rerun to resume.")

    def quote(self, params, video, audio=None):
        task, model = params["task"], params["model_cls"]
        name = {"LightDubber": "LightDubber Pro", "SeedAudioDub": "Seed Audio 1.5"}.get(model, model)
        specs = self.call("model/specs", task=task, model_cls=model)["specs"]
        fields = next((s["parameters"] for s in specs if s["model_cls"] == model), {})
        if "include" not in fields or task == "dub" and "output_type" not in fields:
            raise ValueError(f"This endpoint does not support the requested {name} delivery")
        meta = {"video": probe(video, "v")}
        if task == "s2v":
            meta["audio_seconds"] = probe(audio, "a") if audio else meta["video"]["duration_seconds"]
        quote = self.call("billing/quote", {**params, "input_meta": meta})
        credits = quote["quoted_credits"]
        print(f"{name}: {credits} credits (estimate)", flush=True)
        return credits

    def recover(self, state, receipt):
        if not state.get("task_id"):
            found = self.call("task/query", dub_request_id=state["key"])
            if not found.get("task_id"):
                raise RuntimeError(f"Submission unconfirmed. Check {receipt} before submitting again.")
            state["task_id"] = found["task_id"]
            write_json(receipt, state)
        return state["task_id"]

    def cancel(self, receipt):
        state = json.loads(receipt.read_text())
        if state.get("api_url") != self.base:
            raise ValueError("Use the API address that issued this receipt")
        task_id = self.recover(state, receipt)
        self.call("task/cancel", {"task_id": task_id})
        print(f"Cancellation requested for {task_id}")

    def run(self, params, media, receipt, *, yes=False, retry_failed=False, timeout=14400, local_target=None,
            max_credits=None, cancel=None, on_status=None, require_receipt=False):
        from scripts.weights import sha256

        inputs = {k: sha256(v) for k, v in media.items()}
        request = json.dumps([self.base, params, inputs], sort_keys=True)
        digest = hashlib.sha256(request.encode()).hexdigest()
        if receipt.exists():
            state = json.loads(receipt.read_text())
            if state.get("local_target") != local_target:
                raise ValueError(f"Local dub language differs or is missing in {receipt}. "
                                 "Use a separate output and receipt for each language.")
            if state.get("digest") != digest:
                raise ValueError(f"Inputs changed. Choose another output or receipt path: {receipt}")
            task_id = self.recover(state, receipt)
            if retry_failed:
                if not yes or self.call("task/query", task_id=task_id)["status"] != "FAILED":
                    raise ValueError("Only a failed task can be retried with --yes")
                if max_credits is not None:
                    credits = self.quote(params, media["input_video"], media.get("input_audio"))
                    if credits > max_credits:
                        raise PriceChanged(credits)
                if cancel and cancel.is_set():
                    raise InterruptedError("Retry canceled")
                # If the response is lost, poll this task before offering another paid retry.
                state.pop("status", None)
                write_json(receipt, state)
                self.call("task/resume", {"task_id": task_id})
        else:
            if retry_failed or require_receipt:
                raise ValueError("A saved receipt is required to resume")
            print("Cloud inputs: " + ", ".join([*media, *[k for k in ("input_subtitles", "dubbing_config") if k in params]]))
            credits = self.quote(params, media["input_video"], media.get("input_audio"))
            if not yes:
                raise ValueError("Rerun with --yes to upload media and use credits")
            if max_credits is not None and credits > max_credits:
                raise PriceChanged(credits)
            state = {"api_url": self.base, "digest": digest, "key": uuid.uuid4().hex, "quoted_credits": credits}
            if local_target:
                state["local_target"] = local_target
            body = dict(params)
            for field, file in media.items():
                raw = file.read_bytes()
                if hashlib.sha256(raw).hexdigest() != inputs[field]:
                    raise ValueError(f"{file} changed during quoting")
                body[field] = {"type": "base64", "data": base64.b64encode(raw).decode("ascii")}
                del raw
            receipt.parent.mkdir(parents=True, exist_ok=True)
            if cancel and cancel.is_set():
                raise InterruptedError("Submission canceled")
            with receipt.open("x") as handle:
                json.dump(state, handle)
                handle.flush()
                os.fsync(handle.fileno())
            if on_status:
                on_status("SUBMITTING")
            accepted = self.call("task/submit", body, key=state["key"])
            del body
            state["task_id"] = accepted["task_id"]
        write_json(receipt, state)
        print(f"Task {state['task_id']} · receipt {receipt}", flush=True)
        deadline = time.monotonic() + timeout
        previous = None
        while time.monotonic() < deadline:
            if cancel and cancel.is_set():
                self.cancel(receipt)
                cancel = None
            task = self.call("task/query", task_id=state["task_id"])
            status = task["status"]
            if status != state.get("status"):
                print(status, flush=True)
                state["status"] = status
                write_json(receipt, state)
            if on_status and status != previous:
                on_status(status)
                previous = status
            if status == "SUCCEED":
                return task
            if status == "CANCEL":
                raise InterruptedError("Cloud task canceled")
            if status in ("FAILED", "REJECT"):
                hint = " Retry with --retry-failed --yes using the same receipt." if status == "FAILED" else ""
                raise CloudTaskFailed(task, f"Task {state['task_id']} ended with {status}.{hint}")
            time.sleep(3)
        raise TimeoutError("Task is still running. Rerun the same command to resume polling.")
