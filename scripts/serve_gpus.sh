#!/usr/bin/env bash
# Each child owns one API, one GPU, one queue and one local lip-sync service.
set -eu
cd -- "$(dirname -- "$0")/.."
IFS=, read -ra devices <<< "${DUB_GPUS:-0,1,2,3,4,5,6,7}"
pids=()
stop() {
    trap - INT TERM HUP
    for pid in "${pids[@]}"; do kill -TERM "$pid" 2>/dev/null || true; done
    wait || true
}
trap 'stop; exit 143' TERM HUP
trap 'stop; exit 130' INT
for gpu in "${devices[@]}"; do
    "${DUB_PYTHON:-.venv/bin/python}" -m scripts.serve_gpu --gpu "$gpu" "$@" &
    pids+=("$!")
done
status=0
for pid in "${pids[@]}"; do wait "$pid" || status=$?; done
exit "$status"
