"""Start the dubbing workbench with local models or APIs."""
import argparse
import getpass
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from runtime.config import load_config
from runtime.progress import loading
from scripts.configure import ROOT, configure
from scripts.services import Services, check_ports, exclusive_data

TOKENHUB = "https://tokenhub.sensetime.com/v1"
LIGHTX2V_API = "https://x2v.light-ai.top"


def arguments():
    parser = argparse.ArgumentParser(
        description=__doc__, epilog="Run 'bash scripts/serve.sh MODE --help' for model paths, GPUs and options.")
    modes = parser.add_subparsers(dest="mode", required=True, metavar="{local,api}")
    common = ("Standalone launch: MODEL_DIR (default models/) and LIGHTX2V_PATH (LightX2V checkout). "
              "DUB_GPUS selects pipeline workers; TBDUB_GPUS selects lip-sync replicas (comma-separated). "
              "DUB_RUN_ROOT controls log and data storage; PORT sets the web port.")
    local = "Local translation uses TRANSLATION_GPU. Override DUB_PYTHON, TTS_PYTHON, LIGHTLLM_PYTHON and TBDUB_PYTHON for existing environments."
    api = "Set TRANSLATION_MODEL, TOKENHUB_API_KEY and LIGHTX2V_API_KEY for API translation and voice cloning."
    for mode, description, settings in (("local", "Local translation and voice cloning", local),
                                        ("api", "TokenHub translation and LightX2V voice cloning", api),
                                        ("studio", "Editable node canvas at /studio", f"{local} {api}")):
        summary = {} if mode == "studio" else {"help": description}
        command = modes.add_parser(mode, description=description, epilog=f"{common} {settings}", **summary)
        source = command.add_mutually_exclusive_group()
        source.add_argument("--config", type=Path, help="Use this config and already-running model services")
        if mode == "studio":
            source.add_argument("--backend", choices=("local", "api"), help="Model stack to start (default: local)")
        if mode == "api":
            command.add_argument("--check-translation", action="store_true", help="Translate one sample and exit")
        command.add_argument("--public", action="store_true", help="Expose only the web UI through PUBLIC_TUNNEL")
    return parser.parse_args()


def port_url(port):
    return f"http://127.0.0.1:{port}"


def executable(value):
    command = shutil.which(str(value))
    if command is None:
        raise ValueError(f"Executable not found: {value}")
    return os.path.abspath(command)


def path_setting(name, default):
    return Path(os.getenv(name, default)).expanduser().absolute()


def key(name):
    value = os.getenv(name)
    if not value and sys.stdin.isatty():
        value = getpass.getpass(f"{name}: ")
    if not value:
        raise ValueError(f"Set {name} in the service environment")
    return value


def replicas():
    devices = [item.strip() for item in os.getenv("TBDUB_GPUS", "1").split(",")]
    valid = all(re.fullmatch(r"0|[1-9][0-9]*|GPU-[a-zA-Z0-9-]+|MIG-[a-zA-Z0-9/-]+", gpu) for gpu in devices)
    if not valid or len(set(devices)) != len(devices):
        raise ValueError("TBDUB_GPUS must be a comma-separated list of distinct devices")
    port = int(os.getenv("TBDUB_PORT", "18441"))
    metrics = int(os.getenv("TBDUB_METRIC_PORT", "18442"))
    return [(device, port + 2 * i, metrics + 2 * i) for i, device in enumerate(devices)]


def api_settings(*, translation_model=None):
    url = os.getenv("TRANSLATION_URL", TOKENHUB)
    voice_url = os.getenv("LIGHTX2V_BASE_URL") or os.getenv("STUDIO_URL", LIGHTX2V_API)
    voice = urlsplit(voice_url)
    voice_loopback = voice.scheme == "http" and voice.hostname in ("127.0.0.1", "::1")
    if urlsplit(url).scheme != "https" or (voice.scheme != "https" and not voice_loopback):
        raise ValueError("Remote API credentials require HTTPS; LightX2V HTTP is allowed only on loopback")
    return dict(translation_backend="openai_compatible", translation_url=url,
                translation_model=translation_model or os.environ["TRANSLATION_MODEL"],
                translation_api_key_env="TOKENHUB_API_KEY", tts_backend="lightx2v",
                tts_url=voice_url, tts_api_key_env="LIGHTX2V_API_KEY")


