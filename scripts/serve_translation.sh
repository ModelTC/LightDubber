#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
TRANSLATION_BACKEND=${TRANSLATION_BACKEND:-lightllm}

export CUDA_VISIBLE_DEVICES=${GPU_ID:?Set GPU_ID to the translation GPU}
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-8}
MODEL_PATH=${MODEL_PATH:?Set MODEL_PATH to the Qwen3.5-9B directory}
MODEL_NAME=${MODEL_NAME:-qwen35-dubbing}
HOST=${HOST:-127.0.0.1}
PORT=${PORT:-18440}
GPU_MEMORY_UTILIZATION=${GPU_MEMORY_UTILIZATION:-0.75}
MODEL_MAX_LENGTH=${MODEL_MAX_LENGTH:-32768}

case "$TRANSLATION_BACKEND" in
  lightllm)
    exec "${LIGHTLLM_PYTHON:-$ROOT/.venv-lightllm/bin/python}" -m lightllm.server.api_server \
      --model_dir "$MODEL_PATH" --model_name "$MODEL_NAME" \
      --host "$HOST" --port "$PORT" --tp 1 --data_type bfloat16 \
      --disable_vision --disable_audio \
      --max_req_total_len "$MODEL_MAX_LENGTH" --running_max_req_size 8 \
      --graph_max_batch_size 8 --graph_split_batch_size 8 \
      --mem_fraction "$GPU_MEMORY_UTILIZATION" "$@"
    ;;
  vllm)
    if [[ ${DUB_STAGED:-0} == 1 ]]; then
      if [[ -n ${DUB_SLEEP_TOKEN:-} ]]; then
        export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
        set -- --enable-sleep-mode --middleware scripts.translation_cache.control "$@"
      fi
      set -- --enforce-eager --kv-cache-memory-bytes $((1536 * 1024 * 1024)) --max-num-batched-tokens 1024 "$@"
    fi
    exec "${VLLM_BIN:-vllm}" serve "$MODEL_PATH" \
      --served-model-name "$MODEL_NAME" \
      --host "$HOST" --port "$PORT" \
      --tensor-parallel-size 1 --dtype bfloat16 \
      --language-model-only --max-model-len "$MODEL_MAX_LENGTH" --max-num-seqs 8 \
      --gdn-prefill-backend triton \
      --gpu-memory-utilization "$GPU_MEMORY_UTILIZATION" \
      --default-chat-template-kwargs '{"enable_thinking":false}' "$@"
    ;;
  *)
    echo "Unsupported translation backend: $TRANSLATION_BACKEND (choose lightllm or vllm)" >&2
    exit 2
    ;;
esac
