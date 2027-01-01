# Video dubbing benchmarks and test results

[Installation](installation.md) · [Watch the clips](demos/README.md) · [简体中文](verification.zh-CN.md)

We dubbed [25 seconds of animated dialogue](../examples/dialogue.mp4) from Chinese into English on one H200. The first run took **423 seconds, down from 587**. With the caches in place, the same clip took **292 seconds** after a restart and **300 seconds** on the next run. Peak GPU memory stayed below 19.5 GiB in all three runs.

<a id="first-run"></a>

## Where does the first run spend its time?

We ran one job at a time in [low VRAM mode](installation.md#low-vram). Each job translated and dubbed the full clip, synced the speakers’ lips and exported the video. We started with empty compiler and FP8 caches and weights already on disk. We left the OS file cache alone. We measured each case once, from CLI submission to export, and sampled GPU memory across the entire card every 100 ms.

| Run | Before | After | Peak GPU memory (before → after) |
| --- | ---: | ---: | ---: |
| First compilation and FP8 conversion | 587 s | 423 s | 19,901 → 19,915 MiB |
| Restart with disk caches intact | 349 s | 292 s | 19,901 → 19,913 MiB |
| Next job on the same service | 312 s | 300 s | 19,901 → 19,909 MiB |

Most of the time savings came from translation and speech synthesis. When a line runs long, LightDubber shortens it and records it again. Previously, each rewrite required a fresh copy of the translation model. With enough free RAM, LightDubber now keeps the weights in host memory during speech synthesis and moves them back to the GPU for rewrites. It releases the model at the end of the job. Later jobs reuse the compiled kernels and FP8 weights on disk.

<details>
<summary>Time by stage in seconds (before → after)</summary>

| Stage | First run | Restart | Next job |
| --- | ---: | ---: | ---: |
| Prepare video and transcribe dialogue | 16.6 → 17.6 | 12.5 → 12.6 | 12.5 → 11.8 |
| Track faces and match speakers | 27.7 → 27.5 | 27.5 → 28.1 | 27.8 → 27.9 |
| Separate background sound and align speech | 47.8 → 47.0 | 49.2 → 49.9 | 50.2 → 47.1 |
| Translate, review, dub and rewrite | 333.5 → 173.2 | 123.6 → 64.2 | 86.8 → 75.2 |
| Mix audio and plan lip sync | 8.6 → 8.4 | 8.2 → 8.0 | 7.8 → 7.9 |
| Render lip movements | 121.0 → 117.8 | 97.1 → 99.1 | 96.5 → 99.2 |
| Composite and export | 29.7 → 30.0 | 29.9 → 29.3 | 30.1 → 29.8 |

Stage timings exclude queueing and file copies. Line length, retakes and disk speed affect the results. Both runs used the same translation prompts. In a separate run with the updated dialogue prompts and warm caches, the full clip took 293 seconds and peaked at 19,929 MiB.

</details>

### A fresh installation

The system Python was 3.8.10. We installed LightDubber as a regular user in an empty directory. Setup downloaded uv 0.10.8, Python 3.11.15 and SoX without sudo or `ensurepip`. We used local copies of the Python wheels and source archives, and a mirror of the public weights. Setup took 115 seconds, including model verification. Running `setup --packages-only` again took 0.26 seconds. A first download from the public hosts will take additional time.

On this installation, the first full run with the updated dialogue prompts took **489 seconds** and peaked at **19,931 MiB**. All eight lines were dubbed. Two had full lip sync and six had partial lip sync. Of the 633 output frames, 300 contained new lip movements. Seven intervals of dubbed speech retained the original picture for a total of 1.56 seconds. A single line can span several intervals.

We restarted the service with the on-disk cache intact. The next run took **333 seconds** and peaked at **19,929 MiB**. All eight lines were dubbed. Two had full lip sync and six had partial lip sync. The renderer updated 306 frames and left the picture unchanged in seven intervals totaling 1.60 seconds. Chrome played all 633 frames at normal speed with no reported drops. We also changed the instructions for replies, so this comparison does not isolate the effect of caching.

<a id="dialogue"></a>

### Short replies and interruptions

We compared draft and reviewed translations for [nine exchanges](../tests/fixtures/dialogue_quality.json). The reviewer left an interrupted line unfinished and kept Anna’s name when the speaker actually said it. In the interview, the recording date changed but the May 3 release date stayed the same. The product presenter’s greeting, “姐妹们”, came out as “Sisters”. You may want to adapt greetings like this for your audience.

Both runs kept the interruption at “Oh, so it's for...” The other character replied “You've got nothing better to do?” on the first run and “You got nothing better to do?” after the restart. Names still need a listening pass. The English voice pronounced “Zhixia” closer to “Jixia.” [Review individual lines and record another take](workbench.md#review).

<a id="low-vram"></a>

## Earlier BF16 and FP8 runs on one H200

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

A non-root user ran the full clip in low VRAM mode with a separate output directory. The job took **552 seconds** and peaked at **19,939 MiB**. Chrome played all 633 frames. Both tracks lasted 25.32 seconds. Lip sync covered two lines in full and six in part, editing 305 frames in all. Seven intervals retained the original picture. The build used public packages downloaded in advance, with model weights mounted separately.

After rebuilding the container, we verified that the earlier video had the same SHA-256 and its receipt still worked for import. A full run with the revised dialogue prompts took **516 seconds** and peaked at **19,899 MiB**. It rendered 299 frames and kept the original picture for seven intervals totaling 1.76 seconds. The translations differed, so caching alone cannot explain the timing difference.

### Earlier runs in regular mode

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

- **Timing.** One warmed worker processed regular jobs in sequence. We timed each job from submission or completion of the previous job, whichever came later. The first row used another encode of the same animated scene. The [before and after clips](demos/README.md#review) come from the earlier editing test below.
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

The cloud version in the table took a single submission from a client with no CUDA installation, model weights or local inference service.

We also tested Seed Audio with local lip sync, local dubbing with cloud lip sync and a fully hosted LightDubber Pro job on a test endpoint. All three produced complete videos. The Pro job failed on the first attempt and succeeded when we retried with its original receipt. Available models and versions can vary by endpoint. [Check access and pricing](dubbing-api.md#cloud) before uploading footage.

### When a dub runs longer than the original line

In the local dub with hosted lip sync, the final English line kept the original picture. The original voice covered just 15 of the 33 frames in the dubbed line. We reproduced the gap locally using the same mix and timestamps. Local TBDub now checks whether the cue covers a single, complete utterance in one shot. It can extend up to 0.4 seconds on each side if the face stays in view and there is no evidence of a second active speaker.

With the same inputs, local TBDub rendered eight intervals instead of seven. The extra 33 frames at 23.56–24.88 seconds brought the total from 253 to 286. We checked the other character’s mouth during the exchange. All nine speaker assignments in the Seed Audio example stayed the same. We verified this change in the local build only.

<a id="soundtrack"></a>

## Lip sync with a mix and no subtitles

For the [standalone lip sync test](dubbing-api.md#mix), we gave hosted TBDub the original video with its dialogue intact and a time-aligned mix.

- **[Animated drama](demos/cake.lipsync.en.mp4).** TBDub edited 259 of 288 detected speech frames and left the other 29 unchanged.
- **[Two-person interview](demos/interview.lipsync.en.mp4).** TBDub edited all 447 detected speech frames.

The counts exclude undetected speech and can’t measure lip sync accuracy.

In an earlier local test, neither scene received lip edits with the mix alone. Adding timestamps produced 8 and 14 intervals respectively. The two tests used different versions and setups. For your own footage, compare `rendered` and `audio_only` in the `.lipsync.json` report with the video.

## What runs again after a script edit?

### Workbench recording

In the [walkthrough](demos/workbench.mp4?raw=true), we ran dubbing and lip sync locally, [edited lines 7 and 8](workbench.md#review) in *Strawberry Cake* and redubbed both in one click. We previewed the new takes before rendering. The recording skips the wait.

- The first 21 seconds of the two mixes contained identical PCM samples. Line 7 starts at 21 seconds. Both edits appeared in the English subtitles we downloaded.
- The export reused the translation, voices and mix. It reran lip sync planning, rendering and compositing. The report listed eight rendered intervals. The downloaded MP4 matched the job output byte for byte, with 633 frames at 1280 × 720 and 25 fps over 25.32 seconds.

<a id="re-export"></a>

### Exporting after a one-line edit

We [imported a CLI project](workbench.md#import) and changed line 8 to “Got nothing better to do?” Recording the new line took 21.5 seconds. A second take with the same wording took 22.0 seconds. Only the audio for line 8 changed. The workbench reused the first seven lip sync intervals. The new video was ready to download **68.6 seconds** after we clicked Export. The original file stayed intact.

To measure the effect of caching, we ran the same revised soundtrack, face assignments and timing twice. We started the timer after lip sync planning, so these numbers exclude submission, mixing and planning.

| Same lip sync plan | Render all 8 intervals | Reuse 7 and render 1 |
| --- | ---: | ---: |
| Load model | 6.62 s | 6.62 s |
| Inference | 90.18 s | 13.12 s |
| Release model | 0.50 s | 0.50 s |
| Composite | 36.55 s | 35.81 s |
| Total | **133.85 s** | **56.05 s** |
| Peak GPU memory | 12,729 MiB | 12,709 MiB |

Both videos had 633 frames and identical decoded audio. Mean SSIM across the full frame was 0.9979. The images were similar, but judging lip sync still requires watching the speaker and listening to the line. Changing timestamps, speaker assignments, surrounding audio or model settings can invalidate additional intervals.

### Changing the timing and redubbing two lines

We moved the start of the first line from 4.00 to 4.04 seconds. LightDubber reused the first six steps, then ran separation, translation and speech synthesis again. We then edited just the translations of lines 2 and 8. Redubbing both took 28.2 seconds. The audio files for the other six lines matched byte for byte. Both versions played, and the original and translated subtitle files each contained eight cues.

We canceled a new take in a mobile viewport and opened both videos from the project history. Resuming the task brought us back to the editor with our changes intact.

### Earlier timings for a single edit

In a separate test, we dubbed the [25-second animated scene](../examples/dialogue.mp4) from Chinese into English on one H200 with `--low-vram`. We sampled total GPU memory use every 100 ms with `nvidia-smi`.

| Task | Elapsed | Peak GPU memory |
| --- | ---: | ---: |
| Dub and export in the workbench | 329.0 s | 19.4 GiB |
| Redub line 8 | 18.1 s | 7.2 GiB |
| Export the revised video | 174.9 s | 12.4 GiB |
| Run a separate project from the original clip to export | 307.6 s | 19.4 GiB |

The editor loaded all 15 nodes from the original job. We changed line 8 from “You're so free.” to “Are you that bored?” and timed the redub from submission. Only that line went through synthesis again. The aligned audio files for lines 1–7 had the same SHA-256 hashes as the originals.

The export reused 11 nodes and reran mixing, lip sync planning, rendering and compositing. Both exports had 633 frames at 1280 × 720 and 25 fps. The audio and video tracks each lasted 25.32 seconds.

The workbench report counted all eight lines as dubbed. Lip sync covered lines 2 and 8 in full. For the other six, the speaker’s face track covered only part of the line, so only those frames received lip edits.

In a second test, the workbench took 301.4 seconds to produce the dub. Redubbing line 8 with the revised text took 18.0 seconds. A second take with the same wording took 18.3 seconds. Both runs peaked at 7.2 GiB and changed only the audio for line 8.

### Tests before per-line caching

| Project | First render | Save to new audio | Resume to final export |
| --- | ---: | ---: | ---: |
| Animated drama, two edits | 230.6 s | 26.3 s | 129.0 s |
| Interview, one edit | 273.4 s | 25.1 s | 179.8 s |

All eight aligned audio files changed in the animated scene, as did eight of nine in the interview.

## Local test environment

One NVIDIA H200, driver 580.126.09, Linux x86-64, Python 3.11 and uv 0.10.8. The native environments used Python 3.11.15.

| Environment | Main dependencies |
| --- | --- |
| Pipeline | PyTorch 2.8.0+cu128, Transformers from a [pinned commit](../requirements-unified.txt) |
| Translation | vLLM 0.19.1, PyTorch 2.10.0+cu129, Qwen3.5-9B |
| Speech | Qwen3-TTS 12Hz 1.7B Base, PyTorch 2.8.0+cu128 |
| Lip sync | [LightX2V](https://github.com/ModelTC/LightX2V/commit/d511638a3c4f36a36bac2e3dcfffcd3037d178d4), PyTorch 2.11.0+cu128, TBDub Student, 512 × 512, two steps. Low VRAM mode uses FP8 Triton by default. Standard mode uses BF16. [Base settings](../configs/tbdub_server.json). |

### Model downloads and checksums

All 59 files in the [model manifest](../configs/weights.json) passed SHA-256 verification. They totaled 61,649,924,168 bytes.

We downloaded the full set to an empty directory from a local HTTP mirror of verified public weights. We interrupted the SAM Audio download and ran the same command again. The mirror resumed at byte offset 85,983,232. After we damaged one configuration file, setup replaced just that file and the full set passed verification again. Download times from public hosts depend on network conditions and access limits.

### Tests and dependency checks

With GPU access disabled, 255 of 257 tests passed in the main environment. Two required an FP8 GPU or the dedicated TTS environment. On the H200 we ran both suites again in their respective environments. Both FP8 tests and all three speech tests passed. [Run the tests](services.md#code).

`uv pip check` passed for TTS and vLLM. The main and TBDub environments still reported two packaging issues.

- PySceneDetect 0.7.2 declares `opencv-python`. We use `opencv-contrib-python` 4.12.0.88 in the main environment so that only one package supplies `cv2`. Scene detection ran on the samples.
- Decord 0.6.0 carries a `cp36` tag in its wheel metadata. Both Python 3.11 environments, main and TBDub, opened `examples/dialogue.mp4` and reported 608 frames at the original 24 fps.
