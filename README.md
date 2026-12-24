<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="640" alt="LightDubber" />
  </picture>
</p>

<h3 align="center">End-to-end dubbing for multi-speaker, multi-shot video.</h3>

<p align="center">
  Translate conversations, clone speaker voices, and synchronize lips across shot changes.<br />
  Fit translated speech to the original timeline and remix it with the original background sound.
</p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="#quick-start"><img src="https://img.shields.io/badge/Python-3.11-234c41?style=flat-square" alt="Python 3.11" /></a>
  <a href="#features"><img src="https://img.shields.io/badge/Dubbing_languages-10-477866?style=flat-square" alt="10 dubbing target languages" /></a>
  <a href="https://github.com/ModelTC/LightX2V"><img src="https://img.shields.io/badge/Lip--sync-LightX2V-234c41?style=flat-square" alt="Lip-sync powered by LightX2V" /></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#demo">Demo</a> ·
  <a href="#pipeline">Pipeline</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/installation.md">Installation & APIs</a>
</p>

---

**LightDubber** is an open-source video dubbing framework built for **multiple speakers, recurring characters, and changing shots**. It connects who said what to who appears on screen, then translates the conversation, generates dubbed speech, and synchronizes the corresponding faces. It fits the translated speech to the original video timeline.

From interviews and dialogue scenes to single-speaker presentations, LightDubber brings translation, voices, lip motion, and timing into one automated workflow. Use local models or connect your own translation and TTS APIs; each stage can be replaced through a shared interface.

<a id="features"></a>
## Features

| Capability | What it enables |
| :-- | :-- |
| **Multiple speakers** | Associate dialogue with on-screen characters using voice, face identity, and visual speaking cues. |
| **Across shot changes** | Match recurring faces across shots and plan lip-sync edits within each shot's boundaries. |
| **Contextual translation** | Translate each speaker’s lines using the surrounding dialogue and earlier turns. |
| **Voice cloning & lip sync** | Clone each speaker's voice with local Qwen3-TTS or Fish Audio S2 Pro through LightX2V Studio, then drive the matched face with the dubbed speech. |
| **Duration-aware dialogue** | Write concise translations, measure synthesized speech, and use available pauses to fit the original timeline. |
| **Background ambience** | Separate dialogue from background audio, then remix the new voices with the source music and ambient sound. |
| **Local models or APIs** | Choose local inference or translation/TTS APIs independently, and replace individual models without rewriting the workflow. |
| **Web UI, Studio & CLI** | Queue videos in the one-click UI, correct intermediate results on the Studio canvas, or run the pipeline from the command line. |

### Language support

The API accepts 11 source languages for recognition and alignment. Local Qwen3-TTS voice cloning supports 10 target languages.

| Use | Supported languages |
| --- | --- |
| Dubbing targets (10), `target_language` | Chinese (`zh`), English (`en`), Japanese (`ja`), Korean (`ko`), German (`de`), French (`fr`), Russian (`ru`), Portuguese (`pt`), Spanish (`es`) and Italian (`it`). [Qwen3-TTS model card](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) |
| Source audio (11), `source_language` | The ten dubbing languages plus Cantonese (`yue`) support recognition and word-level alignment. The default, `auto`, detects the input language. [Qwen3-ForcedAligner model card](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B) |

To populate a client language selector, read `source_languages` and `target_languages.dubbing` from `GET /api/bootstrap`.

<a id="demo"></a>
## Demo

**Chinese → English**

<table>
<thead>
<tr>
<th align="center" width="50%">Original · Chinese</th>
<th align="center" width="50%">LightDubber · English</th>
</tr>
</thead>
<tbody>
<tr>
<td width="50%" align="center" valign="top">

https://github.com/user-attachments/assets/83d17d3e-f1da-455e-b217-6ded433ff221

</td>
<td width="50%" align="center" valign="top">

https://github.com/user-attachments/assets/ffc9e8b9-be30-41cf-aec9-19c4e5c4f54e

</td>
</tr>
</tbody>
</table>

<a id="pipeline"></a>
## Pipeline

<p align="center">
  <img src="docs/assets/lightdubber-pipeline-v2.png" width="1100" alt="LightDubber pipeline: recognize speech and speakers, separate dialogue and background, translate using a local LLM or API, synthesize voices using local TTS or an API, edit lip motion with LightX2V, then composite and export." />
</p>

**Dialogue, voices, faces, and timing—all coordinated in one workflow.**

1. **Map the conversation across shots.** Detect shot boundaries, recover dialogue and timing, and associate spoken lines with recurring on-screen characters.
2. **Translate and voice each turn.** Use conversational context to translate each line, and generate the new speech with local voice cloning or your chosen TTS API.
3. **Synchronize the right face.** Drive the matched speaker's mouth with the translated audio, then blend the edited region back into its original shot.
4. **Fit the dub to the scene.** Place the measured speech within its dialogue window and mix it with the original background on the same timeline.

<details>
<summary>Timing modes and voice options</summary>

Local and API models share timing and retry rules. Each line can use up to three translation versions and three measured TTS takes per version. The pipeline accepts the first take that meets the timing target. If the remaining take is too long, it speeds it up to fit. If it is too short, the remaining interval stays silent.

LightX2V Studio reuses the same cloned voice across a speaker's lines. OpenAI-compatible TTS uses a configured preset voice. Dialogue without a reliable visible face is dubbed without a mouth edit.

</details>

<a id="quick-start"></a>
## Quick start

