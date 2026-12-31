# Video dubbing benchmarks and test results

[Installation](installation.md) · [Watch the clips](demos/README.md) · [简体中文](verification.zh-CN.md)

On one H200, the 25-second animated drama took **308.8 seconds** to dub in low VRAM mode with cached FP8 weights. GPU memory peaked at **19.4 GiB**. The regular BF16 run took **186.6 seconds** and peaked at **79.38 GiB**.

We started with fresh Python environments and a new job directory, then tested Docker on the same GPU. The default pipeline runs translation, speech synthesis and lip sync locally. These timings apply to individual short clips. Longer videos, concurrent jobs, other GPUs and hosted services need separate measurements.

<a id="low-vram"></a>

## Low VRAM mode on one H200

We dubbed the [animated drama](../examples/dialogue.mp4) from Mandarin to English and composited the new lip movements into the original video. Each run used the same native installation and public weights, with one job on an otherwise idle H200. We restarted the service and created a fresh job directory between runs.

We sampled total GPU memory every 100 ms and per-process memory every 500 ms. Brief spikes can fall between samples. Times exclude installation and downloads.

| Configuration | GPU peak | Lip sync process peak | Start to ready | Submit to video |
| --- | ---: | ---: | ---: | ---: |
| Regular, BF16 | 79.38 GiB | 18.23 GiB | 79.5 s | 186.6 s |
| Low VRAM, BF16 | 19.43 GiB | 18.23 GiB | 1.0 s | 304.8 s |
| Low VRAM, FP8, first conversion | 19.43 GiB | 12.38 GiB | 1.0 s | 362.8 s |
| Low VRAM, FP8, cached weights | 19.40 GiB | 12.38 GiB | 1.0 s | 308.8 s |

