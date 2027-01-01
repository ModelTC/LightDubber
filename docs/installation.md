# Install and run LightDubber

[Project overview](../README.md) · [简体中文](installation.zh-CN.md)

| What you want to do | Mode | Browser address |
| --- | --- | --- |
| Upload a video and dub it with local models | [Local web service](#local) | `http://127.0.0.1:18320/` |
| Translate with TokenHub and clone voices with LightX2V API | [API-backed web service](#api) | `http://127.0.0.1:18320/` |
| Inspect intermediate results, correct a face, line, or timestamp, and rerun downstream nodes | [Studio node editor](#studio) | `http://127.0.0.1:18321/studio` |

The local and API modes use the same upload and results page. LightDubber Studio is the project's node editor and supports either model setup. LightX2V API is the hosted Fish S2 Pro voice cloning and synthesis service.

<a id="setup"></a>

## Install once

Run the commands from the LightDubber repository root on Linux with CUDA GPUs, FFmpeg (including `ffprobe`), `curl`, `unzip`, and `uv`. If the dependencies and models are installed, set the environment variables below and go straight to your launch mode.

Set the paths for the weights, lip-sync runtime, and output volume. Replace `/path/to/...` with actual paths. LightX2V requires a version with native TBDub support and `scikit-image` in its Python environment. The LightDubber and LightX2V processes must see the same absolute paths for cropped video and audio. [LightX2V installation](https://github.com/ModelTC/LightX2V)

```bash
export MODEL_DIR="$PWD/models"
export LIGHTX2V_PATH="/path/to/LightX2V"
export TBDUB_PYTHON="/path/to/lightx2v-env/bin/python"
export DUB_RUN_ROOT="$PWD/outputs"
```

Choose one installation below. For Studio, choose the one that matches its translation and voice backends. To reuse existing weights, set `MODEL_DIR` to the directory containing `tbdub/`, `loconet/`, and the other model folders.

**Local translation and synthesis.** The installer prepares the pipeline, LightLLM, and Qwen3-TTS environments.

```bash
bash scripts/install.sh --translation lightllm
bash scripts/download_models.sh all
```

**API translation and synthesis.** Recognition, alignment, speaker and face analysis, separation, and lip-sync still run locally. Download these three groups.

```bash
bash scripts/install.sh --tts api
for group in core recognition sam-audio; do
  bash scripts/download_models.sh "$group"
done
```

To reuse existing Python environments, set `DUB_PYTHON` for the pipeline, `LIGHTLLM_PYTHON` for local translation, and `TTS_PYTHON` for local synthesis. The model downloader uses `DUB_PYTHON` too. Model sources are listed in [SOURCES.json](../SOURCES.json).

<a id="local"></a>

## 1. Local web service

In this example GPU 0 hosts Qwen3.5-9B with LightLLM, GPU 1 runs TBDub, and GPU 2 processes uploaded videos. The classic UI adds GPU 2 to its shared model pool and runs Qwen3-TTS in microbatches. Substitute available GPU IDs on your machine.

```bash
TRANSLATION_GPU=0 TBDUB_GPUS=1 DUB_GPUS=2 bash scripts/serve.sh local
```

The launcher writes the configuration, starts the model services, and waits for the web workers to finish loading. Open `http://127.0.0.1:18320/`, upload a video, and select the target language.

<details>
<summary>Attach to independently deployed models, including models in separate containers</summary>

This example uses containers that share the host network or one network namespace. Run each block from the LightDubber repository root. Each shell needs its own model paths from the setup section. Mount working media at the same absolute paths in the web and TBDub containers. If both services already run, start at step 3.

**Step 1 · Translation container.** Set `MODEL_DIR` and point `LIGHTLLM_PYTHON` at this container's LightLLM environment.

```bash
GPU_ID=0 PORT=18440 MODEL_PATH="$MODEL_DIR/Qwen3.5-9B" MODEL_NAME=qwen35-dubbing \
  LIGHTLLM_PYTHON="${LIGHTLLM_PYTHON:-$PWD/.venv-lightllm/bin/python}" \
  bash scripts/serve_translation.sh
```

**Step 2 · TBDub container.** Export `MODEL_DIR`, `LIGHTX2V_PATH`, and `TBDUB_PYTHON` in this shell, then start the lip-sync service.

```bash
GPU_ID=1 PORT=18441 METRIC_PORT=18442 MODEL_PATH="$MODEL_DIR/tbdub" \
  PYTHON_BIN="$TBDUB_PYTHON" CONFIG_PATH="$PWD/configs/tbdub_server.json" \
  bash scripts/serve_lipsync.sh
```

**Step 3 · Web container.** In a third terminal, check that the model list contains `qwen35-dubbing` and TBDub reports `ok`. Generate the local configuration once, then launch the one-click page.

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18440/v1/models
curl --noproxy '*' -fsS http://127.0.0.1:18441/health

mkdir -p outputs/attached
"${DUB_PYTHON:-$PWD/.venv/bin/python}" scripts/configure.py --models "$MODEL_DIR" \
  --translation-backend lightllm --translation-url http://127.0.0.1:18440/v1 \
  --translation-model qwen35-dubbing --tts-backend qwen3tts \
  --tts-python "${TTS_PYTHON:-$PWD/.venv-tts/bin/python}" --output outputs/attached/config.json
DUB_GPUS=2 bash scripts/serve.sh local --config "$PWD/outputs/attached/config.json"
```

To open the Studio canvas instead, run `DUB_GPUS=2 bash scripts/serve.sh studio --config "$PWD/outputs/attached/config.json"`. When both pages run together, choose separate worker GPUs. Each model service writes logs to its own terminal and stops with `Ctrl+C` in that terminal.

</details>

<a id="api"></a>

## 2. API-backed web service

```bash
export TRANSLATION_MODEL="deepseek-v4-1-flash-261017/huoshan_L/huoshan"
TBDUB_GPUS=1 DUB_GPUS=2 bash scripts/serve.sh api
```

Enter `TOKENHUB_API_KEY` and `LIGHTX2V_API_KEY` at the hidden prompts. For unattended launches, supply these variables in the server environment. TokenHub receives dialogue and translation context. LightX2V API receives speaker reference audio and translated lines. Speaker analysis, dialogue separation, lip-sync, and mixing run on the server. Once the workers are ready, open `http://127.0.0.1:18320/`.

Set `TRANSLATION_MODEL` to a full model ID available to your TokenHub account. The value above illustrates a routed model name. The following command checks the key and model with one real translation.

```bash
bash scripts/serve.sh api --check-translation
```

Standalone lip sync uses the same worker and accepts a video and a complete replacement soundtrack. The result follows the shorter input duration. For multi-person footage, keep the replacement dialogue in the same order and timing as the original. The worker identifies the original speakers and matches replacement voices to face tracks using temporal overlap. It keeps the original picture where the speaker is unclear, out of frame, or overlapping another voice in the mixed track. Single-person footage can use new dialogue directly. If the original has no dialogue, the worker can also lock onto the first stable face that appears alone, follow that person into later multi-person shots, and preserve the original picture when the selected person is absent. An ambiguous opening requires a speaker selection. Inference runs within a shot in windows of up to 15 seconds, and the finished video uses the replacement soundtrack.

Videos with actual lip edits are delivered at 25fps, matching upstream TBDub inference and output; they are not converted back to 30fps. Source frames are time-resampled to the model clock without changing playback speed or native dimensions. Composition reads original decoded pixels and applies only local face changes, rather than using a low-resolution preview. Working H.264 video is lossless. Final video uses upstream CRF 10 / medium / yuv420p, with one video encode followed by stream-copy audio muxing. Existing Lab color matching and spatial feathering remain. Audio-only replacement keeps the source frame rate and stream-copies video when no original frames are discarded. Face inference remains 512×512; regenerated facial detail cannot be lossless.

参考 / Reference: [TBDub output and paste-back](https://github.com/TaoLiveAIGC/TBDub/blob/19e18e4ba8e2a19e6716cb38110ee2de1dae9bb3/video_utils.py#L198-L250).

```bash
python scripts/dub_video.py --api http://127.0.0.1:18320 --output-mode lipsync \
  --source input.mp4 --target-audio voice.wav --output synced.mp4
```

### Studio queue client

For translated dialogue, submit a source video and a target language. Pass
`--no-sync-lips` to preserve the original frames. For lip sync with a supplied
soundtrack, use `--output-mode lipsync --target-audio <file>`. The worker
uses the shorter of the video and audio durations.

An external worker can pass `--api <service-url> --request-id <stable-id>
--receipt <private-file>` to `scripts/dub_video.py`. Keep the receipt on
persistent storage. A retry on the same service resumes the existing job.
The client writes translated subtitles next to the delivered video when available.

### Use another API provider

For a provider such as DeepSeek or OpenAI, configure the base URL, model ID, and the **name** of the environment variable that holds its key. The speech backend can be `lightx2v` for cloning or `openai_compatible` for a preset voice. Start the web service with your configuration and existing TBDub endpoint. For example, export `LLM_BASE_URL`, `LLM_MODEL_ID`, and your private `LIGHTDUBBER_LLM_API_KEY` for the translation service. Export `LIGHTX2V_API_KEY` for the voice service.

```bash
.venv/bin/python scripts/configure.py --models "$MODEL_DIR" \
  --translation-backend openai_compatible --translation-url "$LLM_BASE_URL" \
  --translation-model "$LLM_MODEL_ID" --translation-api-key-env LIGHTDUBBER_LLM_API_KEY \
  --tts-backend lightx2v --tts-api-key-env LIGHTX2V_API_KEY --output config.local.json
DUB_GPUS=2 bash scripts/serve.sh api --config "$PWD/config.local.json"
```

<a id="studio"></a>

## 3. Studio node editor

Choose one command. Studio has its own queue and workflow data. For API mode, set `TRANSLATION_MODEL` as in the API section. Open `http://127.0.0.1:18321/studio` for all three choices.

| Model setup | Command |
| --- | --- |
| Start local LightLLM, Qwen3-TTS, and TBDub | `TRANSLATION_GPU=0 TBDUB_GPUS=1 DUB_GPUS=2 bash scripts/serve.sh studio` |
| Use TokenHub and LightX2V API with local TBDub | `TBDUB_GPUS=1 DUB_GPUS=2 bash scripts/serve.sh studio --backend api` |
| Attach to running services, for example those started for the local web service | `DUB_GPUS=3 bash scripts/serve.sh studio --config "$DUB_RUN_ROOT/local/latest/config.json"` |

To run the one-click web UI and Studio side by side, use the last command and select a free GPU for Studio's workflow worker. To reuse an API deployment, use `"$DUB_RUN_ROOT/api/latest/config.json"` and set the credentials named by that config in Studio's environment. Keep the process that owns the model services running. For a one-click page attached with `--config`, choose `local` for LightLLM/vLLM with Qwen3-TTS, or `api` for hosted translation and speech. Studio accepts mixed backends too, such as API translation with local Qwen3-TTS. In the editor, run through the speaker-binding node to review the faces and lines before rendering the rest. [Studio editor guide (Chinese)](studio.md)

<a id="operations"></a>

### Single-GPU low-memory mode

Single-GPU workers default to low VRAM mode. For external translation and speech, run `python -m scripts.serve_gpu --gpu 0 --tts-backend lightx2v` after configuring the credentials and model paths above. Use a LightX2V version that supports chunked TBDub decoding and `fp8-triton`.

Single-GPU and sequence-parallel launches share the [TBDub FP8 config](../configs/tbdub_fp8_l40s.json). If you use a custom copy, set both `dit_quant_scheme` and `tbdub_projection_scheme` to `fp8-triton` and restart TBDub. You can reuse the existing FP8 weights.

The audio encoder and forced aligner move to host memory during source separation. The ASR decoder stays on the GPU. Separation and lip rendering take turns, and the VAE retains temporal state across chunks. Set `DUB_LOW_VRAM=0` to disable this mode or `1` to enable it. The `--low-vram` and `--no-low-vram` flags take precedence. The local launcher also enables it when the pipeline and TBDub share a single GPU.

For independently launched services, set `DUB_VRAM_LOCK` to the same absolute file path in both processes. Both must be able to lock that file exclusively. Use a different file per GPU. This mode is incompatible with sequence parallelism. Allow additional memory for local TTS.

## Multiple GPUs, public access, and shutdown

- **Video workers.** In the classic UI, `DUB_GPUS=2,3` creates a two-GPU shared model pool with eight video task slots. Waiting for translation or lip-sync does not hold a model slot. Studio retains per-workflow GPU allocation.
- **Lip-sync replicas.** Set `TBDUB_GPUS=6,7` to launch two replicas with the same weights. Clips from one video or multiple jobs share idle replicas. Results retain their planned order. The default HTTP/metrics port pairs are 18441/18442 and 18443/18444. Local translation listens on 18440 by default. Override the web, translation, first replica HTTP, and first replica metrics ports with `PORT`, `TRANSLATION_PORT`, `TBDUB_PORT`, and `TBDUB_METRIC_PORT`, respectively.
- **Public web access.** Add `--public` to the launch command. The launcher prints the HTTPS address. It uses `cloudflared` from PATH or `CLOUDFLARED_BIN` by default. For an existing tunnl setup, set `PUBLIC_TUNNEL=tunnl`, `TUNNL_KEY`, and `TUNNL_KNOWN_HOSTS`. Anyone with the link can submit work. API calls use the account configured by the operator.
- **Shutdown.** In the foreground launch terminal, press `Ctrl+C`. The launcher stops the web server, model services, and tunnel it started. Services attached with `--config` are managed by the process that launched them.

To submit a video directly, keep the model services running and use their generated configuration on a free worker GPU. Set the input path and target language for the job.

```bash
.venv/bin/python main.py --config "$DUB_RUN_ROOT/local/latest/config.json" --gpu 3 \
  --source input.mp4 --target-language en --output outputs/example_en
```

<a id="logs"></a>

## Health and logs

Run the check for your web service in a second terminal. The one-click UI reports `warming` while loading models and `ok` once all its workers are ready. Studio reports the status of its workflow queue workers and loads node models on execution.

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18320/healthz
# Studio
curl --noproxy '*' -fsS http://127.0.0.1:18321/healthz
```

The launcher prints the run directory. Paths below are relative to `DUB_RUN_ROOT`, which defaults to `outputs/` under the repository. Replace `<mode>` with `local`, `api`, or `studio`.

| What to inspect | Location |
| --- | --- |
| Effective configuration and web server log | `<mode>/latest/config.json`, `<mode>/latest/web.log` |
| Translation, lip-sync, and tunnel logs | `translation.log`, `tbdub-<port>.log`, and `tunnel.log` under `<mode>/latest/` for the services launched |
| One-click worker startup | `<mode>/data/worker_slot<slot>.log` |
| One-click job progress and finished video | `<mode>/data/jobs/<job_id>/pipeline.log`, `<mode>/data/jobs/<job_id>/output/final.mp4` |
| One-click stage logs | `01_recognition/`, `02_separation/`, `03_translation_and_tts/`, and `04_render/` under `<mode>/data/jobs/<job_id>/output/logs/` |
| Studio workflow logs | `studio/data/workflows/<workflow_id>/runs/<run_id>/worker.log`. Open the **日志** tab on a node for its log. |

The queue and uploads for each mode are stored separately under `DUB_RUN_ROOT` in `local/data/`, `api/data/`, or `studio/data/`. Switching to API mode leaves pending local videos in the local queue. To reuse an existing queue, set `DUB_DATA_DIR` for its original mode. Give each concurrent instance its own data directory. Use a volume with room for uploads, crops, rendered frames, and finished videos. For the options accepted by each mode, run its help command, for example `bash scripts/serve.sh studio --help`.

## Automatic translation review and timing

Local models, API backends, and Studio share the same correction pipeline:

1. Use separated foreground speech and visible speaking activity to recover syllables omitted by an aligned dialogue boundary. Speaker assignments, adjacent lines, scene cuts, and manual timestamps constrain these corrections.
2. Translate each turn and measure synthesized speech. Accept aligned candidates within the preferred 1.2× speed limit. When speech is too long, prioritize a shorter translation using its measured duration; synthesize a rewrite only if it meets the shortening budget. Reuse measured candidates when text repeats or shortening is ineffective. Keep the original video timeline and the existing fallback, with at most three translation versions and three speech takes per version.
3. Submit the complete video dialogue to the configured translation LLM in one review: every scene's source text, selected translation, speaker, time window, and measured speech duration. Check omissions, repetition, references, numbers, and consistency without truncating dialogue or applying filename-specific corrections.
4. Synthesize only changed lines again, with at most three takes. Reuse unchanged speech and perform no further per-line translation rewrites. Retain manual translations, speaker bindings, and the fixed video timeline.

The review uses the configured translation backend; no additional API is needed. A malformed response can receive at most two format-correction requests; those requests still include the complete original dialogue. Matched written sentence boundaries limit each edit to its own sentence, while the existing acoustic clause boundaries stay unchanged. Ambiguous source wording is recorded in `source_issues`, never silently replaced using context alone. The pipeline still produces the video and exposes unresolved items in the result page and report. Translation review does not independently verify the source audio or generated soundtrack.

The job's `speech/translation_review/` directory contains `input.json` with the full comparison, `response.txt` with the model response, and `review.json` with before/after text, reasons, and source issues. `report.json` carries the same review summary. Review and resynthesis time are included in stage 3 timings.

The local translation service defaults to a 32768-token context, including input and output budgets. Set `MODEL_MAX_LENGTH` and restart that service to change it. An API provider must support the complete conversation's context length. After editing inference code, let active jobs finish before restarting resident workers so processes do not mix module versions.


### Shared inference scheduling

`DUB_JOBS_PER_GPU` defaults to 4 task slots per pipeline GPU (4 per group for `--sp-gpus`). `DUB_GPUS=2,3` creates two resident model pools and eight task slots. Model stages use a FIFO queue; translation, lip-sync HTTP requests, and encoding do not hold an analysis GPU. Studio retains its workflow-level GPU allocation. Keep one HTTP server process.

Local Qwen3-TTS uses native microbatches of up to four lines with equal generation budgets. A completed microbatch releases the device to other videos. Sampling differs from serial generation; generation metadata records the batch seed, conditioning digest, size, and elapsed time. Partial retries replay the original batch membership and only write missing audio. Existing duration fitting, generation limits, and retry counts are preserved.

Independent translation and duration-rewrite requests run with at most four requests per video and separate HTTP sessions. Results remain in dialogue order; whole-dialogue review still runs after its dependencies. In `timings.json`, `translation` measures cumulative request latency, while `translation_wall` measures concurrent batch wall time.

S3FD processes four frames per batch and uses compiled NMS with the original top-k and tie ordering. It retains every frame, resolution, confidence thresholds, and quality-95 JPEG persistence. Stage logs record `gpu`, `queue_seconds`, and `execution_seconds`. Startup logs are in `model_scheduler.log`, `worker_slot<slot>.log`, and `resident/gpu<gpu>/` under the service data directory.

Canceling a video skips its queued model calls. An already executing microbatch may finish so cancellation does not kill a model shared with other videos. Service shutdown terminates both orchestrator and model process groups.

## Translated subtitle timing

The existing Qwen forced aligner is reused on final retimed speech after tempo and clause-pause adjustments. Supported target languages export absolute word timestamps in the delivered subtitle track; Studio uses the same word-aware segmentation as avatar captions. No new Fish API or model is required. If the aligner is unavailable or does not support the target language, the result records alignment as unavailable and uses word-safe text segmentation rather than source-language or fabricated word timestamps.
