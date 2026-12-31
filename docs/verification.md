# Local and hosted test runs

[Installation](installation.md) · [Watch the clips](demos/README.md) · [简体中文](verification.zh-CN.md)

We ran the clips in fresh Python environments and a new job directory, then tested Docker on the same GPU. The default run uses local translation, speech synthesis and lip sync. These numbers describe individual short clips on one machine. Longer videos, concurrent jobs and other GPUs need their own measurements.

<a id="low-vram"></a>

## Fully local runs with less GPU memory

We dubbed [Strawberry Cake](../examples/dialogue.mp4) from Chinese to English and composited the results onto the source video. Each run used the native installation, the same public weights, a fresh job directory and one job on an otherwise idle H200. We restarted the service between runs. We sampled GPU memory every 100 ms and per-process memory every 500 ms. Brief peaks may be missed. Times exclude installation and downloads.

| Configuration | GPU peak | Lip sync process peak | Start to ready | Submit to video |
| --- | ---: | ---: | ---: | ---: |
| Regular, BF16 | 79.38 GiB | 18.23 GiB | 79.5 s | 186.6 s |
| Low VRAM, BF16 | 19.43 GiB | 18.23 GiB | 1.0 s | 304.8 s |
| Low VRAM, FP8, first conversion | 19.43 GiB | 12.38 GiB | 1.0 s | 362.8 s |
| Low VRAM, FP8, cached weights | 19.40 GiB | 12.38 GiB | 1.0 s | 308.8 s |