- **Memory.** [Low VRAM mode](installation.md#low-vram) uses FP8 lip sync by default. The regular launcher reserves a fraction of GPU memory for vLLM. Low VRAM mode caps the KV cache at 1.5 GiB. Memory use then peaks during translation. Try this configuration on 24 GB cards such as the RTX 4090.
- **Runtime.** The workbench starts faster in low VRAM mode because it loads models when a job arrives. In the first FP8 run, one line ran long and needed another pass through translation and speech synthesis. Model reloads and retries both affect the time to finish a video.

### BF16 and FP8 lip sync on the same audio

We kept the English audio, timing and face crops from the regular BF16 run and rendered the same eight intervals in FP8.

- **Request times.** Including the first request, the eight intervals took 44.2 s in BF16 and 46.3 s in FP8. The last seven took 36.7 s and 35.9 s respectively.
- **Frame comparison.** Across 305 composited frames, the mean absolute difference in face luminance was 1.13 on a 0–255 scale. The lips closed earlier in FP8 just before the cut at 19.88 s. Pixel differences alone can’t tell you how well the mouth movements match the speech.

## Docker test with a 25-second clip

Start the [Docker workbench](installation.md#local), upload [dialogue.mp4](../examples/dialogue.mp4), choose English and enable lip sync. Expect a 1280 × 720 video with sound, 633 frames at 25 fps and a duration of about 25.32 seconds. Check the speaker change at **00:20** and the reply at **00:23**. Wording and speech timing may vary between runs.

| How we ran it | Elapsed | Peak GPU memory | What we verified |
| --- | ---: | ---: | --- |
| `./lightdubber translate` in the container | 191.7 s | 78.3 GiB | Video, source transcript, translation, eight SRT cues and eight rendered intervals |
| Browser upload after recreating the container | 198.0 s | 78.4 GiB | Playback, seeking and eight rendered intervals. Both text downloads matched the job files byte for byte. |
| [English mix and eight timed lines](services.md#soundtrack) in the container | 232.7 s | 85.4 GiB | Five full and three partial lines, eight rendered intervals |

- **Build.** We used Docker Engine 28.1.1 and Compose 2.35.1. BuildKit ran the repository Dockerfile offline, reading cached public Debian packages, Python wheels and source archives through extra build contexts. The build took about 128 seconds. The image was about 24.2 GB, with weights mounted separately.

- **Restart.** The first startup took about 201 seconds. We ran `docker compose down` and `docker compose up --no-build -d --wait` with the original Compose file and the same image. The container reported `healthy` after 203 seconds. The first output kept its checksum. Build and startup times exclude downloads.
- **Existing mix.** The third row includes memory used by the resident workbench worker while `main.py` ran separately.

## Nine clips on a native installation

| Clip | Direction | Source, s | Elapsed, s | Peak, GiB | Full / partial / audio only | Intervals |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Animated drama | zh → en | 25.3 | 200.3 | 79.4 | 2 / 6 / 0 | 8 |
| Short drama | en → es | 30.0 | 359.7 | 80.2 | 6 / 7 / 2 | 14 |
| Two-person interview | zh → en | 30.1 | 223.7 | 80.4 | 8 / 1 / 0 | 8 |
| Podcast | en → zh | 11.1 | 101.7 | 78.8 | 1 / 0 / 0 | 1 |
| Podcast | en → ja | 11.1 | 166.5 | 78.8 | 1 / 0 / 0 | 1 |
| Late-night radio | ko → en | 11.8 | 101.2 | 76.7 | 3 / 0 / 0 | 1 |
| Podcast close-up | en → fr | 11.8 | 95.7 | 76.7 | 3 / 0 / 0 | 1 |
| Product review | zh → en | 20.1 | 162.2 | 80.6 | 3 / 0 / 0 | 1 |
| Video lesson | zh → es | 25.1 | 191.0 | 80.6 | 3 / 0 / 0 | 1 |
| Stage talk¹ | zh → en | 15.0 | 199 | 85.1 | 4 / 0 / 0 | 3 |
| Animated drama² | zh → en | 25.3 | 251 | 86.8 | 5 / 3 / 0 | 8 |
| Short drama² | en → es | 30.0 | 427 | 86.8 | 9 / 4 / 2 | 14 |

- **Timing.** One warmed worker processed regular jobs in sequence. We timed each job from submission or completion of the previous job, whichever came later. The first row used another encode of the same animated scene. The [before and after clips](demos/README.md#review) come from the Studio test below.
- **¹ Stage talk.** Twice, the model returned multiple JSON arrays for one turn. The job finished after we [disabled turn merging](services.md#separate).
- **² Existing audio.** Both runs used a finished Seed Audio 1.5 mix and [manually timed lines](services.md#soundtrack) without external inference calls. All three rows marked ¹ or ² used `main.py`. Times include loading a separate worker and are rounded to whole seconds. Peak memory includes resident local services.
- **Memory.** We sampled the whole GPU once a second with `nvidia-smi`. Brief peaks can fall between samples.
- **Lip sync coverage.** Full, partial and audio-only counts refer to lines in `report.json`. Intervals count completed TBDub requests in `render/render_manifest.json`. An interval can cover several lines, and a line can span several shots. Coverage alone can’t measure accuracy.

<a id="routes"></a>

## Animated drama with local, hybrid and cloud dubbing

We tested [four combinations](../README.md#features) on the same [dialogue.mp4](../examples/dialogue.mp4). All four English videos had 633 frames at 25 fps. Each run generated its own dialogue. The second also used a name glossary. The counts show how much footage changed. Play the clips to compare the results.

| Dubbing | Lip sync | Rendered intervals | Edited frames | Video |
| --- | --- | ---: | ---: | --- |
| Local | Local | 8 | 296 | [Play](demos/cake.local.en.mp4) |
| Seed Audio | Local | 9 | 250 | [Play](demos/cake.seed-local.en.mp4) |
| Local | Hosted | 8 | 284 | [Play](demos/cake.local-api.en.mp4) |
| Seed Audio | Hosted | 8 | 270 | [Play](demos/cake.seed-api.en.mp4) |

The cloud version took a single submission from a client with no CUDA installation, model weights or local inference service.

<a id="soundtrack"></a>

## Lip sync with a mix and no subtitles

For the [standalone lip sync test](dubbing-api.md#mix), we gave hosted TBDub the original video with its dialogue intact and a time-aligned mix.

- **[Animated drama](demos/cake.lipsync.en.mp4).** TBDub edited 259 of 288 detected speech frames and left the other 29 unchanged.
- **[Two-person interview](demos/interview.lipsync.en.mp4).** TBDub edited all 447 detected speech frames.

The counts exclude undetected speech and can’t measure lip sync accuracy.

In an earlier local test, neither scene received lip edits with the mix alone. Adding timestamps produced 8 and 14 intervals respectively. The two tests used different versions and setups. For your own footage, compare `rendered` and `audio_only` in the `.lipsync.json` report with the video.

## What runs again after a script edit?

| Studio project | First render | Save to new audio | Resume to final export |
| --- | ---: | ---: | ---: |
| [Animated drama, two edits](demos/studio.mp4) | 230.6 s | 26.3 s | 129.0 s |
| [Interview, one edit](demos/interview-studio.mp4) | 273.4 s | 25.1 s | 179.8 s |

- **Listen to the edit.** Both projects reused nine nodes, including transcription, speaker and face analysis, separation and translation. Synthesis ran again. All eight aligned audio files changed in the animated scene, as did eight of nine in the interview.
- **Export the video.** Studio reused eleven nodes and reran mixing, lip sync planning, rendering and compositing. Both screen recordings skip the wait.

## Local test environment

One NVIDIA H200, driver 580.126.09, Linux x86-64, Python 3.11 and uv 0.10.8. The native environments used Python 3.11.15.

| Environment | Main dependencies |
| --- | --- |
| Pipeline | PyTorch 2.8.0+cu128, Transformers from a [pinned commit](../requirements-unified.txt) |
| Translation | vLLM 0.19.1, PyTorch 2.10.0+cu129, Qwen3.5-9B |
| Speech | Qwen3-TTS 12Hz 1.7B Base, PyTorch 2.8.0+cu128 |
| Lip sync | [LightX2V](https://github.com/ModelTC/LightX2V/commit/d511638a3c4f36a36bac2e3dcfffcd3037d178d4), PyTorch 2.11.0+cu128, TBDub Student, BF16, 512 × 512, two steps. See the [default settings](../configs/tbdub_server.json). |

### Model downloads and checksums

All 59 files in the [model manifest](../configs/weights.json) passed SHA-256 verification. They totaled 61,649,924,168 bytes and came from public sources in several batches.

To test download recovery, we put 14 large files in a new directory and ran `./lightdubber setup --models-only` for the rest. After a ModelScope timeout, we repeated the command and verified all files. A first download still depends on network access, permissions and rate limits.

### Tests and dependency checks

In the main environment, 178 tests passed and one was skipped. All three speech tests passed in the separate TTS environment. [Run the tests](services.md#code).

`uv pip check` passed for TTS and vLLM. The main and TBDub environments still reported two packaging issues.

- PySceneDetect 0.7.2 declares `opencv-python`. We use `opencv-contrib-python` 4.12.0.88 in the main environment so that only one package supplies `cv2`. Scene detection ran on the samples.
- Decord 0.6.0 carries a `cp36` tag in its wheel metadata. Both Python 3.11 environments, main and TBDub, opened `examples/dialogue.mp4` and reported 608 frames at the original 24 fps.
