#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
DUB_ENV=${DUB_ENV:-$ROOT/.venv}
TTS_ENV=${TTS_ENV:-$ROOT/.venv-tts}
LIGHTLLM_ENV=${LIGHTLLM_ENV:-$ROOT/.venv-lightllm}
VLLM_ENV=${VLLM_ENV:-$ROOT/.venv-vllm}
TBDUB_ENV=${TBDUB_ENV:-$ROOT/.venv-tbdub}
TTS=local
TRANSLATION=external
TBDUB=0

usage() {
  cat <<'HELP'
Usage: bash scripts/install.sh [--tts local|api] [--translation vllm|lightllm] [--tbdub]

Install the main pipeline and local Qwen3-TTS (default).
  --tts api               Skip the local TTS environment; use a speech API.
  --translation lightllm  Also install the local LightLLM translation server.
  --translation vllm      Install the local vLLM translation server.
  --tbdub                 Install the pinned LightX2V lip-sync environment.

Requires uv, ffmpeg, ffprobe and (for local TTS) sox on PATH.
Set SGL_KERNEL_WHEEL to a PyTorch/CUDA-compatible FP8 kernel wheel to install it
in the main and local TTS environments. The L40S deployment used sgl-kernel 0.3.20.
Environments default to .venv, .venv-tts and .venv-lightllm.
This script does not change config.local.json or download model weights.
HELP
}

while (($#)); do
  case "$1" in
    --tts)
      case "${2:-}" in
        local|api) TTS=$2 ;;
        *) echo '--tts requires local or api' >&2; exit 2 ;;
      esac
      shift 2
      ;;
    --translation)
      if [[ "${2:-}" != lightllm && "${2:-}" != vllm ]]; then
        echo '--translation requires vllm or lightllm' >&2
        exit 2
      fi
      TRANSLATION=$2
      shift 2
      ;;
    -h|--help) usage; exit 0 ;;
    --tbdub) TBDUB=1; shift ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if ! command -v uv >/dev/null 2>&1; then
  echo 'uv is required. Install it with: python3 -m pip install uv' >&2
  exit 1
fi

install_cuda() {
  local environment=$1 backend=$2
  shift 2
  local options=(--torch-backend="$backend")
  if [[ -n ${DUB_PACKAGE_DIR:-} ]]; then
    options=(--no-index --find-links "$DUB_PACKAGE_DIR/wheels")
  fi
  uv pip install --python "$environment/bin/python" "${options[@]}" "$@"
}

[[ -x "$DUB_ENV/bin/python" ]] || uv venv --python 3.11 "$DUB_ENV"
requirements=(-r "$ROOT/requirements-unified.txt")
if [[ -n ${DUB_PACKAGE_DIR:-} ]]; then
  sed -n "s|https://github.com/huggingface/transformers/archive/|file://$DUB_PACKAGE_DIR/transformers-|p" \
    "$ROOT/requirements-unified.txt" > "$DUB_ENV/archives.txt"
  requirements+=(--overrides "$DUB_ENV/archives.txt")
fi
install_cuda "$DUB_ENV" cu128 "${requirements[@]}"
install_cuda "$DUB_ENV" cu128 --no-deps scenedetect==0.7.2
"$DUB_ENV/bin/python" "$ROOT/scripts/link_ffmpeg.py"
if [[ -n ${SGL_KERNEL_WHEEL:-} ]]; then
  uv pip install --python "$DUB_ENV/bin/python" --no-deps "$SGL_KERNEL_WHEEL"
fi

if [[ "$TTS" == local ]]; then
  if [[ ! -x "$TTS_ENV/bin/python" ]]; then
    uv venv --python 3.11 "$TTS_ENV"
  fi
  install_cuda "$TTS_ENV" cu128 \
    torch==2.8.0+cu128 torchaudio==2.8.0+cu128 -r "$ROOT/requirements-tts.txt"
  if [[ -n ${SGL_KERNEL_WHEEL:-} ]]; then
    uv pip install --python "$TTS_ENV/bin/python" --no-deps "$SGL_KERNEL_WHEEL"
  fi
fi

if [[ "$TRANSLATION" == lightllm ]]; then
  LIGHTLLM_REVISION=1b38e8d4e133874f1af8d0533c668d4fe66a306e
  if [[ ! -x "$LIGHTLLM_ENV/bin/python" ]]; then
    uv venv --python 3.10 --seed "$LIGHTLLM_ENV"
  fi
  uv pip install --python "$LIGHTLLM_ENV/bin/python" \
    -r "https://raw.githubusercontent.com/ModelTC/LightLLM/$LIGHTLLM_REVISION/requirements.txt" \
    --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match
  uv pip install --python "$LIGHTLLM_ENV/bin/python" --no-deps --no-build-isolation \
    "https://github.com/ModelTC/LightLLM/archive/$LIGHTLLM_REVISION.tar.gz"
fi

if [[ "$TRANSLATION" == vllm ]]; then
  [[ -x "$VLLM_ENV/bin/python" ]] || uv venv --python 3.11 "$VLLM_ENV"
  install_cuda "$VLLM_ENV" cu129 \
    vllm==0.19.1 transformers==4.57.6
fi

if ((TBDUB)); then
  revision=d511638a3c4f36a36bac2e3dcfffcd3037d178d4
  runtime=${DUB_RUNTIME:-$ROOT/.runtime}
  source_dir="$runtime/LightX2V-$revision"
  if [[ -e "$runtime/LightX2V" && ! -L "$runtime/LightX2V" ]]; then
    echo "Choose another DUB_RUNTIME to keep the existing $runtime/LightX2V" >&2
    exit 1
  fi
  if [[ ! -f "$source_dir/pyproject.toml" ]]; then
    mkdir -p "$runtime"
    archive="${DUB_PACKAGE_DIR:-$runtime}/LightX2V-$revision.tar.gz"
    if [[ -z ${DUB_PACKAGE_DIR:-} ]]; then
      curl -fLsS --retry 3 "https://github.com/ModelTC/LightX2V/archive/$revision.tar.gz" -o "$archive"
    fi
    echo "83ffe19c1d402a75c1eb505e6b0076aca5bba404bac660e53533b09b52703ae9  $archive" | sha256sum -c -
    tar -xzf "$archive" -C "$runtime"
  fi
  [[ -x "$TBDUB_ENV/bin/python" ]] || uv venv --python 3.11 "$TBDUB_ENV"
  install_cuda "$TBDUB_ENV" cu128 \
    torch==2.11.0+cu128 torchaudio==2.11.0+cu128 torchvision==0.26.0+cu128 -e "${source_dir}[tbdub]" \
    'transformers<5' diffusers==0.36.0
  ln -sfn "LightX2V-$revision" "$runtime/LightX2V"
fi

printf '\nPython environments ready.\n'
