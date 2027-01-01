"""Resume public model files and publish only verified bytes. Uses system Python."""

import os
import shutil
import subprocess
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from scripts.download_recognition import MODELS
from scripts.download_sam_audio import HF_REPO, HF_REVISION, MODELSCOPE_REVISION, T5_REVISION
from scripts.weights import manifest, sha256


HUB = {
    **{subdir: (repo, revision) for repo, revision, subdir, _ in MODELS},
    "Qwen3-TTS-12Hz-1.7B-Base": ("Qwen/Qwen3-TTS-12Hz-1.7B-Base", "fd4b254389122332181a7c3db7f27e918eec64e3"),
    "Qwen3.5-9B": ("Qwen/Qwen3.5-9B", "c202236235762e1c871ad0ccb60c8ee5ba337b9a"),
    "tbdub": ("TaoLiveAIGC/TBDub", "b1ac43698859d35bca475301834be9d6133472e2"),
    "tbdub/hubert-large-ll60k": ("facebook/hubert-large-ll60k", "ff022d095678a2995f3c49bab18a96a9e553f782"),
    "SAM-Audio-Large-TV/t5-base": ("google-t5/t5-base", T5_REVISION),
}
DRIVE = {"loconet/loconet_unitalk.model": "10HvRqNO34QsJpZgQTMYZdIAW4A2kP5fw",
         "talknet/sfd_face.pth": "1KafnHz7ccT-3IyddBsL5yi2xGtxAKypt"}
BUFFALO = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
FACE = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"