[Low VRAM mode](installation.md#low-vram) defaults to FP8 lip sync. The workbench is ready before models load. The regular launcher budgets vLLM memory as a fraction of total GPU capacity. Low VRAM mode caps the KV cache at 1.5 GiB. Translation sets the peak in that mode. One line ran long in the first FP8 run, triggering an extra translation and synthesis pass. Reloads and differences in the generated speech both affect elapsed time. We have not tested an RTX 4090 or longer clips in this mode.

To isolate lip sync precision, we reused the English audio, timing and crop boxes from the regular run and rendered the same eight intervals in FP8. The eight requests took 44.2 s in BF16 and 46.3 s in FP8, including the first request. The last seven took 36.7 s and 35.9 s respectively. After compositing, the mean absolute difference in face luminance over the 305 edited frames was 1.13 on a 0–255 scale. The lips closed earlier in FP8 just before the cut at 19.88 s. Pixel differences alone cannot measure phonetic accuracy.

## Reproduce the 25-second scene on one H200

Start the [Docker workbench](installation.md#local), upload [dialogue.mp4](../examples/dialogue.mp4), select English and enable lip sync. Expect a 1280 × 720 video with audio, 633 frames at 25 fps, about 25.32 seconds. Watch the change of speaker around 00:20 and the reply at 00:23. Translation and speech timing may vary between runs.

| How we ran it | Elapsed | Peak GPU memory | What we verified |
| --- | ---: | ---: | --- |
| `./lightdubber translate` in the container | 191.7 s | 78.3 GiB | Video, source transcript, translation, eight SRT cues and eight rendered intervals |
| Browser upload after recreating the container | 198.0 s | 78.4 GiB | Playback, seeking and eight rendered intervals. Both text downloads matched the job files byte for byte. |
| [English mix and eight timed lines](services.md#soundtrack) in the container | 232.7 s | 85.4 GiB | Five full and three partial lines, eight rendered intervals |

We used Docker Engine 28.1.1 and Compose 2.35.1. BuildKit ran the repository Dockerfile offline with extra build contexts for a local cache of public Debian packages, Python wheels and source archives. The image was about 24.2 GB, with model files mounted separately. Building took about 128 seconds. The first startup took about 201 seconds to reach readiness. Those times exclude downloads.

We then ran `docker compose down` and `docker compose up --no-build -d --wait` with the stock Compose file and that image. The container was healthy after 203 seconds. The first output file kept its checksum. The third run started `main.py` directly while the workbench worker was still resident.

## Nine clips on a native installation

| Clip | Direction | Source, s | Elapsed, s | Peak, GiB | Full / partial / audio only | Intervals |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Strawberry cake | zh → en | 25.3 | 200.3 | 79.4 | 2 / 6 / 0 | 8 |
| Dry cleaner | en → es | 30.0 | 359.7 | 80.2 | 6 / 7 / 2 | 14 |
| Interview | zh → en | 30.1 | 223.7 | 80.4 | 8 / 1 / 0 | 8 |
| Towels | en → zh | 11.1 | 101.7 | 78.8 | 1 / 0 / 0 | 1 |
| Towels | en → ja | 11.1 | 166.5 | 78.8 | 1 / 0 / 0 | 1 |
| Late-night radio | ko → en | 11.8 | 101.2 | 76.7 | 3 / 0 / 0 | 1 |
| Email joke | en → fr | 11.8 | 95.7 | 76.7 | 3 / 0 / 0 | 1 |
| Serum review | zh → en | 20.1 | 162.2 | 80.6 | 3 / 0 / 0 | 1 |
| Color lesson | zh → es | 25.1 | 191.0 | 80.6 | 3 / 0 / 0 | 1 |
| Stage talk¹ | zh → en | 15.0 | 199 | 85.1 | 4 / 0 / 0 | 3 |
| Strawberry cake² | zh → en | 25.3 | 251 | 86.8 | 5 / 3 / 0 | 8 |
| Dry cleaner² | en → es | 30.0 | 427 | 86.8 | 9 / 4 / 2 | 14 |

- One warmed worker took jobs in sequence. We timed each from submission or completion of the previous job, whichever came later. The first row used another encode of the same scene. The [two clips before and after review](demos/README.md#review) come from the local editor test below.
- ¹ On the stage talk, two attempts returned multiple JSON arrays for a single turn. [Keeping turns separate](services.md#separate) let the job finish.
- ² These two runs reused just the finished Seed Audio 1.5 soundtrack, with [manually timed lines](services.md#soundtrack). They made no external inference calls. All three footnoted runs used `main.py`. Their elapsed times include loading a separate worker and are rounded to whole seconds. Peak memory includes resident local services.
- We sampled the whole GPU once a second using `nvidia-smi`. Short spikes may be missed. Full, partial and audio-only counts come from the lines in `report.json`. Intervals count completed TBDub jobs in `render/render_manifest.json`. One interval can cover several lines, and a line can span cuts. Check the performance by watching the video.

<a id="routes"></a>

## Four runs on the same scene

In a separate test we ran [all four combinations](../README.md#features) on the same [dialogue.mp4](../examples/dialogue.mp4). All four English videos had 633 frames at 25 fps. The counts show how much footage changed. They do not measure quality. Each dub was generated independently and the second run included a glossary.

| Dubbing | Lip sync | Rendered intervals | Edited frames | Video |
| --- | --- | ---: | ---: | --- |
| Local | Local | 8 | 296 | [Play](demos/cake.local.en.mp4) |
| Seed Audio | Local | 9 | 250 | [Play](demos/cake.seed-local.en.mp4) |
| Local | Hosted | 8 | 284 | [Play](demos/cake.local-api.en.mp4) |
| Seed Audio | Hosted | 8 | 270 | [Play](demos/cake.seed-api.en.mp4) |

The fully hosted run used a single job. The client had no CUDA installation, model weights or local inference service.

<a id="soundtrack"></a>

## An approved mix without subtitles

We tested [standalone lip sync](dubbing-api.md#mix) separately with the original dialogue audible and an aligned mix. Hosted TBDub edited 259 of 288 detected speech frames in the [drama](demos/cake.lipsync.en.mp4) and kept the other 29 intact. It edited all 447 detected speech frames in the [interview](demos/interview.lipsync.en.mp4). These figures exclude undetected speech and cannot measure lip sync accuracy.

In an earlier local test, neither full dialogue scene received lip edits with the mix alone. Adding timed cues produced 8 and 14 intervals respectively. The versions and setups differed between tests. For your own footage, check `rendered` and `audio_only` in the `.lipsync.json` report against the video.

## What runs again after an edit?

| Studio project | First render | Save to new audio | Resume to final export |
| --- | ---: | ---: | ---: |
| [Two edits in the cake scene](demos/studio.mp4) | 230.6 s | 26.3 s | 129.0 s |
| [One edit in the interview](demos/interview-studio.mp4) | 273.4 s | 25.1 s | 179.8 s |

Both projects reused nine stages, including transcription, speaker and face analysis, separation and translation. Synthesis ran again. All eight aligned speech files changed in the cake scene and eight of nine changed in the interview. After listening to the new take, we resumed from eleven cached stages. Mixing, lip-sync planning, rendering and compositing ran again. We trimmed the wait time from both recordings.

## Local test environment

One NVIDIA H200, driver 580.126.09, Linux x86-64, Python 3.11 and uv 0.10.8. The native environments used Python 3.11.15.

| Environment | Main dependencies |
| --- | --- |
| Pipeline | PyTorch 2.8.0+cu128, Transformers from a [pinned commit](../requirements-unified.txt) |
| Translation | vLLM 0.19.1, PyTorch 2.10.0+cu129, Qwen3.5-9B |
| Speech | Qwen3-TTS 12Hz 1.7B Base, PyTorch 2.8.0+cu128 |
| Lip sync | [LightX2V](https://github.com/ModelTC/LightX2V/commit/d511638a3c4f36a36bac2e3dcfffcd3037d178d4), PyTorch 2.11.0+cu128, TBDub Student, BF16, 512 × 512, two steps. See the [default settings](../configs/tbdub_server.json). |

We checked the SHA-256 hashes of all 59 files in the [model manifest](../configs/weights.json), totaling 61,649,924,168 bytes. We obtained weights from public sources in batches. To test recovery, we put 14 large files in a fresh directory and ran `./lightdubber setup --models-only` for the rest. Repeating the same command after a ModelScope timeout completed the checks. A first download on a new machine still depends on network access, permissions and rate limits.

The main environment passed 178 tests and skipped one. All three speech tests passed in the separate TTS environment. See the [test commands](services.md#code).

`uv pip check` passed for TTS and vLLM. The other two environments still report the following packaging issues.

- PySceneDetect 0.7.2 declares `opencv-python`. We use `opencv-contrib-python` 4.12.0.88 in the main environment so that only one package supplies `cv2`. Scene detection ran on the samples.
- Decord 0.6.0 carries a `cp36` tag in its wheel metadata. Both Python 3.11 environments, main and TBDub, opened `examples/dialogue.mp4` and reported 608 frames at the original 24 fps.
