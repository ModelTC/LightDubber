"""Preflight and offline diagnostics. The controller needs only system Python."""

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from scripts.services import check_ports
from scripts.weights import check_weights, manifest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/dialogue.mp4"


def probe(name):
    """Run in the target venv so incompatible torch wheels never share a process."""
    if name == "cloud":
        import uvicorn
        import web.cloud
        return f"uvicorn {uvicorn.__version__}"

    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    torch.ones(1, device="cuda").sum().item()
    details = [f"torch {torch.__version__}", f"CUDA {torch.version.cuda}"]
    if name == "vllm":
        import vllm
        from transformers import AutoTokenizer
        details.append(f"vLLM {vllm.__version__}")
    if name == "tts":
        import soundfile
        from qwen_tts import Qwen3TTSModel
    if name in ("main", "tbdub"):
        import decord
        reader = decord.VideoReader(str(SAMPLE), num_threads=2)
        count = len(reader)
        for _ in range(count):
            reader.next()
        if not count:
            raise ValueError("empty video")
        details.append(f"Decord {count} frames")
    if name == "main":
        import cv2
        import onnxruntime
        from scenedetect import ContentDetector, detect
        from web.server import create_app
        from stages.recognition.model import transcribe_qwen3
        from stages.separation.model import load_sam

        scenes = detect(str(SAMPLE), ContentDetector(), start_in_scene=True)
        if not scenes:
            raise RuntimeError("no frames for scene detection")
        samples = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", SAMPLE,
                                           "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"])
        if not samples:
            raise RuntimeError("empty audio")
        details += [f"OpenCV {cv2.__version__}", f"{len(scenes)} scenes", f"{len(samples)/32000:.2f}s audio"]
    if name == "tbdub":
        import lightx2v
        import triton
        import diffusers
    return ", ".join(details)


def disk(path):
    return next(item for item in (path, *path.parents) if item.exists())


def reachable(url):
    try:
        with urlopen(Request(url, method="HEAD"), timeout=5):
            return True
    except HTTPError as error:
        return error.code in (401, 403, 405)
    except (OSError, ValueError):
        return False