def source(name, mirror):
    if mirror:
        if mirror.startswith(("http://", "https://")):
            return mirror.rstrip("/") + "/" + name
        return Path(mirror).expanduser() / name
    if name in DRIVE:
        return "https://drive.usercontent.google.com/download?export=download&confirm=t&id=" + DRIVE[name]
    if name == "tbdub/face_landmarker.task":
        return FACE
    endpoint = os.getenv("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
    folder, filename = name.split("/", 1)
    if name == "tbdub/Wan2.2_VAE.safetensors":
        repo, revision = "KlingTeam/X-Dub", "c84e9612b7c1160f06ea609882e12efd83cacbbe"
    elif folder == "SAM-Audio-Large-TV" and "/" not in filename:
        if os.getenv("SAM_AUDIO_DOWNLOAD_SOURCE", "modelscope") == "modelscope":
            return f"https://modelscope.cn/models/{HF_REPO}/resolve/{MODELSCOPE_REVISION}/{filename}"
        repo, revision = HF_REPO, HF_REVISION
    else:
        if name.rpartition("/")[0] in HUB:
            folder, _, filename = name.rpartition("/")
        repo, revision = HUB[folder]
    return f"{endpoint}/{repo}/resolve/{revision}/{filename}"


def transfer(origin, part, size, update, stop):
    offset = part.stat().st_size if part.exists() else 0
    if size and offset >= size:
        return
    if isinstance(origin, Path):
        stream = origin.open("rb")
        stream.seek(offset)
    else:
        request = Request(origin, headers={"Range": f"bytes={offset}-"} if offset else {})
        if origin.startswith("https://huggingface.co/") and os.getenv("HF_TOKEN"):
            request.add_unredirected_header("Authorization", "Bearer " + os.environ["HF_TOKEN"])
        try:
            stream = urlopen(request, timeout=45)
        except HTTPError as error:
            if error.code == 416 and offset:
                part.unlink()
            raise
        if stream.status == 206:
            if not stream.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                stream.close()
                raise ValueError("server returned the wrong byte range")
        else:
            offset = 0  # Server ignored Range. Never append a second copy.
    with stream, part.open("ab" if offset else "wb") as output:
        while not stop.is_set():
            block = stream.read(2 ** 20)
            if not block:
                break
            if size and output.tell() + len(block) > size:
                raise ValueError("file exceeds manifest size")
            output.write(block)
            update(output.tell())
    if stop.is_set():
        raise InterruptedError()
    if size and part.stat().st_size != size:
        raise ValueError(f"incomplete file ({part.stat().st_size}/{size} bytes)")


def reason(error):
    if isinstance(error, HTTPError):
        return f"HTTP {error.code}"
    if isinstance(error, URLError):
        return type(error.reason).__name__
    if isinstance(error, OSError):
        return error.strerror or type(error).__name__
    return str(error) if isinstance(error, ValueError) else type(error).__name__


def fetch(root, entries, *, mirror="", workers=2, retries=3):
    if not 1 <= workers <= 16 or not 0 <= retries <= 20:
        raise ValueError("Use 1–16 download workers and 0–20 retries")
    total = sum(row[0] for row in entries.values())
    sizes, done = {}, set()
    lock, archive_lock, stop = threading.Lock(), threading.Lock(), threading.Event()
    last = 0

    def show(name, count, status=""):
        nonlocal last
        with lock:
            sizes[name] = count
            if status:
                done.add(name)
            if not status and time.monotonic() - last < 2:
                return
            last = time.monotonic()
            current = sum(sizes.values())
            print(f"[{len(done)}/{len(entries)}] {current/1e9:.2f}/{total/1e9:.2f} GB "
                  f"({current/total:.1%}) {status or 'downloading'} {name}", flush=True)

    def extract(path):
        with archive_lock:
            archive = root / "insightface/buffalo_l.zip"
            if not archive.is_file():
                temporary = archive.with_suffix(".zip.part")
                transfer(BUFFALO, temporary, None, lambda _: None, stop)
                temporary.replace(archive)
            try:
                with zipfile.ZipFile(archive) as bundle, bundle.open(path.name) as source_file, \
                        path.with_name(path.name + ".part").open("wb") as target:
                    shutil.copyfileobj(source_file, target)
            except (zipfile.BadZipFile, KeyError):
                archive.unlink()
                raise

    def download(name):
        size, digest = entries[name]
        path = root / name
        if path.is_file() and path.stat().st_size == size and sha256(path) == digest:
            show(name, size, "verified")
            return
        path.parent.mkdir(exist_ok=True, parents=True)
        part = path.with_name(path.name + ".part")
        for attempt in range(retries + 1):
            if stop.is_set():
                return
            try:
                if not mirror and name.startswith("insightface/"):
                    extract(path)
                elif not mirror and name in DRIVE and attempt and shutil.which("gdown"):
                    subprocess.run(["gdown", "--continue", "--quiet", DRIVE[name], "-O", part], check=True)
                else:
                    transfer(source(name, mirror), part, size, lambda n: show(name, n), stop)
                if part.stat().st_size != size or sha256(part) != digest:
                    part.unlink()
                    raise ValueError("SHA-256 mismatch")
                part.replace(path)
                show(name, size, "ready")
                return
            except (OSError, HTTPException, ValueError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
                if stop.is_set():
                    return
                message = f"{name}: {reason(error)}"
                if attempt == retries:
                    raise RuntimeError(message) from None
                print(f"Retry {attempt + 1}/{retries} {message}", flush=True)
                stop.wait(min(2 ** attempt, 15))

    print(f"Checking {len(entries)} files ({total/1e9:.2f} GB). Existing files are checked against SHA-256.", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = [pool.submit(download, name) for name in entries]
        failures = []
        try:
            for future in as_completed(pending):
                try:
                    future.result()
                except (RuntimeError, OSError) as error:
                    failures.append(str(error))
                    print(f"Failed: {error}", flush=True)
        finally:
            stop.set()
        if failures:
            raise RuntimeError("\n".join(failures) + "\nCheck the source, free space and proxy. "
                               "Rerun the same command to resume, or set DUB_MODEL_MIRROR to a complete mirror.")
    print("All selected files passed SHA-256.", flush=True)


def install(root, local, **options):
    import fcntl

    root.mkdir(parents=True, exist_ok=True)
    with (root / ".download.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another download is using this model directory") from None
        fetch(root, manifest(local), **options)