def configure_vram(env, directory, enabled=None):
    if enabled is None:
        value = env.get("DUB_LOW_VRAM", "1")
        if value not in ("0", "1"):
            raise ValueError("DUB_LOW_VRAM must be 0 or 1")
        enabled = value == "1"
    if enabled:
        env.setdefault("DUB_VRAM_LOCK", str(directory / "vram.lock"))
    else:
        env.pop("DUB_VRAM_LOCK", None)


def service_environment(config):
    env = dict(os.environ)
    direct = {"localhost", "127.0.0.1", "::1"}
    providers = {urlsplit(TOKENHUB).hostname, urlsplit(LIGHTX2V_API).hostname}
    hosts = {urlsplit(config.get(name, "")).hostname for name in ("translation_url", "tts_url")}
    bypass = dict.fromkeys(item for name in ("no_proxy", "NO_PROXY")
                           for item in env.get(name, "").split(",") if item)
    bypass.update(dict.fromkeys(sorted(direct | (providers & hosts))))
    env["no_proxy"] = env["NO_PROXY"] = ",".join(bypass)
    return env


def sample_translation(python, settings, env):
    script = """from contextlib import closing
import json, sys
from runtime.clients import Translator
with closing(Translator(*sys.argv[1:5], options=json.loads(sys.argv[5]))) as translate:
    print(translate("Translate into English: 好久不见。"), flush=True)
"""
    subprocess.run([python, "-c", script, settings["translation_url"], settings["translation_model"],
                    settings["translation_api_key_env"], settings["translation_backend"],
                    json.dumps(settings.get("translation_options", {}))], env=env, check=True)


def tunnel_command(origin):
    provider = os.getenv("PUBLIC_TUNNEL", "cloudflared")
    if provider == "cloudflared":
        return [executable(os.getenv("CLOUDFLARED_BIN", "cloudflared")), "tunnel", "--no-autoupdate",
                "--protocol", "http2", "--url", origin]
    if provider != "tunnl":
        raise ValueError("PUBLIC_TUNNEL must be cloudflared or tunnl")
    identity = Path(os.environ["TUNNL_KEY"]).expanduser().resolve(strict=True)
    known_hosts = Path(os.environ["TUNNL_KNOWN_HOSTS"]).expanduser().resolve(strict=True)
    return [executable("ssh"), "-n", "-T", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
            "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known_hosts}", "-o", "ExitOnForwardFailure=yes",
            "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=3", "-i", str(identity),
            "-R", f"80:{urlsplit(origin).netloc}", "stable@proxy.tunnl.gg", "output=json"]


def run_directory(root, mode):
    base = root / mode
    base.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=base))
    pending = base / f".latest-{run.name}"
    pending.symlink_to(run.name)
    pending.replace(base / "latest")
    return run


def fp8_config(directory, python, models, log=None):
    source = models / "tbdub_student.safetensors"
    target = directory.parent / f"tbdub_student_fp8_{source.stat().st_mtime_ns}.safetensors"
    if not target.exists():
        with loading("fp8", log):
            subprocess.run([python, "-m", "scripts.tbdub_fp8", source, target], check=True,
                           env={**os.environ, "CUDA_VISIBLE_DEVICES": ""})
    config = json.loads((ROOT / "configs/tbdub_server.json").read_text())
    config.update(dit_quantized=True, dit_quantized_ckpt=str(target), dit_quant_scheme="fp8-triton",
                  tbdub_projection_scheme="fp8-triton")
    path = directory / "tbdub_fp8.json"
    path.write_text(json.dumps(config, indent=2))
    return path