class Checks:
    def __init__(self, quiet=False):
        self.rows = []
        self.quiet = quiet

    def add(self, level, name, detail):
        self.rows.append(dict(status=level, check=name, detail=detail))
        if not self.quiet:
            print(f"[{level}] {name}: {detail}", file=sys.stderr if level == "FAIL" else sys.stdout, flush=True)

    def host(self, args, runtime, models, *, installing=False):
        cloud = args.backend == "cloud"
        self.add("OK", "Host", f"{platform.system()} {platform.machine()}, Python {platform.python_version()}")
        if not cloud and not args.models_only:
            try:
                info = subprocess.check_output(["nvidia-smi", "-i", str(args.gpu),
                    "--query-gpu=name,driver_version,memory.total,memory.free", "--format=csv,noheader"],
                    stderr=subprocess.DEVNULL, timeout=12, text=True).strip()
                self.add("OK", "GPU, driver, total and free VRAM", info)
            except (OSError, subprocess.SubprocessError):
                self.add("WARN" if installing or args.preflight else "FAIL", "GPU",
                         "Check nvidia-smi and --gpu. Building packages without a GPU is supported.")
        if not args.models_only:
            ports = [os.getenv("PORT", "18320")]
            if not cloud:
                ports += [os.getenv("TBDUB_PORT", "18441"), os.getenv("TBDUB_METRIC_PORT", "18442")]
                if args.backend == "local":
                    ports.append(os.getenv("TRANSLATION_PORT", "18440"))
            try:
                ports = [int(p) if p.isdecimal() and len(p) <= 5 else 0 for p in ports]
                check_ports(ports)
                self.add("OK", "Ports", ", ".join(map(str, ports)))
            except (RuntimeError, ValueError) as error:
                self.add("WARN" if installing or args.packages_only else "FAIL", "Ports", str(error))
            tools = ["ffprobe"] if cloud else ["ffmpeg", "ffprobe"]
            if args.backend == "local":
                tools.append("sox")
            if installing or args.preflight:
                tools += ["uv"] if cloud else ["uv", "tar", "sha256sum", "curl"]
            for name in tools:
                try:
                    subprocess.run([name, "-version" if name.startswith("ff") else "--version"], timeout=12,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                    self.add("OK", name, "available")
                except (OSError, subprocess.SubprocessError):
                    optional = (args.preflight or installing) and name in ("uv", "sox", "ffmpeg")
                    detail = "Setup can install it in the user environment." if optional else "Missing or cannot run. Check PATH or rerun setup."
                    self.add("WARN" if optional else "FAIL", name, detail)
            run_root = Path(os.getenv("DUB_RUN_ROOT", ROOT / "outputs"))
            data = Path(os.getenv("DUB_DATA_DIR", run_root / args.backend / "data"))
            try:
                free_gb = int(os.getenv("DUB_MIN_FREE_GB", "20"))
                upload_mb = int(os.getenv("DUB_MAX_UPLOAD_MB", "1024"))
                if free_gb < 0 or upload_mb < 0:
                    raise ValueError
            except ValueError:
                self.add("FAIL", "Task disk", "Set DUB_MIN_FREE_GB and DUB_MAX_UPLOAD_MB to non-negative integers.")
            else:
                self.space("Task disk", data, free_gb * 2**30 + upload_mb * 2**20,
                           warning=installing or args.packages_only)
        if installing or args.preflight:
            if not args.models_only:
                self.space("Runtime disk", runtime, (1 if cloud else 40) * 2**30, warning=True)
            if not cloud and not args.packages_only:
                needed = sum(size for n, (size, _) in manifest(args.backend == "local").items()
                             if not (models / n).is_file() or (models / n).stat().st_size != size)
                self.space("Model disk", models, needed, warning=True)
            if not args.offline:
                urls = {}
                if not args.packages_only and args.mirror.startswith(("https://", "http://")):
                    urls["Model mirror"] = args.mirror
                if not args.models_only and not os.getenv("DUB_PACKAGE_DIR"):
                    urls["Python packages"] = os.getenv("UV_DEFAULT_INDEX", "https://pypi.org/simple/")
                    if not cloud:
                        urls.update(GitHub="https://github.com/", PyTorch="https://download.pytorch.org/whl/")
                if not cloud and not args.packages_only and not args.mirror:
                    urls.update(Hub=os.getenv("HF_ENDPOINT", "https://huggingface.co"),
                                ModelScope="https://modelscope.cn", Google="https://drive.google.com/")
                with ThreadPoolExecutor(max_workers=5) as pool:
                    for name, ok in zip(urls, pool.map(reachable, urls.values())):
                        self.add("OK" if ok else "WARN", name, "reachable" if ok else "check mirror or HTTPS_PROXY")

    def space(self, name, path, minimum, warning):
        try:
            free = shutil.disk_usage(disk(path.resolve())).free
        except (OSError, RuntimeError) as error:
            self.add("FAIL", name, f"Cannot access directory ({type(error).__name__}). Check path and permissions.")
            return
        self.add("OK" if free >= minimum else "WARN" if warning else "FAIL", name,
                 f"{free/2**30:.1f} GiB free, {minimum/2**30:.1f} GiB needed")

    def environments(self, args, runtime):
        names = {"local": ["main", "tts", "vllm", "tbdub"], "api": ["main", "tbdub"], "cloud": ["cloud"]}
        for name in names[args.backend]:
            python = runtime / name / "bin/python"
            if not python.is_file() or (name == "vllm" and not (python.parent / "vllm").is_file()):
                self.add("FAIL", name, "missing. Run setup --packages-only.")
                continue
            env = dict(os.environ, CUDA_VISIBLE_DEVICES=str(args.gpu), HF_HUB_OFFLINE="1",
                       VLLM_NO_USAGE_STATS="1", OMP_NUM_THREADS="2", PYTHONPATH=str(ROOT))
            if name == "tbdub":
                env["PYTHONPATH"] += os.pathsep + str(runtime / "LightX2V")
            if not self.quiet:
                print(f"Checking {name}...", flush=True)
            try:
                process = subprocess.run([python, "-m", "scripts.check_runtime", "--probe", name],
                                         capture_output=True, timeout=180, env=env, text=True, errors="replace")
            except (OSError, subprocess.TimeoutExpired) as error:
                self.add("FAIL", name, type(error).__name__)
                continue
            if process.returncode or not process.stdout.strip():
                summary = process.stderr.strip().splitlines()[-1:] or ["Probe failed"]
                kind = re.match(r"\w+(?:Error|Exception)", summary[0])
                self.add("FAIL", name, f"{kind[0] if kind else 'Probe failed'}. Run the {name} probe separately.")
                if not self.quiet:
                    print(summary[0][:350], file=sys.stderr)
                continue
            self.add("OK", name, process.stdout.strip().splitlines()[-1])
            if shutil.which("uv"):
                try:
                    check = subprocess.run(["uv", "pip", "check", "--python", python], text=True,
                                           capture_output=True, env=env, timeout=40)
                except (OSError, subprocess.TimeoutExpired) as error:
                    self.add("FAIL", name, f"uv pip check failed ({type(error).__name__}). Check uv and rerun.")
                    continue
                if check.returncode:
                    self.conflicts(name, check.stdout + "\n" + check.stderr)

    def conflicts(self, name, output):
        # Only waive declarations for features the probe actually exercised.
        verified = {}
        if name in ("main", "tbdub"):
            verified["The package `decord` was built for a different platform"] = "Decord decoded the sample"
        if name == "main":
            verified["The package `scenedetect` requires `opencv-python`, but it's not installed"] = (
                "SceneDetect ran with opencv-contrib-python")
        issues = [line.strip() for line in output.splitlines() if line.strip().startswith("The package ")]
        count = re.search(r"Found (\d+) incompatibilit", output)
        if issues and count and int(count[1]) == len(issues) and all(line in verified for line in issues):
            self.add("WARN", name, "Package metadata mismatch. " + ". ".join(verified[line] for line in issues) + ".")
        else:
            self.add("FAIL", name, f"Dependency conflict. Run uv pip check in {name}.")

    def weights(self, models, local):
        if not self.quiet:
            print("Checking model sizes and SHA-256...", flush=True)
        entries = manifest(local)
        files = size = 0
        last = time.monotonic()

        def verified(name, count):
            nonlocal files, size, last
            files += 1
            size += count
            if time.monotonic() - last >= 5:
                print(f"Verified {files}/{len(entries)} files ({size/1e9:.2f} GB): {name}", flush=True)
                last = time.monotonic()

        bad = check_weights(models, local, verify=True, progress=None if self.quiet else verified)
        if bad:
            self.add("FAIL", "Models", ", ".join(bad) + ". Repair with setup --models-only.")
        else:
            self.add("OK", "Models", f"{len(entries)} files, {sum(v[0] for v in entries.values())/1e9:.2f} GB, SHA-256")

    def finish(self):
        if self.quiet:
            print(json.dumps(self.rows, indent=2))
        if any(row["status"] == "FAIL" for row in self.rows):
            sys.exit(1)


def check(args, runtime, models):
    report = Checks(args.json)
    if not args.models_only or args.preflight:
        report.host(args, runtime, models)
    if not args.preflight:
        if not args.models_only:
            report.environments(args, runtime)
        if not args.packages_only and args.backend != "cloud":
            report.weights(models, args.backend == "local")
    report.finish()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--probe":
        print(probe(sys.argv[2]))
    else:
        os.execv(sys.executable, [sys.executable, str(ROOT / "lightdubber"), "check", "--backend", *sys.argv[1:]])
