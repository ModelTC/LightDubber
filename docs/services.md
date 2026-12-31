# Finished mixes, queue clients and model services

[Single-GPU setup](installation.md) · [简体中文](services.zh-CN.md)

Run these commands from a native installation. The first two sections assume `./lightdubber start` is running. Adjust paths, GPU IDs and ports to match the host.

<a id="soundtrack"></a>

## Match an approved dub to the original video

Keep the dialogue in the source video. Use a complete `mix.wav` with new dialogue, music and ambience. Align the start of both recordings. Choose one command below, or use [hosted lip sync](dubbing-api.md#mix).

```bash
./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4
./lightdubber lipsync input.mp4 --audio mix.wav --subtitles cues.jsonl --output outputs/timed.mp4
```

**Check the result.** In the matching `.lipsync.json` report, `rendered` lists the edited intervals. The `audio_only` entries explain which intervals kept the original picture. If no interval was rendered, the CLI keeps the video and report and exits with an error.

**Without subtitles**, LightDubber compares speech timing in the two tracks and looks for the speaker in each shot. Overlapping voices, off-screen dialogue or shifted timing can leave a line with new audio only. To supply timing, use SRT or JSONL cues. [See the drama and interview without cues](demos/README.md#soundtrack)

**With a finished soundtrack and a timed script**, supply the line timings as well. This is a better starting point for dialogue scenes with cuts. Save the translated script as UTF-8 `cues.jsonl`, one object per line. Times are seconds in the replacement mix. Here are two lines from the sample.

```json
{"start": 4.01, "end": 5.55, "text": "I should have ordered another slice."}
{"start": 7.04, "end": 7.74, "text": "Have mine."}
```

Keep the local model services running. Wait until the other jobs finish. This command bypasses the web queue and needs memory for its own worker on a GPU reserved for this run. Omit the first line if you already have a PCM WAV.

```bash
ffmpeg -i mix.m4a -vn -ar 48000 -ac 2 -c:a pcm_s16le mix.wav
.runtime/main/bin/python main.py \
  --config outputs/local/latest/config.json --gpu 0 \
  --source input.mp4 --target-language en \
  --soundtrack mix.wav --subtitles cues.jsonl \
  --output outputs/approved-mix
```

Look for `outputs/approved-mix/final.mp4`. The pipeline analyzes the original speakers and uses the supplied mix directly. Put cues in order. Each cue should overlap only one source turn. Split a cue at the speaker change if it spans two people. Keep the mix and video the same length. The importer rejects large timing differences.

Read `video_mode` in `report.json` and look for intervals with `action` set to `tbdub` and `status` set to `complete` in `render/render_manifest.json`. An `audio_only` result keeps the original picture. A `partially_lip_edited` result edits some intervals. Review each cut to check who is speaking and how the performance looks.

### Recreate the strawberry cake scene in Docker

Start the [workbench](installation.md#local), wait for `healthy` and let other jobs finish. These commands take just the audio from the [English cut](demos/cake.mix.en.mp4). Face motion is generated from the [Chinese source](../examples/dialogue.mp4) and [eight timed lines](../examples/dialogue.en.jsonl). You can run this without a dubbing API key.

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

Watch `outputs/timed-demo/final.mp4` around the speaker change at 00:20. Our run rendered eight intervals, covering five lines fully and three in part. Pick a new WAV filename and output directory for a second run.

<a id="separate"></a>

## Retry a continuous speech as separate turns

On the stage sample the model returned three individual arrays for one turn. The expected response is one array. A plain retry repeated the failure. If the diagnostic shows the same issue, try a fresh output directory and disable merging for that job. The public entry point for this option is `main.py`. Run it with the same GPU and service precautions as the soundtrack example.

```bash
.runtime/main/bin/python main.py --config outputs/local/latest/config.json --gpu 0 \
  --source input.mp4 --target-language en --no-merge-speaker-turns \
  --output outputs/separate-turns
```

## Retrieve a job after disconnecting

Use `./lightdubber translate` for an ordinary upload. For a batch, save a receipt when submitting.

```bash
mkdir -p outputs
.runtime/main/bin/python scripts/dub_video.py \
  --api http://127.0.0.1:18320 --source examples/dialogue.mp4 \
  --target-language en --output outputs/dialogue.en.mp4 \
  --request-id sample-en-01 --receipt outputs/sample-en-01.json
```

Reconnect to the same service with the same command. Give each new job a fresh ID and receipt. Receipts contain session credentials and belong in private storage. Add `--no-sync-lips` to keep the original picture. For an existing mix, replace `--target-language en` with `--output-mode lipsync --target-audio mix.wav`.

## Assign different GPUs to different stages

Run `./lightdubber setup` first. Use `scripts/serve.sh` for separate control over processes. Set these paths in each shell.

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

- `DUB_GPUS=2,3` adds a video worker GPU. The workbench uses `DUB_JOBS_PER_GPU` to set job slots per GPU. The legacy script defaults to four, the single-GPU launcher to one. Slots include jobs waiting on another stage. Measure peak memory before increasing concurrency.
- `TBDUB_GPUS=1,4` starts two independent replicas. The first HTTP and metrics ports are 18441 and 18442, the next pair 18443 and 18444. This setting does not shard a model.
- Use [`./lightdubber start --low-vram`](installation.md#low-vram) to load models in stages in the fully local workbench. Setting only `DUB_LOW_VRAM=1` keeps the translation service resident.
- `DUB_LOW_VRAM` coordinates separation and rendering on a shared GPU. Independent processes using this mode must lock the same `DUB_VRAM_LOCK` file per GPU. Sequence parallelism requires a separate configuration.
- `scripts/serve_gpu.py` uses the [FP8 configuration](../configs/tbdub_fp8_l40s.json), a separate bundle that may require access and compatible attention kernels. Keep this bundle separate from the public Student weights used in the single-GPU examples.

## Start the three services independently

Skip services you already run. These examples assume the processes can use the same loopback network and read job media at identical absolute paths.

**Translation**

```bash
GPU_ID=0 PORT=18440 MODEL_PATH="$MODEL_DIR/Qwen3.5-9B" MODEL_NAME=qwen35-dubbing \
  bash scripts/serve_translation.sh
```

**Lip sync**

```bash
GPU_ID=1 PORT=18441 METRIC_PORT=18442 MODEL_PATH="$MODEL_DIR/tbdub" \
  PYTHON_BIN="$TBDUB_PYTHON" CONFIG_PATH="$PWD/configs/tbdub_server.json" \
  bash scripts/serve_lipsync.sh
```

**Workbench**

Check that the model list contains `qwen35-dubbing` and the lip-sync server is healthy. Generate the file once. `configure.py` protects existing files by default.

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

To run the editor, replace `local` with `studio` on the last line. The legacy script uses port 18321 for Studio. With `--config`, Ctrl+C stops the attached frontend and leaves your independent services running. LightLLM users can run `bash scripts/install.sh --translation lightllm` separately, set `LIGHTLLM_PYTHON` and `TRANSLATION_BACKEND=lightllm` and select the same backend in the config.

## Use another translation provider

Set `LLM_BASE_URL` and `LLM_MODEL_ID`. Supply `LIGHTDUBBER_LLM_API_KEY` and `LIGHTX2V_API_KEY` through the environment. Store only variable names in the config. This example uses the independent lip-sync server above. Calls may incur fees.

```bash
"$DUB_PYTHON" scripts/configure.py --models "$MODEL_DIR" --python "$DUB_PYTHON" \
  --translation-backend openai_compatible --translation-url "$LLM_BASE_URL" \
  --translation-model "$LLM_MODEL_ID" --translation-api-key-env LIGHTDUBBER_LLM_API_KEY \
  --tts-backend lightx2v --tts-api-key-env LIGHTX2V_API_KEY --output config.local.json
DUB_GPUS=2 bash scripts/serve.sh api --config config.local.json
```

For a preset voice on a compatible endpoint use `--tts-backend openai_compatible` with `--tts-url`, `--tts-model`, `--tts-voice` and `--tts-api-key-env`. Run `"$DUB_PYTHON" scripts/configure.py --help` for details.

<a id="operations"></a>

## Data and operations

- The queues live in `outputs/local/data`, `outputs/api/data` and `outputs/studio/data`. Set `DUB_DATA_DIR` to override one location. Keep concurrent instances on separate queues. See `outputs/<mode>/latest/` for effective settings and logs.
- Inspect `data/worker_slot<slot>.log`, `data/model_scheduler.log` and `data/jobs/<id>/pipeline.log` for workbench jobs. In Studio, open the node logs or inspect `studio/data/workflows/<id>/runs/<id>/worker.log`.
- The workbench shares models across jobs and batches lines with similar generation budgets. A running batch may finish after cancellation. In `timings.json`, `translation` sums request latencies and `translation_wall` measures elapsed batch time.
- Subtitles follow the final retimed speech. When word alignment is unavailable, the output uses text segments without inventing target word timestamps.
- Prefer SSH forwarding for personal use. The legacy `--public` flag can expose the web service via cloudflared. Anyone with the link can submit work against your resources and API accounts. Put access controls in place before sharing.

[Troubleshooting](installation.md#logs) · [Studio guide in Chinese](studio.md) · [Test coverage](verification.md)

<a id="code"></a>

## Code map

| Question | Entry points |
| --- | --- |
| Where do setup and model checks run? | [lightdubber](../lightdubber), [scripts/](../scripts/) and [configs/weights.json](../configs/weights.json) |
| How does a single job resume? | [main.py](../main.py), [runtime/pipeline.py](../runtime/pipeline.py) and [runtime/job.py](../runtime/job.py) |
| Who said each line? | [Speech and alignment](../stages/recognition/) and [faces and shots](../stages/speakers/) |
| How does a dub retain ambience? | [Dialogue separation](../stages/separation/), [translation and synthesis](../stages/speech/) and [mixing](../stages/postprocess/) |
| How is a face selected and composited? | [Lip-sync planner](../stages/lipsync/) and [export](../stages/postprocess/run.py) |
| What can the editor reuse? | [Default graph](../workflow/templates.py), [execution engine](../workflow/engine.py) and [Studio](../studio/) |

Run both commands at the repository root. The second runs speech tests that require the separate TTS environment.

```bash
.runtime/main/bin/python -m unittest discover -s tests -v
.runtime/tts/bin/python -m unittest discover -s tests -p 'test_tts_graph.py' -v
```