def start_models(services, config, backend, workers, checkout, timeout, *, tbdub_config=None, tbdub_model_dir=None):
    models = Path(config["models_dir"])
    waits = []
    if backend == "local":
        llm = config["translation_backend"]
        port = str(urlsplit(config["translation_url"]).port)
        env = dict(GPU_ID=os.getenv("TRANSLATION_GPU", "0"), PORT=port, HOST="127.0.0.1",
                   MODEL_PATH=str(path_setting("TRANSLATION_MODEL_PATH", models / "Qwen3.5-9B")),
                   MODEL_NAME=config["translation_model"], TRANSLATION_BACKEND=llm)
        if llm == "lightllm":
            env["LIGHTLLM_PYTHON"] = executable(os.getenv("LIGHTLLM_PYTHON", ROOT / ".venv-lightllm/bin/python"))
        services.start("translation", ["bash", "scripts/serve_translation.sh"], env=env)
        waits.append(("translation", config["translation_url"] + "/models",
                      lambda data: any(model["id"] == config["translation_model"] for model in data["data"])))
    tbdub_python = ROOT / ".venv-tbdub/bin/python" if tbdub_config else config["python"]
    python = executable(os.getenv("TBDUB_PYTHON", tbdub_python))
    if workers and not tbdub_config and services.env.get("DUB_FP8_LIPSYNC") == "1":
        tbdub_config = fp8_config(services.directory, python, models / "tbdub", services.env.get("DUB_STAGE_LOG"))
    for gpu, port, metric in workers:
        name = f"tbdub-{port}"
        env = dict(GPU_ID=gpu, HOST="127.0.0.1", PORT=str(port), METRIC_PORT=str(metric), PYTHON_BIN=python,
                   LIGHTX2V_PATH=str(checkout), MODEL_PATH=str(tbdub_model_dir or models / "tbdub"),
                   CONFIG_PATH=str(tbdub_config or ROOT / "configs/tbdub_server.json"),
                   LIGHTX2V_CACHE_DIR=str(services.directory / "tbdub-cache" / str(port)),
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        services.start(name, ["bash", "scripts/serve_lipsync.sh"], env=env, replica=True)
        waits.append((name, port_url(port) + "/health", healthy))
    for name, url, accept in waits:
        services.ready(name, url, accept, timeout)


def healthy(data):
    return data["status"] == "ok"


def attached_config(mode, path):
    config = load_config(path)
    translation, tts = config["translation_backend"], config["tts_backend"]
    if mode == "local":
        matches = translation in ("lightllm", "vllm") and tts == "qwen3tts"
    elif mode == "api":
        matches = translation == "openai_compatible" and tts in ("lightx2v", "openai_compatible")
    else:
        return config
    if not matches:
        raise ValueError(f"{mode} --config is incompatible with translation_backend={translation}, tts_backend={tts}")
    return config


def main():
    args = arguments()
    studio = args.mode == "studio"
    backend = (getattr(args, "backend", None) or "local") if studio else args.mode
    supplied = attached_config(args.mode, args.config) if args.config else None
    python = executable(os.getenv("DUB_PYTHON", supplied["python"] if supplied else ROOT / ".venv/bin/python"))
    port = int(os.getenv("PORT", "18321" if studio else "18320"))
    origin = port_url(port)
    run_root = path_setting("DUB_RUN_ROOT", ROOT / "outputs")
    data = path_setting("DUB_DATA_DIR", run_root / backend / "data")
    timeout = float(os.getenv("STARTUP_TIMEOUT", "300"))
    workers = []
    checkout = None
    secrets = {}
    if supplied is not None:
        config = supplied
    elif backend == "api":
        config = api_settings()
        secrets["TOKENHUB_API_KEY"] = key("TOKENHUB_API_KEY")
    else:
        config = dict(translation_backend=os.getenv("TRANSLATION_BACKEND", "lightllm"),
                      translation_url=port_url(int(os.getenv("TRANSLATION_PORT", "18440"))) + "/v1",
                      translation_model=os.getenv("TRANSLATION_MODEL", "qwen35-dubbing"),
                      tts_python=path_setting("TTS_PYTHON", ROOT / ".venv-tts/bin/python"))
        if config["translation_backend"] not in {"lightllm", "vllm"}:
            raise ValueError("Local TRANSLATION_BACKEND must be lightllm or vllm")
    env = service_environment(config)
    for name in {config.get("translation_api_key_env"), config.get("tts_api_key_env"), "TOKENHUB_API_KEY", "LIGHTX2V_API_KEY"}:
        if name in env:
            credential = env.pop(name)
            if name in (config.get("translation_api_key_env"), config.get("tts_api_key_env")):
                secrets[name] = credential
    if getattr(args, "check_translation", False):
        if args.public:
            raise ValueError("--check-translation does not start a public service")
        name = config["translation_api_key_env"]
        if name in secrets:
            env[name] = secrets[name]
        sample_translation(python, config, env)
        return
    if supplied is None:
        if backend == "api":
            secrets["LIGHTX2V_API_KEY"] = key("LIGHTX2V_API_KEY")
        else:
            executable(config["tts_python"])
        workers = replicas()
        checkout = Path(os.environ["LIGHTX2V_PATH"]).expanduser().resolve(strict=True)
        models = path_setting("MODEL_DIR", ROOT / "models")
        if not (checkout / "lightx2v").is_dir() or not (models / "tbdub").is_dir():
            raise ValueError("Check LIGHTX2V_PATH/lightx2v and MODEL_DIR/tbdub")
        config = configure(models, python, **config)
        config["tbdub_urls"] = [port_url(http) for _, http, _ in workers]
        config["tbdub_url"] = config["tbdub_urls"][0]
    ports = [port, *(p for _, http, metric in workers for p in (http, metric))]
    if workers and backend == "local":
        ports.append(urlsplit(config["translation_url"]).port)
    check_ports(ports)
    tunnel = tunnel_command(origin) if args.public else None
    os.umask(0o077)
    with exclusive_data(data) as lock_fd:
        directory = run_directory(run_root, backend)
        path = directory / "config.json"
        path.write_text(json.dumps(config, indent=2) + "\n")
        gpus = os.getenv("DUB_GPUS", "2")
        if len(workers) == 1 and workers[0][0] == gpus.strip():
            configure_vram(env, directory)
        services = Services(directory, env)
        page = "/studio" if studio else "/"
        try:
            if workers and env.get("DUB_STAGED") != "1":
                start_models(services, config, backend, workers, checkout, timeout)
            env = dict(DUB_CONFIG=str(path), DUB_DATA_DIR=str(data), DUB_GPUS=gpus, PORT=str(port))
            app = "studio.server:create_app" if studio else "web.server:create_app"
            command = [python, "-m", "uvicorn", app, "--factory", "--host", os.getenv("HOST", "127.0.0.1"), "--port", str(port),
                       "--workers", "1", "--timeout-keep-alive", "15", "--no-access-log",
                       "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"]
            services.start("web", command, env={**env, **secrets}, pass_fds=(lock_fd,))
            services.ready("web", origin + "/healthz", healthy, timeout)
            print("Local URL:", origin + page, flush=True)
            if env.get("DUB_STAGED", os.getenv("DUB_STAGED")) == "1":
                print("Low VRAM: the service is ready. Models load on demand and warm up on first use.", flush=True)
            if tunnel:
                services.start("tunnel", tunnel)
                print("Public URL:", services.public_url() + page, flush=True)
            services.wait()
        finally:
            services.close()


def terminate(signum, frame):
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, terminate)
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except KeyError as error:
        sys.exit(f"Missing setting: {error.args[0]}")
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
