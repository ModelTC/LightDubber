"""Run one complete dubbing API with a single-GPU or sequence-parallel TBDub renderer."""

import argparse
import json
import os
import signal
from contextlib import ExitStack
from pathlib import Path

from scripts.configure import ROOT, configure
from scripts.serve import (TOKENHUB, api_settings, configure_vram, executable, healthy, key, path_setting, port_url, run_directory,
                           sample_translation, service_environment, start_models, terminate)
from scripts.services import Services, check_ports, exclusive_data
from stages.checkpoints import FP8_WEIGHTS, is_packed

DEFAULT_MODEL = "deepseek-v4-1-flash-261017/huoshan_L/huoshan"


def tokenhub_key(path):
    if token := os.getenv("TOKENHUB_API_KEY"):
        return token
    for line in path.read_text().splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == "tokenhub":
            return fields[1]
    raise ValueError(f"Set TOKENHUB_API_KEY or add a 'tokenhub <key>' line in {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    devices = parser.add_mutually_exclusive_group(required=True)
    devices.add_argument("--gpu", type=int, help="Physical NVIDIA device index")
    devices.add_argument("--sp-gpus", metavar="IDS", help="Two, four or eight comma-separated NVIDIA indices for TBDub sequence parallelism. "
                         "The first device also runs the speech and face models.")
    parser.add_argument("--tts-backend", choices=("qwen3tts", "lightx2v"), default="qwen3tts")
    parser.add_argument("--key-file", type=Path, default=ROOT.parent / "key")
    parser.add_argument("--check-translation", action="store_true")
    parser.add_argument("--low-vram", action=argparse.BooleanOptionalAction,
                        help="Share one GPU between SAM and TBDub (default on for --gpu, DUB_LOW_VRAM=0 to disable)")
    args = parser.parse_args()
    if args.low_vram and args.sp_gpus:
        parser.error("--low-vram requires a single --gpu")
    if args.gpu is not None:
        gpus = [args.gpu]
    else:
        try:
            gpus = [int(index) for index in args.sp_gpus.split(",")]
        except ValueError:
            parser.error("--sp-gpus expects comma-separated NVIDIA indices")
        if len(gpus) != len(set(gpus)):
            parser.error("--sp-gpus requires distinct devices")
        # The fixed 512x512 window has 10240 tokens (reference and target) and 24 attention heads.
        if len(gpus) not in (2, 4, 8):
            parser.error("The L40S TBDub configuration supports sequence parallelism on 2, 4 or 8 GPUs")
    if min(gpus) < 0:
        parser.error("NVIDIA indices must be non-negative")

    gpu = gpus[0]
    gpu_ids = ",".join(map(str, gpus))
    tbdub_config = ROOT / "configs/tbdub_fp8_l40s.json"
    if args.sp_gpus:
        tbdub = json.loads(tbdub_config.read_text())
        tbdub["parallel"] = {
            "seq_p_size": len(gpus), "seq_p_attn_type": "ulysses", "seq_p_nvlink": False,
            "seq_p_quant_scheme": "fp8", "seq_p_tensor_fusion": True,
            "seq_p_prepost_backend": "triton", "seq_p_a2a_backend": "torch",
        }
    python = executable(os.getenv("DUB_PYTHON", ROOT / ".venv/bin/python"))
    models = path_setting("MODEL_DIR", ROOT / "models")
    translation_model = os.getenv("TRANSLATION_MODEL", DEFAULT_MODEL)
    if args.tts_backend == "lightx2v":
        settings = api_settings(translation_model=translation_model)
    else:
        settings = dict(translation_backend="openai_compatible",
                        translation_url=TOKENHUB,
                        translation_api_key_env="TOKENHUB_API_KEY",
                        translation_model=translation_model,
                        tts_python=path_setting("TTS_PYTHON", ROOT / ".venv-tts/bin/python"))
    config = configure(models, python, **settings,
                       translation_options=json.loads(os.getenv("TRANSLATION_OPTIONS", '{"thinking":{"type":"disabled"}}')))
    env = service_environment(config)
    env["PATH"] = os.pathsep.join((str(Path(python).parent), str(Path(python).resolve().parent), env["PATH"]))
    secrets = {"TOKENHUB_API_KEY": tokenhub_key(args.key_file)}
    env.pop("TOKENHUB_API_KEY", None)
    env.pop("LIGHTX2V_API_KEY", None)
    if args.check_translation:
        sample_translation(python, config, {**env, **secrets})
        return

    model_names = ["asr_model", "alignment_model", "diar_model", "sam_audio_model"]
    if args.tts_backend == "lightx2v":
        secrets["LIGHTX2V_API_KEY"] = key("LIGHTX2V_API_KEY")
    else:
        executable(config["tts_python"])
        model_names.append("tts_model")
    checkout = path_setting("LIGHTX2V_PATH", ROOT.parent / "LightX2V")
    fp8 = path_setting("DUB_FP8_DIR", models / "fp8-hub")
    for name in model_names:
        directory = fp8 / Path(config[name]).name
        if not is_packed(directory) or not (directory / FP8_WEIGHTS).is_file():
            raise FileNotFoundError(f"Missing standalone {name} checkpoint in {directory}")
        config[name] = str(directory.resolve())
    config["sam_audio_text_encoder"] = str(Path(config["sam_audio_model"]) / "t5-base")
    config["landmarker_model"] = str(fp8 / "tbdub" / "face_landmarker.task")
    config["loconet_model"] = str(fp8 / "loconet" / FP8_WEIGHTS)
    port = int(os.getenv("DUB_PORT_BASE", "18320")) + gpu
    lip = int(os.getenv("TBDUB_PORT_BASE", "18441")) + 2 * gpu
    check_ports([port, lip, lip + 1])
    config.update(gpu=gpu, tbdub_url=port_url(lip), comparison=False)
    env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", MODELSCOPE_OFFLINE="1")
    root = path_setting("DUB_RUN_ROOT", ROOT / "outputs") / "gpu-workers"
    data = root / f"gpu{gpu}" / "data"
    timeout = float(os.getenv("STARTUP_TIMEOUT", "1800"))
    env.setdefault("LIGHTDUBBER_SAM_COMPILE", "1")
    env.setdefault("LIGHTDUBBER_SAM_WARMUP_SECONDS", str(config["sam_audio_chunk_seconds"]))
    env.setdefault("LIGHTDUBBER_S3FD_FP16", "1")
    if args.tts_backend == "qwen3tts":
        env.setdefault("LIGHTDUBBER_TTS_CUDA_GRAPH", "1")
    env.setdefault("LIGHTDUBBER_ASR_CUDA_GRAPH", "1")
    env.setdefault("TORCHINDUCTOR_COMPILE_THREADS", "4")
    os.umask(0o077)
    with ExitStack() as locks:
        lock_fds = tuple(locks.enter_context(exclusive_data(root / f"gpu{device}" / "data"))
                         for device in sorted(gpus))
        directory = run_directory(root, f"gpu{gpu}")
        configure_vram(env, directory, False if args.sp_gpus else args.low_vram)
        config_path = directory / "config.json"
        config_path.write_text(json.dumps(config, indent=2) + "\n")
        if args.sp_gpus:
            tbdub_config = directory / "tbdub-sp.json"
            tbdub_config.write_text(json.dumps(tbdub, indent=2) + "\n")
        services = Services(directory, env)
        try:
            start_models(services, config, "api", [(gpu_ids, lip, lip + 1)], checkout, timeout,
                         tbdub_config=tbdub_config, tbdub_model_dir=fp8 / "tbdub")
            services.start("web", [python, "-m", "uvicorn", "web.server:create_app", "--factory",
                                   "--host", os.getenv("HOST", "127.0.0.1"), "--port", str(port),
                                   "--workers", "1", "--no-access-log"], pass_fds=lock_fds,
                           env=dict(DUB_CONFIG=str(config_path), DUB_DATA_DIR=str(data), DUB_GPUS=str(gpu),
                                    DUB_PYTHON=python, DUB_KEEP_FINAL_ONLY="1",
                                    **secrets))
            services.ready("web", port_url(port) + "/healthz", healthy, timeout)
            print(f"Worker ready at {port_url(port)} (pipeline GPU {gpu}, TBDub GPUs {gpu_ids})", flush=True)
            services.wait()
        finally:
            services.close()


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, terminate)
    main()