Clone the repository and follow the environment and weight setup for your backend. [Installation](docs/installation.md#setup)

```bash
git clone https://github.com/ModelTC/LightDubber.git
cd LightDubber
```

| Choose a service | Launch command | Open in your browser |
| --- | --- | --- |
| Automatic dubbing with local LightLLM and Qwen3-TTS | `bash scripts/serve.sh local` | `http://127.0.0.1:18320/` |
| Automatic dubbing with TokenHub translation and LightX2V Studio voice cloning | `bash scripts/serve.sh api` | `http://127.0.0.1:18320/` |
| LightDubber Studio to edit timestamps, scripts, voices, and face assignments on a node canvas | `bash scripts/serve.sh studio` | `http://127.0.0.1:18321/studio` |

The launcher starts the local model services required by the selected mode. For API mode, set your TokenHub model ID before launch and enter the keys at the prompt. [API setup](docs/installation.md#api)

The Studio editor uses local models by default and accepts `--backend api` for hosted translation and speech. Add `--public` to share the web UI. [GPU allocation, service logs, and shutdown](docs/installation.md#operations) · [Studio editor guide (Chinese)](docs/studio.md)

### Video translation in LightX2V Studio

Go to **Create → Video Generation → Video Translation**, upload a video, select a model and target language, and choose whether to sync lips.

- **LightDubber** translates dialogue line by line, clones voices, and mixes the original background back in. Choose it when ambient sound matters.
- **Seed Audio 1.5** (`SeedAudioDub`) uses Volcengine Ark to generate a dubbed soundtrack and subtitles. It favors conversational phrasing and aims to retain the original voice and tone. Background sounds may be quieter.

With lip sync enabled, both models use LightDubber to match speakers to faces and TBDub to animate the matched lips. Segments without a reliable face match receive audio only.

**Seed setup** requires the LightX2V Studio backend. Enable `dub / SeedAudioDub` in the Studio pipeline and worker configurations. Set `ARK_API_KEY` (or `VOLCENGINE_LLM_API_KEY`) and the S3-compatible storage configuration `DATA_URL` on the worker. Mount the worker’s `$LIGHTDUBBER_STATE_DIR/seed` directory at `configs/seed-inbox` in the LightDubber service.

### Dubbing API on eight L40S GPUs

Each worker runs the full video pipeline in order. TokenHub translates the dialogue, local Qwen3-TTS clones the speakers’ voices, and LightX2V TBDub renders lip sync. Update the two repositories, install the environments and download the model bundle before starting the service. [L40S deployment skill](.agents/skills/deploy-lightdubber-l40s/SKILL.md)

Choose one layout for GPUs 0–7 and run its command from the LightDubber root. Stop the running layout before switching.

| Layout | Concurrent videos | GPU allocation | Launch command |
| --- | ---: | --- | --- |
| Eight single-GPU workers | 8 | Each worker runs all local stages on its own GPU. API ports 18320–18327. | `bash scripts/serve_gpus.sh` |
| One eight-GPU worker | 1 | GPU 0 runs the speech and face models. TBDub uses sequence parallelism across GPUs 0–7. API port 18320. | `.venv/bin/python -m scripts.serve_gpu --sp-gpus 0,1,2,3,4,5,6,7` |

On this PCIe L40S host, eight concurrent two-second videos finished in 36.3 s with eight independent workers and 202.7 s with one SP8 worker. For one 125-frame lip render, latency was 10.11 s on one GPU and 8.45 s with SP8. [Benchmark details](docs/local-precision.md#八张-l40s-上的部署对照)

Once the API is ready, submit a video from a second terminal on the same host. The client selects an idle worker and downloads the dubbed video, source transcript and translation. With the eight-GPU worker, add `--api http://127.0.0.1:18320` to submit directly to its queue. [Concurrent submissions and health checks](.agents/skills/deploy-lightdubber-l40s/SKILL.md) · [L40S performance measurements](docs/local-precision.md)

```bash
.venv/bin/python scripts/dub_video.py --source input.mp4 \
  --target-language en --output outputs/example/final.mp4
```

## Results and development

The L40S API keeps four files per successful job in `output/` — the uploaded video (`original.<ext>`), the finished video (normally `final.mp4`), the source transcript (`source.txt`) and the translation (`translated.txt`). The job response at `GET /api/jobs/{id}` includes separate translation and TTS timings when the speech stage ran. [Job and stage log locations](docs/installation.md#logs)

<details>
<summary>Code layout and stage interfaces</summary>

```text
main.py                  CLI entry point
runtime/                 Pipeline, configuration, clients, resident processes
stages/
  prepare/               Normalize video and audio
  recognition/           ASR, alignment, acoustic speaker labels
  speakers/              Face detection, active speaking, identity binding
  separation/            Dialogue/background separation
  speech/                Translation and voice synthesis
  lipsync/               Crop planning and LightX2V requests
  postprocess/           Mix, composite, export
workflow/                Typed nodes, graph execution, and reusable results
studio/                  Editor API, workflow storage, and run queue
web/                     Uploads, job queue, result viewer, and static UI
scripts/                 Installation, downloads, service launchers
```

The CLI and web workers share `Pipeline`. Model stages expose `run_stage(...)` in `run.py`, model/service adapters in `model.py`, and helpers in `utils.py`. Export stages keep focused audio and video modules. `runtime/paths.py` owns job artifact paths. S3FD, LoCoNet, and SAM-Audio inference code lives with the stages that use it.

TTS reuses audio for identical requests. Face detection caches fixed-shape prior boxes and overlaps frame encoding with detection. CPU regression tests cover caching, stage dispatch, and resume:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

</details>

## Acknowledgements

Built with [LightX2V](https://github.com/ModelTC/LightX2V), [LightLLM](https://github.com/ModelTC/LightLLM), and the upstream models listed in [SOURCES.json](SOURCES.json). Original licenses and notices are preserved in [licenses/](licenses/). [vLLM](https://github.com/vllm-project/vllm) is available as an alternative local translation backend.
