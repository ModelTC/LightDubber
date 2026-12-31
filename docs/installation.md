# Dub your first video on one GPU

[Home](../README.md) · [简体中文](installation.zh-CN.md) · [Services and multiple GPUs](services.md)

Follow this guide to run models locally. For a [fully hosted job](dubbing-api.md#cloud), skip the model downloads. You can also use [LightX2V Studio](https://x2v.light-ai.top/) in a browser.

Start with a video you have permission to use or the [25-second sample](../examples/dialogue.mp4). The sample is a conversation in Mandarin with reaction shots and dialogue that continues over a cut. We will produce an English dub and save the original and translated lines.

<a id="setup"></a>

## Check the machine

Run these commands at the root of the checkout on Linux x86-64. You should see both files when you run `ls lightdubber compose.yaml`. Run `nvidia-smi` and choose an idle GPU.

| Resource | What to plan for |
| --- | --- |
| GPU | We tested the local pipeline on one NVIDIA H200 141 GB with driver 580.126.09. See [measured usage](verification.md) before sizing another machine. |
| Weights | The default manifest contains about 61.65 GB of model files. Keep `models/` between runs. |
| Disk | Allow about 150 GB for the models, packages, download caches and short clips. The upload check alone needs 21 GiB free with the default settings. Longer projects need more room. |
| Network | Setup fetches from Python and PyTorch indexes, GitHub, Hugging Face, ModelScope and Google file hosts. See [download troubleshooting](#downloads) to stage weights elsewhere. |

Check the terms for each dependency and secure permission for the footage and voices. [InsightFace pretrained models](https://github.com/deepinsight/insightface#license) carry non-commercial research restrictions. Obtain suitable rights or replace the affected models before commercial use. See also the [SAM Audio terms](https://huggingface.co/facebook/sam-audio-large-tv/blob/main/LICENSE), [source list](../SOURCES.json) and [third-party licenses](../licenses/).

Choose one of the two paths below.

<a id="local"></a>

## Run with Docker

Install Docker Engine with Compose v2, BuildKit and NVIDIA Container Toolkit. Check that Docker can see the GPU.

```bash
docker compose up --build
```

The first launch builds the image and prepares the models. By default, host GPU 0 becomes GPU 0 in the container. To use host GPU 1 and port 18330, run `export GPU_ID=1 WEB_PORT=18330` first. To put weights and outputs on a larger disk, set `MODEL_DIR` and `DUB_RUN_ROOT` to absolute host paths. Use the same settings in each terminal.

In a second terminal at the repository root, run `docker compose ps`. Wait for `healthy`, then open [the workbench](http://127.0.0.1:18320/). If you changed the host port, use it in the URL. For a remote host, run `ssh -N -L 18320:127.0.0.1:18320 user@host` locally. Upload a file in the browser or run the sample below.

```bash
docker compose cp examples/dialogue.mp4 lightdubber:/app/outputs/dialogue.mp4
docker compose exec -T lightdubber ./lightdubber translate /app/outputs/dialogue.mp4 --to en
```

Find `outputs/dialogue.en.mp4` on the host. Stop with `docker compose down`. Next time, use `docker compose up`. The mounts retain the models and jobs. To use the editor instead, shut down the workbench and run `docker compose run --rm --service-ports lightdubber start --ui studio` after the weights are ready.

<a id="native"></a>

## Install directly on Linux

These commands assume Ubuntu. Skip tools you already have. The launcher uses the system Python. The inference environments use Python 3.11.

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

`setup` installs the pipeline, Qwen3-TTS, vLLM and LightX2V under `.runtime/` and downloads the public TBDub Student weights along with the other models. `check` verifies the [file digests](../configs/weights.json), GPU, ports and free space. Run it before launch while those ports are free. Restarts check file sizes and reuse the downloads. Press Ctrl+C to stop the foreground server.

Open [the workbench](http://127.0.0.1:18320/), upload the sample, choose English under **翻译为**, then click **开始翻译**. You can also leave the server running and submit from a second terminal.

```bash
./lightdubber translate examples/dialogue.mp4 --to en --output outputs/dialogue.en.mp4
```

If you set `PORT` or `DUB_RUNTIME`, use the same values in both shells. For a remote machine, forward its local port by running `ssh -N -L 18320:127.0.0.1:18320 user@host` on your own computer.

<a id="low-vram"></a>

## Running on a 24 GB card

After the native setup and checks above, use this start command. Submit the same video from a second terminal.

```bash
./lightdubber start --gpu 0 --low-vram
```

The local workbench processes one video at a time. It loads models on demand and releases them between recognition, separation, translation, speech synthesis and lip sync. The UI is available before the models load. A line that runs too long can trigger an extra translation pass and another model load.

Low VRAM mode uses FP8 lip sync by default. The first render converts the public TBDub Student weights on CPU and caches about 5.9 GiB under `outputs/local/`. Later runs reuse that file.

To compare against the original precision, stop the server and restart it with this command.

```bash
./lightdubber start --gpu 0 --low-vram --lipsync-precision bf16
```

The regular launcher defaults to BF16 lip sync. Switching precision leaves the audio encoder and VAE untouched. Both modes use two steps at 512 × 512 per face crop. Translation can still set the overall memory peak.

`--low-vram` works with the fully local workbench. See [measurements on H200](verification.md#low-vram). We have not tested an RTX 4090. Longer inputs, multiple speakers and other processes can change how much memory you need.

## Check the result

- The CLI saves a dubbed `dialogue.en.mp4`, a `.source.txt` transcript and a `.translated.txt` translation. It also downloads `.srt` when a subtitle track is available. The browser and CLI have separate sessions. Retrieve results where you submitted the job.
- To keep the picture unchanged, add `--no-sync-lips` to `translate`.
- For a finished mix, try `./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4`. Include music and ambience in the mix. The shorter input determines the duration. Multiple speakers should take turns in the same order and at similar times as in the source.
- Check `video_mode` in the job’s `output/report.json`. An `audio_only` result keeps the original picture. Standalone `lipsync` jobs also report `speaker_binding`. For dialogue with a timed script, try the [WAV and JSONL workflow](services.md#soundtrack).
- Edited footage uses the original frame size at 25 fps. The model works on 512 × 512 face crops. Review close-ups, reaction shots and cuts. Footage with an off-screen, obscured or uncertain speaker may retain the original picture.

<a id="studio"></a>

## Review dialogue in the local editor

Start in Studio if you need to edit the text. The workbench and Studio keep separate project histories. Stop the workbench first.

```bash
./lightdubber start --ui studio --gpu 0
```

Open [Studio](http://127.0.0.1:18320/studio). Upload a video in **输入视频**, save, and set the language in **翻译台词**. Run through **编辑译文**, revise the line, then run through the voice node to listen before rendering. Open **绑定人物与台词** to review the assigned face or mark off-screen speech. See the [editor guide in Chinese](studio.md#人工修改与局部重跑).

<a id="api"></a>

## Advanced setup · Call external models for individual lines

For Seed Audio dubbing or hosted lip sync with a single LightX2V key, use the [task API](dubbing-api.md). The `--backend api` option below configures translation and speech synthesis line by line in the local workbench.

This optional setup sends dialogue and context to TokenHub and speaker references and translated lines to the LightX2V speech API. Both services require accounts and may incur charges. Confirm you have permission to send those inputs. Recognition, separation, face analysis and lip sync still run on your GPU.

```bash
./lightdubber setup --backend api
./lightdubber check --backend api --gpu 0
export TRANSLATION_MODEL="replace-with-your-full-model-id"
./lightdubber start --backend api --gpu 0
```

Enter `TOKENHUB_API_KEY` and `LIGHTX2V_API_KEY` at the hidden prompts. Keep keys out of the checkout. Importing an existing Seed Audio soundtrack uses a separate command. See [service configuration](services.md) for other providers, FP8 and additional GPUs.

<a id="logs"></a>

## Troubleshoot a run

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18320/healthz
```

The workbench reports `warming` while it loads models and `ok` when ready. For Compose, run `docker compose logs -f lightdubber`. For native runs, start with the foreground terminal, then check `translation.log`, `tbdub-18441.log` and `web.log` in `outputs/local/latest/`. Replace `local` with `api` or `studio` for those modes.

<a id="downloads"></a>

| Symptom | Next step |
| --- | --- |
| Interrupted or rate-limited model download | Run `./lightdubber setup --models-only` again. If Hugging Face asks for authentication, sign in with read access. Completed files are reusable. In our test, a partially downloaded checkpoint started over in a new process and needed extra disk space. |
| The target machine cannot reach model hosts | Finish `./lightdubber setup` on a connected machine. Copy the [listed files](../configs/weights.json) under the same `models/` paths. On the target, run `./lightdubber setup --packages-only` and `./lightdubber check`. For Docker, mount the prepared model directory. |
| Checksum failure | Move only the named file aside before downloading again. |
| Busy ports | Set alternate `PORT`, `TRANSLATION_PORT`, `TBDUB_PORT` and `TBDUB_METRIC_PORT` values for both check and start. Defaults are 18320, 18440, 18441 and 18442. |
| Out of GPU memory | Check other processes. Stop the server and restart the local workbench with [`--low-vram`](#low-vram). |
| HTTP 507 | Check space on the job volume. Set `DUB_RUN_ROOT` to a larger volume. |
| `JSONDecodeError: Extra data` in the speech stage | Inspect the `speech/translation_error_*.json` file locally. In the stage talk, one merged turn elicited three arrays. [Retrying with separate turns](services.md#separate) worked for that clip. |
| Job stops | Look in `outputs/local/data/jobs/<id>/pipeline.log` and `output/logs/` in the same job. Report the revision, GPU, failing stage and redacted log. Keep keys, receipts and private footage out of issues. |

<a id="operations"></a>

[Run records](verification.md) · [Service configuration](services.md) · [Originals and dubs](demos/README.md)
