# Local services and job management

[Single-GPU setup](installation.md) · [简体中文](services.zh-CN.md)

If `./lightdubber start` is running, you can [sync an existing soundtrack](#soundtrack) right away. To manage each model yourself, see [Start the services separately](#standalone-services).

Except for the Docker example, run these commands from the root of a native installation. Adjust paths, GPU IDs and ports for your machine.

<a id="soundtrack"></a>

## Sync lips to an existing soundtrack

Keep the original dialogue in the video. Prepare a `mix.wav` with the new dialogue, music and ambience, starting at the same point as the video. Choose either command below or use [cloud lip sync](dubbing-api.md#mix).

```bash
./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4
./lightdubber lipsync input.mp4 --audio mix.wav --subtitles cues.jsonl --output outputs/timed.mp4
```

- **Check the result.** Open the `.lipsync.json` report next to the video. The `rendered` list shows where lip sync ran. The `audio_only` entries explain why other intervals kept the original picture. If no interval was rendered, the CLI returns an error and keeps the video and report.

- **Without subtitles.** LightDubber compares speech timing in both tracks to identify the speaker in each shot. Overlapping voices, off-screen dialogue or timing differences can leave some lines with only the audio replaced. [See the drama and interview examples](demos/README.md#soundtrack).
- **With subtitles.** Supply timestamps in SRT or JSONL. This is especially useful when the camera cuts between speakers.

### Import line timings

Save the translated script as `cues.jsonl` in UTF-8, one object per line. The `start` and `end` fields give the time in seconds from the start of the mix. Here are two lines from the demo.

```json
{"start": 4.01, "end": 5.55, "text": "I should have ordered another slice."}
{"start": 7.04, "end": 7.74, "text": "Have mine."}
```

Put cues in chronological order. Each cue should cover just one speaker’s turn. Split a cue where the speaker changes. Match the length of the mix to the video as closely as possible. The importer rejects large differences.

Leave the model services running and wait for other jobs to finish. This command bypasses the web queue and starts its own worker. Reserve a GPU with enough free memory and set its ID below. Skip the first line if you already have a PCM WAV.

```bash
ffmpeg -i mix.m4a -vn -ar 48000 -ac 2 -c:a pcm_s16le mix.wav
.runtime/main/bin/python main.py \
  --config outputs/local/latest/config.json --gpu 0 \
  --source input.mp4 --target-language en \
  --soundtrack mix.wav --subtitles cues.jsonl \
  --output outputs/approved-mix
```

LightDubber identifies the speakers in the source video and uses your mix directly. The result is `outputs/approved-mix/final.mp4`.

- **Overall result.** Look up `video_mode` in `report.json`. With `audio_only`, the entire picture stays intact. With `partially_lip_edited`, only some intervals have new lip movements.
- **Individual shots.** In `render/render_manifest.json`, find intervals where `action` is `tbdub` and `status` is `complete`. Play those shots back to check the speaker and mouth movements.

### Run the animated drama demo in Docker

Start the [workbench](installation.md#local) and wait for the container to report `healthy` and any running jobs to finish. The commands below extract audio from the [English dub](demos/cake.mix.en.mp4), then sync the [Mandarin video](../examples/dialogue.mp4) to [eight timed lines](../examples/dialogue.en.jsonl). No dubbing API key is needed.

```bash
docker compose cp examples/dialogue.mp4 lightdubber:/app/outputs/dialogue.mp4
docker compose cp examples/dialogue.en.jsonl lightdubber:/app/outputs/dialogue.en.jsonl
docker compose cp docs/demos/cake.mix.en.mp4 lightdubber:/app/outputs/cake.mix.en.mp4
docker compose exec -T lightdubber ffmpeg -nostdin -v error \
  -i outputs/cake.mix.en.mp4 -vn -ar 48000 -ac 2 -c:a pcm_s16le outputs/mix.wav
docker compose exec -T -e HF_HUB_OFFLINE=1 -e OMP_NUM_THREADS=6 -e OPENBLAS_NUM_THREADS=2 \
  lightdubber /opt/lightdubber/main/bin/python main.py \
  --config outputs/local/latest/config.json --gpu 0 \
  --source outputs/dialogue.mp4 --target-language en \
  --soundtrack outputs/mix.wav --subtitles outputs/dialogue.en.jsonl \
  --output outputs/timed-demo
```

Open `outputs/timed-demo/final.mp4` and check the speaker change at **00:20**. In our run, eight rendered intervals covered five lines in full and three in part. For another run, choose a new WAV filename and output directory.

<a id="separate"></a>

## Retry a translation with turn merging off

In the stage talk demo, the model returned a separate array for each of three sentences in one turn. The parser expected a single array, so a retry with the same settings failed again.

If your logs show the same error, keep the original job and choose a new output directory. Use `main.py` to disable merging for this run. Reserve the GPU and memory as in the soundtrack example.

```bash
.runtime/main/bin/python main.py --config outputs/local/latest/config.json --gpu 0 \
  --source input.mp4 --target-language en --no-merge-speaker-turns \
  --output outputs/separate-turns
```

## Retrieve results after a disconnect

Use `./lightdubber translate` for a single video. For batch processing, save a receipt for each job when you submit it.

```bash
mkdir -p outputs
.runtime/main/bin/python scripts/dub_video.py \
  --api http://127.0.0.1:18320 --source examples/dialogue.mp4 \
  --target-language en --output outputs/dialogue.en.mp4 \
  --request-id sample-en-01 --receipt outputs/sample-en-01.json
```

Reconnect to the same service and repeat the command. **Receipts contain session credentials. Keep them in a private directory.** Give each new job a fresh ID and receipt.

- **Replace the audio.** Add `--no-sync-lips` to keep the picture intact. To export just a WAV, also add `--output-type audio`.
- **Use an existing mix.** Replace `--target-language en` with `--output-mode lipsync --target-audio mix.wav`.

## Assign GPUs by stage

Run `./lightdubber setup` once. The examples below use `scripts/serve.sh` to control each process separately. Set these paths in each terminal.

```bash
export MODEL_DIR="$PWD/models" DUB_RUN_ROOT="$PWD/outputs"
export DUB_PYTHON="$PWD/.runtime/main/bin/python" TTS_PYTHON="$PWD/.runtime/tts/bin/python"
export LIGHTX2V_PATH="$PWD/.runtime/LightX2V" TBDUB_PYTHON="$PWD/.runtime/tbdub/bin/python"
export TRANSLATION_BACKEND=vllm VLLM_BIN="$PWD/.runtime/vllm/bin/vllm"
export STARTUP_TIMEOUT=1800 HF_HUB_OFFLINE=1
```

Stop the single-GPU service before starting the example below. It uses GPU 0 for translation, GPU 1 for lip sync and GPU 2 for analysis and speech synthesis.

```bash
TRANSLATION_GPU=0 TBDUB_GPUS=1 DUB_GPUS=2 DUB_JOBS_PER_GPU=1 bash scripts/serve.sh local
```

- **Concurrent jobs.** Add a worker GPU with `DUB_GPUS=2,3`. The workbench reads `DUB_JOBS_PER_GPU` to set the number of slots per GPU. The legacy script defaults to four and the single-GPU launcher to one. Jobs waiting on another stage still occupy a slot. Measure peak memory before raising the limit.
- **Lip sync replicas.** `TBDUB_GPUS=1,4` starts two independent replicas. Each needs an HTTP port and a metrics port. The first pair is 18441 and 18442, the second 18443 and 18444. Splitting one model across GPUs requires separate configuration.
- **Low VRAM mode.** Use [`./lightdubber start --low-vram`](installation.md#low-vram) to load the local models in stages. The launcher and Docker also accept `DUB_LOW_VRAM=1`. With the legacy `scripts/serve.sh` script alone, the translation service stays in memory.
- **Shortening long lines.** In low VRAM mode, LightDubber can move vLLM weights to host memory during local dubbing. It checks for at least 32 GiB of available RAM, including the container limit. With less memory or `DUB_REUSE_TRANSLATOR=0`, it reloads the translator when needed.
- **Shared GPU.** `DUB_LOW_VRAM` coordinates memory use during separation and lip sync. Processes sharing a GPU in this mode must use the same `DUB_VRAM_LOCK` file. Sequence parallelism uses a different setup.
- **Dedicated FP8 weights.** `scripts/serve_gpu.py` uses a [separate FP8 configuration](../configs/tbdub_fp8_l40s.json). You may need permission to download the weights and compatible attention kernels to run them. Store these weights separately from the public Student weights in the single-GPU examples.

<a id="standalone-services"></a>

## Start the services separately

Skip any service you already run. The processes must be able to reach one another over loopback and read job files at the same absolute paths.

### 1. Translation

```bash
GPU_ID=0 PORT=18440 MODEL_PATH="$MODEL_DIR/Qwen3.5-9B" MODEL_NAME=qwen35-dubbing \
  bash scripts/serve_translation.sh
```

### 2. Lip sync

```bash
GPU_ID=1 PORT=18441 METRIC_PORT=18442 MODEL_PATH="$MODEL_DIR/tbdub" \
  PYTHON_BIN="$TBDUB_PYTHON" CONFIG_PATH="$PWD/configs/tbdub_server.json" \
  bash scripts/serve_lipsync.sh
```

### 3. Workbench

Before starting the workbench, check that the model list includes `qwen35-dubbing` and the lip sync server is healthy. Generate the config once. By default, `configure.py` preserves existing files.

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18440/v1/models
curl --noproxy '*' -fsS http://127.0.0.1:18441/health
mkdir -p outputs/attached
"$DUB_PYTHON" scripts/configure.py --models "$MODEL_DIR" --python "$DUB_PYTHON" \
  --translation-backend vllm --translation-url http://127.0.0.1:18440/v1 \
  --translation-model qwen35-dubbing --tts-backend qwen3tts --tts-python "$TTS_PYTHON" \
  --output outputs/attached/config.json
DUB_GPUS=2 DUB_JOBS_PER_GPU=1 bash scripts/serve.sh local --config outputs/attached/config.json
```

- **Try a clip.** Open the [workbench](http://127.0.0.1:18320/) and [dub the sample scene](workbench.md).
- **Existing services.** Connect with `--config`. Ctrl+C stops only the services started by this process.
- **LightLLM.** Run `bash scripts/install.sh --translation lightllm` separately. Set `LIGHTLLM_PYTHON` and `TRANSLATION_BACKEND=lightllm`, then select the same backend in your config.

## Use another translation provider

Set `LLM_BASE_URL` and `LLM_MODEL_ID`. Pass `LIGHTDUBBER_LLM_API_KEY` and `LIGHTX2V_API_KEY` as environment variables. **Store only the variable names in the config.** The example reuses the lip sync server above. External API calls may incur charges.

```bash
"$DUB_PYTHON" scripts/configure.py --models "$MODEL_DIR" --python "$DUB_PYTHON" \
  --translation-backend openai_compatible --translation-url "$LLM_BASE_URL" \
  --translation-model "$LLM_MODEL_ID" --translation-api-key-env LIGHTDUBBER_LLM_API_KEY \
  --tts-backend lightx2v --tts-api-key-env LIGHTX2V_API_KEY --output config.local.json
DUB_GPUS=2 bash scripts/serve.sh api --config config.local.json
```

For a preset voice on a compatible endpoint use `--tts-backend openai_compatible` with `--tts-url`, `--tts-model`, `--tts-voice` and `--tts-api-key-env`. Run `"$DUB_PYTHON" scripts/configure.py --help` for details.

<a id="operations"></a>

## Queues, logs and access

- **Queues.** Translation and review jobs share a queue on each backend. Local jobs use `outputs/local/data`. The API backend uses `outputs/api/data`. Set `DUB_DATA_DIR` to change a location. Give concurrent instances separate queues. Check `outputs/<mode>/latest/` for the active settings and logs.
- **Logs.** For translation jobs, inspect `data/worker_slot<slot>.log`, `data/model_scheduler.log` and `data/jobs/<id>/pipeline.log`. For review jobs, open `data/workflows/<id>/runs/<id>/worker.log`.
- **Batches and timing.** The workbench shares models across jobs and groups lines with similar generation budgets. The current batch may finish after cancellation. In `timings.json`, `translation` adds up individual request times. `translation_wall` measures elapsed time for the concurrent batch.
- **Subtitle timing.** Subtitles follow the final dub. If word alignment fails, LightDubber keeps the text segments and omits word timestamps.
- **Access.** Use SSH forwarding for personal access. The legacy `--public` flag can expose the workbench through cloudflared. Anyone with the link can submit jobs that use your GPU and API credits. Configure access controls before sharing.

[Troubleshooting](installation.md#logs) · [Review dialogue](workbench.md#review) · [Test coverage](verification.md)

<a id="code"></a>

## Code guide

| Question | Entry points |
| --- | --- |
| Where do setup and model checks run? | [lightdubber](../lightdubber), [scripts/](../scripts/) and [configs/weights.json](../configs/weights.json) |
| How does a single job resume? | [main.py](../main.py), [runtime/pipeline.py](../runtime/pipeline.py) and [runtime/job.py](../runtime/job.py) |
| Who said each line? | [Speech and alignment](../stages/recognition/) and [faces and shots](../stages/speakers/) |
| How does a dub retain ambience? | [Dialogue separation](../stages/separation/), [translation and synthesis](../stages/speech/) and [mixing](../stages/postprocess/) |
| How is a face selected and composited? | [Lip-sync planner](../stages/lipsync/) and [export](../stages/postprocess/run.py) |
| What can the editor reuse? | [Default graph](../workflow/templates.py), [execution engine](../workflow/engine.py) and [review service](../studio/) |

Run both test commands from the repository root. The second uses the separate TTS environment to run speech tests skipped by the main environment.

```bash
.runtime/main/bin/python -m unittest discover -s tests -v
.runtime/tts/bin/python -m unittest discover -s tests -p 'test_tts_graph.py' -v
```
