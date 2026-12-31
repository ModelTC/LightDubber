# Install LightDubber on a single GPU

[Home](../README.md) · [简体中文](installation.zh-CN.md) · [Services and multiple GPUs](services.md)

On Linux, choose [Docker](#local) or a [native installation](#native). Both run translation, dubbing and lip sync locally without an API key. If you don’t have a GPU, use the [cloud API](dubbing-api.md#cloud) or [LightX2V Studio](https://x2v.light-ai.top/).

The examples dub a [25-second animated scene](../examples/dialogue.mp4) from Mandarin into English. The dialogue continues across cuts and sometimes comes from off camera. Use those shots to check which face moves with each line. You can also supply your own footage if you have permission to use it.

<a id="setup"></a>

## Before you install

On Linux x86-64, open a terminal in the repository root. Run `ls lightdubber compose.yaml` to confirm you’re in the right directory, then `nvidia-smi` to find an idle GPU.

| Resource | Requirements and test setup |
| --- | --- |
| GPU | We used one NVIDIA H200 141 GB with driver 580.126.09. See the [benchmarks](verification.md). For a 24 GB card such as the RTX 4090, try [low VRAM mode](#low-vram). |
| Weights | The default models take up about 61.65 GB. Keep `models/` between runs to reuse them. |
| Disk | Allow 150 GB for the models, dependencies, download cache and temporary files for short clips. With the default settings, uploads require at least 21 GiB free on the job volume. Allow more space for longer videos. |
| Network | Setup downloads files from Python and PyTorch package indexes, GitHub, Hugging Face, ModelScope and Google. If access is limited, [download the weights on another machine](#downloads). |

**Permissions.** Make sure you have permission to use the footage, likenesses and voices. The public [InsightFace weights](https://github.com/deepinsight/insightface#license) are available for non-commercial research only. For commercial use, obtain a separate license or replace those weights. See the [SAM Audio terms](https://huggingface.co/facebook/sam-audio-large-tv/blob/main/LICENSE), [component sources](../SOURCES.json) and [third-party licenses](../licenses/).

<a id="local"></a>

## Run with Docker

Install Docker Engine, Compose v2, BuildKit and NVIDIA Container Toolkit. Check that Docker can access the GPU. The first launch builds the image and downloads the weights separately.

**Optional settings.** By default the container uses host GPU 0. To use GPU 1 and port 18330, run `export GPU_ID=1 WEB_PORT=18330` before starting Compose. The selected GPU appears as GPU 0 inside the container. To store weights and outputs on another disk, set `MODEL_DIR` and `DUB_RUN_ROOT` to absolute paths on the host. Use the same environment in each terminal.

```bash
docker compose up --build
```

In a second terminal, run `docker compose ps` from the repository root. Once the service is `healthy`, upload a video in [the workbench](http://127.0.0.1:18320/) or run the sample below.

For a remote server, run `ssh -N -L 18320:127.0.0.1:18320 user@host` on your computer. If you changed the host port, adjust the forwarding command and workbench URL accordingly.

```bash
docker compose cp examples/dialogue.mp4 lightdubber:/app/outputs/dialogue.mp4
docker compose exec -T lightdubber ./lightdubber translate /app/outputs/dialogue.mp4 --to en
```

The English dub is saved on the host as `outputs/dialogue.en.mp4`.

- **Stop and restart.** Run `docker compose down` to stop the service and `docker compose up` to start it again. The mounted directories retain your models and jobs.
- **Switch to Studio.** Once the weights are ready, stop the workbench and run `docker compose run --rm --service-ports lightdubber start --ui studio`.

<a id="native"></a>

## Install directly on Linux

These commands assume Ubuntu. The launcher uses the system Python and the inference environments use Python 3.11. Skip any tools you already have and make sure `uv` is on your path.

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip git curl unzip ffmpeg sox libsndfile1 libgl1 libglib2.0-0 build-essential
python3 -m venv .venv-bootstrap
.venv-bootstrap/bin/python -m pip install uv==0.10.8
export PATH="$PWD/.venv-bootstrap/bin:$PATH"
```

```bash
./lightdubber setup
./lightdubber check --gpu 0
./lightdubber start --gpu 0
```

- **Install.** `setup` creates separate environments for the pipeline, Qwen3-TTS, vLLM and LightX2V under `.runtime/`. It downloads the public TBDub Student weights along with the other models.
- **Verify.** `check` verifies the [file checksums](../configs/weights.json), GPU, ports and free disk space. Run it before starting the service so the ports are still free.
- **Start.** `start` runs in the foreground. Restarts reuse the weights and check file sizes. Press Ctrl+C to stop the server.

Open [the workbench](http://127.0.0.1:18320/), upload a video, select English under **翻译为** (Target language) and click **开始翻译** (Start translation). To use the CLI, leave the server running and submit the job from a second terminal.

```bash
./lightdubber translate examples/dialogue.mp4 --to en --output outputs/dialogue.en.mp4
```

If you set `PORT` or `DUB_RUNTIME`, use the same values in both shells. For a remote machine, forward its local port by running `ssh -N -L 18320:127.0.0.1:18320 user@host` on your own computer.

<a id="low-vram"></a>

## Low VRAM mode

Peak memory use dropped to **19.4 GiB** on a single H200 in our 25-second test. If you have a 24 GB card such as the RTX 4090, try this configuration.

After the native setup and checks, use the following command in place of the regular start command. If the server is already running, stop it with Ctrl+C first. Submit the sample from a second terminal.

```bash
./lightdubber start --gpu 0 --low-vram
```

The workbench processes one video at a time. It waits for a job before loading models, then releases GPU memory after each stage. If a line runs too long, the translation model may load again to shorten it.

Low VRAM mode defaults to FP8 lip sync. On the first run, the CPU converts the public TBDub Student weights to FP8. The cached file takes about 5.9 GiB of disk space under `outputs/local/`. Later runs reuse it.

To compare FP8 with BF16, stop the service and restart it with this command.

```bash
./lightdubber start --gpu 0 --low-vram --lipsync-precision bf16
```

The regular startup command uses BF16. Both settings use the same audio encoder and VAE, with two inference steps per 512 × 512 face crop. Translation can still account for the highest memory use.

Use `--low-vram` with the fully local workbench. Video length, the number of speakers and other GPU workloads affect memory use. See the [H200 benchmarks](verification.md#low-vram).

## Find the output and check lip sync

- **Output files.** The CLI saves `dialogue.en.mp4`, a `.source.txt` transcript, a `.translated.txt` translation and an `.srt` file when subtitles are available. The browser and CLI use separate sessions. Retrieve the result where you submitted the job.
- **Keep the original picture.** Add `--no-sync-lips` to `translate` to replace the soundtrack only. Use `--output-type audio` for a WAV mix.
- **Use a finished dub.** Run `./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4`. Include the music and ambience in the mix. Keep the speakers in the same order and close to the original timing. The shorter input determines the output duration.
- **Check the report.** In `output/report.json`, `video_mode` is `audio_only` when only the soundtrack changed. Standalone `lipsync` jobs also report `speaker_binding`. If you have timecodes for each line, see [how to import the mix and subtitles](services.md#soundtrack).
- **Review the picture.** LightDubber composites the 512 × 512 face crops back onto the original frames and exports at the original resolution and 25 fps. Check the lips, jawline and edges of the edited area in close-ups. Shots may stay unchanged when a speaker is off camera, obscured or hard to identify.

<a id="studio"></a>

## Review dialogue in the local editor

If you plan to edit the translation, upload the original to Studio from the start. Studio and the workbench keep separate histories. Stop the workbench before starting Studio.

```bash
./lightdubber start --ui studio --gpu 0
```

In [Studio](http://127.0.0.1:18320/studio), upload the clip under **输入视频** (Input video), save it and choose the language in **翻译台词** (Translate dialogue). Run through **编辑译文** (Edit translation), revise the lines and preview the dub before rendering.

Open **绑定人物与台词** (Assign speakers) to change the face assigned to a line or mark it as off-screen speech. See the [Studio guide in Chinese](studio.md#人工修改与局部重跑).

<a id="api"></a>

## Use external services for individual lines

For Seed Audio dubbing or hosted lip sync, use the [LightX2V task API](dubbing-api.md). The `--backend api` option below lets the local workbench send individual lines to external translation and speech services.

TokenHub receives the dialogue and its context. The LightX2V speech service receives reference audio and translated lines. Both services require accounts and may charge for usage. Check that you have permission to upload these inputs. Your GPU still handles recognition, separation, face analysis and lip sync.

```bash
./lightdubber setup --backend api
./lightdubber check --backend api --gpu 0
export TRANSLATION_MODEL="replace-with-your-full-model-id"
./lightdubber start --backend api --gpu 0
```

Enter `TOKENHUB_API_KEY` and `LIGHTX2V_API_KEY` at the prompts. Keep keys out of the repository. If you already have a Seed Audio mix, use the standalone lip sync command. See [service configuration](services.md) for other providers, dedicated lip sync servers, FP8 and multiple GPUs.

<a id="logs"></a>

## Troubleshooting

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18320/healthz
```

A status of `warming` means the models are loading. Once the service returns `ok`, you can submit a job.

- **Docker.** Run `docker compose logs -f lightdubber`.
- **Native installation.** Check the launch terminal, then `translation.log`, `tbdub-18441.log` and `web.log` under `outputs/local/latest/`. Replace `local` with `api` or `studio` for those modes.

<a id="downloads"></a>

| Symptom | Next step |
| --- | --- |
| Interrupted or rate-limited download | Run `./lightdubber setup --models-only` again. Sign in to Hugging Face with read access if prompted. Setup reuses complete files. A partial download may restart from scratch, so allow extra disk space. |
| The target machine cannot reach model hosts | Finish `./lightdubber setup` on a connected machine. Copy the [listed files](../configs/weights.json) under the same `models/` paths. On the target, run `./lightdubber setup --packages-only` and `./lightdubber check`. For Docker, mount the prepared model directory. |
| Checksum failure | Move only the named file aside before downloading again. |
| Busy ports | Set alternate `PORT`, `TRANSLATION_PORT`, `TBDUB_PORT` and `TBDUB_METRIC_PORT` values for both check and start. Defaults are 18320, 18440, 18441 and 18442. |
| Out of GPU memory | Check other processes. Stop the server and restart the local workbench with [`--low-vram`](#low-vram). |
| HTTP 507 | Check space on the job volume. Set `DUB_RUN_ROOT` to a larger volume. |
| `JSONDecodeError: Extra data` during dubbing | Check `speech/translation_error_*.json` locally. In our stage presentation, the model returned three arrays for one merged passage. [Processing the lines separately](services.md#separate) resolved the error for that clip. |
| Job stops | Look in `outputs/local/data/jobs/<id>/pipeline.log` and `output/logs/` in the same job. Report the revision, GPU, failing stage and redacted log. Keep keys, receipts and private footage out of issues. |

<a id="operations"></a>

[Run records](verification.md) · [Service configuration](services.md) · [Originals and dubs](demos/README.md)
