# Install LightDubber

[Home](../README.md) · [简体中文](installation.zh-CN.md) · [Workbench guide](workbench.md) · [Services and multiple GPUs](services.md)

With an NVIDIA GPU, use [Docker](#local) or a [native installation](#native) to run the models locally without an API key. Without a GPU, [run the workbench on a CPU](#cloud), call the [cloud API](dubbing-api.md#cloud) or use [the LightX2V web app](https://x2v.light-ai.top/).

The examples dub a [25-second animated scene](../examples/dialogue.mp4) from Mandarin into English. The dialogue continues across cuts and sometimes comes from off camera. Use those shots to check which face moves with each line. You can also supply your own footage if you have permission to use it.

<a id="cloud"></a>

## Run the workbench without a GPU

Run these commands from the repository root with Python 3, FFmpeg and `ffprobe` on your path. Setup installs `uv` if needed. The web app doesn’t require CUDA, PyTorch or model weights.

```bash
./lightdubber setup --backend cloud
./lightdubber check --backend cloud
./lightdubber start --backend cloud
```

Open the [workbench](http://127.0.0.1:18320/). Click **连接云端** (Connect) in the lower left, enter your [LightX2V API key](https://x2v.light-ai.top/api-keys) and click **验证并连接** (Verify and connect). Upload a video or select the animated dialogue sample, choose a language and click **直接翻译** (Translate). Your CPU serves the web app and transfers files. The cloud handles dubbing and lip sync. Projects are saved in `outputs/cloud/data/`.

### Choose where each step runs

On a GPU installation, click **本地运行** (Running locally) in the lower left to connect your key. Use the settings below the video to change providers for one project. Check **设为新项目默认选项** to use the same settings for new projects.

| Translation and dubbing | Lip sync | What gets uploaded after you confirm |
| --- | --- | --- |
| Local LightDubber | Local TBDub | Nothing. No API charges. |
| Seed Audio 1.5 or LightDubber Pro | Local TBDub | The original video. The workbench downloads the dub and subtitles for local lip sync. |
| Local LightDubber | Cloud TBDub | The original video, the local audio mix and subtitles. |
| Seed Audio 1.5 or LightDubber Pro | Cloud TBDub | The original video. The cloud returns the finished video. |

To skip lip sync, choose **只换配音** to keep the original picture or **仅导出音频** for a WAV file. The workbench shows an estimate in credits before sending media to the cloud. **先校对译文** (Review first) lets you check the dub before syncing lips. If you edit a Seed Audio dub, the workbench quotes a new dub for the full clip and sends the revised subtitles after you confirm. LightDubber Pro lets you preview the dub and export subtitles. It doesn’t yet support dubbing a revised script.

If a download stops, open the project and click **继续下载** (Resume download). You won't be charged again. If the cloud job itself failed, check the estimate and the original charge before clicking **重试原任务** (Retry job). A retry can incur a new charge.

The workbench keeps your key in server memory for your browser session. Reconnect after disconnecting, restarting the service or eight hours of inactivity. If the server runs on another machine, forward the port over SSH and open the workbench in your browser.

<a id="setup"></a>

## Before installing local GPU models

On Linux x86-64, open a terminal in the repository root. Run `ls lightdubber compose.yaml` to confirm you’re in the right directory, then `nvidia-smi` to find an idle GPU.

| Resource | Requirements and test setup |
| --- | --- |
| GPU | We used one NVIDIA H200 141 GB with driver 580.126.09. See the [benchmarks](verification.md). For a 24 GB card such as the RTX 4090, try [low VRAM mode](#low-vram). |
| Weights | The default models take up about 61.65 GB. Keep `models/` between runs to reuse them. |
| Disk | Allow 150 GB for the models, dependencies, download cache and temporary files for short clips. With the default settings, uploads require at least 21 GiB free on the job volume. Allow more space for longer videos. |
| Network | Setup downloads files from Python and PyTorch package indexes, GitHub, Hugging Face, ModelScope and Google. If access is limited, [download the weights on another machine](#downloads). |

**Permissions.** Make sure you have permission to use the footage, likenesses and voices. The public [InsightFace weights](https://github.com/deepinsight/insightface#license) are available for non-commercial research only. For commercial use, obtain a separate license or replace those weights. See the [SAM Audio terms](https://huggingface.co/facebook/sam-audio-large-tv/blob/main/LICENSE), [component sources](../SOURCES.json) and [third-party licenses](../licenses/).

[Setup instructions for AI agents](agent-setup.md) · [Separate downloads and offline checks](#downloads)

<a id="local"></a>

## Run with Docker

Install Docker Engine, Compose v2, BuildKit and NVIDIA Container Toolkit. Check that Docker can access the GPU. The first launch builds the image and downloads the weights separately.

**Optional settings.** By default the container uses host GPU 0. To use GPU 1 and port 18330, run `export GPU_ID=1 WEB_PORT=18330` before starting Compose. The selected GPU appears as GPU 0 inside the container. To store weights and outputs on another disk, set `MODEL_DIR` and `DUB_RUN_ROOT` to absolute paths on the host. Use the same environment in each terminal.

```bash
DUB_LOW_VRAM=1 docker compose up --build
```

In a second terminal, run `docker compose ps` from the repository root. Once the service is `healthy`, [try a clip in the workbench](#workbench) or run the sample below.

For a remote server, run `ssh -N -L 18320:127.0.0.1:18320 user@host` on your computer. If you changed the host port, adjust the forwarding command and workbench URL accordingly.

```bash
docker compose cp examples/dialogue.mp4 lightdubber:/app/outputs/dialogue.mp4
docker compose exec -T lightdubber ./lightdubber translate /app/outputs/dialogue.mp4 --to en
```

The English dub is saved on the host as `outputs/dialogue.en.mp4`.

- **Stop and restart.** Run `docker compose down` to stop the service and `docker compose up` to start it again. The mounted directories retain your models and jobs.

<a id="native"></a>

## Install directly on Linux

Run these commands from the repository root. They use GPU 0. If it’s busy, choose an idle GPU and use its index throughout.

```bash
./lightdubber check --preflight --gpu 0
./lightdubber setup --gpu 0
./lightdubber check --gpu 0
./lightdubber start --gpu 0 --low-vram
```

- **No sudo required.** Use a directory you can write to. The launcher runs on Python 3.8 and sets up Python 3.11 for inference. If `uv` is missing, setup downloads a wheel and checks its SHA-256. On Debian and Ubuntu, it can also download SoX packages and unpack them under `.runtime/bin/`. Neither step needs `ensurepip` or changes the system Python.
- **Preflight.** Check the GPU and driver, ports, tools, free space and access to download sites. Have `ffprobe`, `curl`, `tar` and `sha256sum` on your path. For restricted networks, see [offline installation](#downloads).
- **Setup.** The pipeline, speech synthesis, translation and lip sync each get a separate environment under `.runtime/`. Weights go in `models/`. Set `DUB_RUNTIME`, `MODEL_DIR` and `DUB_RUN_ROOT` to change where environments, models and results live. Repeat runs reuse the environments. Add `--refresh` to recheck dependencies.
- **Check.** Run this before you start the server. It tests CUDA and imports in each environment, decodes the sample video and audio, detects cuts and checks the [model hashes](../configs/weights.json). You can proceed past a `WARN`. Resolve any `FAIL` first. [Troubleshooting](troubleshooting.md)
- **Start.** Leave this terminal open. In low VRAM mode, the first job loads the models as it needs them. Press Ctrl+C to stop the service. On a GPU with more memory, you can omit `--low-vram`.

Open the [workbench](http://127.0.0.1:18320/) and [try the sample clip](#workbench). To use the CLI, leave the server running and submit the job from a second terminal.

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

The workbench processes one video at a time. During dubbing, the translator can keep its weights in host memory. If a line runs long, it can resume to shorten the line. With less than 32 GiB of available RAM, or if the engine can’t sleep, it reloads as needed. Set `DUB_REUSE_TRANSLATOR=0` before startup to disable reuse.

Low VRAM mode defaults to FP8 lip sync. On the first run, the CPU converts the public TBDub Student weights to FP8. The cached file takes about 5.9 GiB of disk space under `outputs/local/`. Later runs reuse it.

To compare FP8 with BF16, stop the service and restart it with this command.

```bash
./lightdubber start --gpu 0 --low-vram --lipsync-precision bf16
```

The regular startup command uses BF16. Both settings use the same audio encoder and VAE, with two inference steps per 512 × 512 face crop. Translation can still account for the highest memory use.

Local translation and review jobs share one queue in low VRAM mode. Video length, the number of speakers and other GPU workloads affect memory use. See the [H200 benchmarks](verification.md#low-vram).

## Find the output and check lip sync

- **Output files.** The CLI saves `dialogue.en.mp4`, a `.source.txt` transcript, a `.translated.txt` translation and an `.srt` file when subtitles are available. To continue in the workbench, [transfer the project with a one-time code](workbench.md#import).
- **Keep the original picture.** Add `--no-sync-lips` to `translate` to replace the soundtrack only. Use `--output-type audio` for a WAV mix.
- **Use a finished dub.** Run `./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4`. Include the music and ambience in the mix. Keep the speakers in the same order and close to the original timing. The shorter input determines the output duration.
- **Check the report.** In `output/report.json`, `video_mode` is `audio_only` when only the soundtrack changed. Standalone `lipsync` jobs also report `speaker_binding`. If you have timecodes for each line, see [how to import the mix and subtitles](services.md#soundtrack).
- **Review the picture.** LightDubber composites the 512 × 512 face crops back onto the original frames and exports at the original resolution and 25 fps. Check the lips, jawline and edges of the edited area in close-ups. Shots may stay unchanged when a speaker is off camera, obscured or hard to identify.

<a id="studio"></a>
<a id="workbench"></a>

## Try your first video

Open the [workbench](http://127.0.0.1:18320/). Select **漫剧配音** in the sidebar to try the built-in *Strawberry Cake* clip, or drag a video into the upload area.

![Workbench home with three sample clips in the sidebar and a video upload area](assets/workbench-home.png)

Choose a target language and click **直接翻译** (Translate) for a finished video. To edit the dialogue first, choose local dubbing, leave lip sync on and click **先校对译文** (Review first). You can redub several lines at once or go straight to rendering.

[Edit the last two lines](workbench.md#review) · [Choose where to run each step](workbench.md#settings) · [Download the video and subtitles](workbench.md#export)

<a id="api"></a>

## Use external services for individual lines

For Seed Audio or hosted TBDub, connect your key in the [workbench](#cloud) or use the [LightX2V task API](dubbing-api.md). The `--backend api` option below lets the local workbench send individual lines to external translation and speech services.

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
- **Native installation.** Check the launch terminal, then `translation.log`, `tbdub-18441.log` and `web.log` under `outputs/local/latest/`. For the API backend, replace `local` with `api`.

<a id="downloads"></a>

## Install packages and weights separately

On an unreliable connection, limit the number of concurrent downloads. If the connection drops, repeat just the model download.

```bash
./lightdubber setup --packages-only --gpu 0
./lightdubber check --packages-only --gpu 0
./lightdubber setup --models-only --workers 1 --retries 5
./lightdubber check --models-only --offline
```

The progress line shows how many files passed verification, how many GB have arrived, the total size and the current file. Setup downloads two files at a time and retries each file up to three times by default. Keep the `.part` files. When you rerun the command, sources that support byte ranges resume from the last saved byte. Other sources restart that file. If a checksum fails, rerun `setup --models-only` to repair the listed files. Leave the rest in place.

| Network | Setting |
| --- | --- |
| Python package index | Set `UV_DEFAULT_INDEX` to a trusted Python simple index. Setup also looks there for the pinned uv wheel and checks its SHA-256. PyTorch wheels and source archives may have separate URLs. |
| Hugging Face mirror | Set `HF_ENDPOINT`. Other hosts keep their original URLs. |
| HTTP mirror or local directory | Set `--mirror` or `DUB_MODEL_MIRROR` to the root. Match the relative paths in the [manifest](../configs/weights.json). |
| Proxy | Set `HTTPS_PROXY` in your shell and use `NO_PROXY=127.0.0.1,localhost` for local services. Keep proxy credentials out of the repository. |
| Docker | Compose reads `DUB_DOWNLOAD_WORKERS`, `DUB_DOWNLOAD_RETRIES`, `HF_ENDPOINT` and `DUB_MODEL_MIRROR`. If you use a directory, make it available inside the container. |

### Install offline

On a connected machine, run `setup --models-only` and copy the verified `models/` directory to the target machine. Downloading weights doesn’t require a GPU. To repair a few files from a local copy, run `./lightdubber setup --models-only --offline --mirror /path/to/models` with the path to that copy.

For an offline package install, prepare Python 3.11 for the target platform, the system tools and the files below. If you use a copy of a uv Python installation, set `UV_PYTHON_INSTALL_DIR` to its root.

- Set `DUB_PACKAGE_DIR` to a package directory. Put wheels, source packages and build dependencies for all four environments in `wheels/`. Put `transformers-<commit>.tar.gz` and `LightX2V-<commit>.tar.gz` in the package directory itself. Use the full commit IDs from [requirements-unified.txt](../requirements-unified.txt) and [install.sh](../scripts/install.sh).
- If `uv` or SoX is missing, point `DUB_TOOLS_DIR` at the [uv 0.10.8 wheel](../scripts/bootstrap.py) and the SoX, libsox and dependency packages for your distribution. Setup uses `dpkg-deb` to unpack Debian packages.

```bash
./lightdubber check --preflight --offline --gpu 0
./lightdubber setup --offline --gpu 0
./lightdubber check --offline --gpu 0
```

[Find a fix](troubleshooting.md) · [Share a redacted report](troubleshooting.md#diagnostics)

<a id="operations"></a>

[Run records](verification.md) · [Service configuration](services.md) · [Originals and dubs](demos/README.md)
