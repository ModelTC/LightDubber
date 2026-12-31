<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="360" alt="LightDubber" />
  </picture>
</p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> · <a href="#quick-start">Setup</a> · <a href="docs/dubbing-api.md">API</a> · <a href="https://x2v.light-ai.top/">Studio</a>
</p>

# Dub short dramas in 10 languages

LightDubber follows speakers across cuts, translates the dialogue and dubs each character in their own voice. It syncs the visible speaker’s lips and mixes the new lines with the original music and ambience.

[Run locally](#quick-start) without an API key, [use the API for one step](docs/dubbing-api.md#hybrid) or [run the entire job in the cloud](#usage).

<a id="demo"></a>

## Strawberry Cake · Four takes

<p align="center">
  <a href="docs/demos/cake.compare.mp4"><img src="docs/demos/cake.compare.jpg" width="700" alt="Play the 20-second comparison of the Mandarin original, local draft, reviewed dub and Seed Audio dub" /></a>
  <br />
  <a href="docs/demos/cake.compare.mp4"><strong>▶ Watch 20s</strong></a> · <a href="examples/dialogue.mp4">Original</a> · <a href="docs/demos/studio.mp4">The edit</a> · <a href="docs/demos/README.md">All samples</a>
</p>

One classmate cuts the other off mid-sentence. We edited two lines in the local draft to keep the interruption and turn “You’re so free” into a comeback. The last five seconds are Seed Audio’s take, with no script edits.

<details>
<summary>Compare the lines and download each full clip</summary>

| Starts at | Version | Dialogue |
| --- | --- | --- |
| 00:00 | [Mandarin original](examples/dialogue.mp4) | 哦，原来是给…… / 你很闲？ |
| 00:05 | [Local draft](docs/demos/cake.en.mp4) | Oh, so it’s for you. / You’re so free. |
| 00:10 | [Edited locally](docs/demos/cake.edit.en.mp4) | Oh, so it was for… / Got nothing better to do? |
| 00:15 | [Seed Audio, unedited](docs/demos/cake.seed-api.en.mp4) | Oh, so it was for… / Do you have nothing better to do? |

</details>

[Interview · Mandarin to English](docs/demos/interview.en.mp4) · [Dry cleaner · English to Spanish](docs/demos/counter.es.mp4) · [Lip sync with an existing dub](docs/demos/interview.lipsync.en.mp4)

<a id="usage"></a>

## Three ways to use LightDubber

| Setup | What runs where | Requirements |
| --- | --- | --- |
| [Local](#quick-start) | Keep footage on your machine and run translation, dubbing and lip sync locally. | An NVIDIA GPU. No platform credits. |
| [Local + API](docs/dubbing-api.md#hybrid) | Pair Seed Audio with local lip sync, or send your local dub to hosted TBDub for lip sync. | A GPU and an API key. Only the hosted step uses credits. |
| Hosted | Upload in [LightX2V Studio](https://x2v.light-ai.top/) or [submit one API job](docs/dubbing-api.md#cloud) for the full video. | No local GPU. Platform pricing applies. |

<a id="quick-start"></a>

## Dub the sample on your GPU

Use Linux x86-64, an NVIDIA GPU, Docker Compose v2 and the NVIDIA Container Toolkit. The models take about 61.65 GB to download. Allow 150 GB of disk space.

On one H200, this 25-second scene peaked at 79.4 GiB in the regular mode and **19.4 GiB** in [low VRAM mode](docs/installation.md#low-vram). For a 24 GB GPU, start with the low VRAM instructions. We have not tested an RTX 4090. [Timings and image quality](docs/verification.md#low-vram)

```bash
git clone --depth 1 https://github.com/ModelTC/LightDubber.git
cd LightDubber
docker compose up --build
```

In a second terminal, run `docker compose ps` in the repository. Once the service is `healthy`, open the [local workbench](http://127.0.0.1:18320/), upload `examples/dialogue.mp4`, select English and click **开始翻译**. Download the video and dialogue when the job finishes.

[Native setup and CLI](docs/installation.md#native) · [Review dialogue and speakers](docs/installation.md#studio) · [Troubleshooting](docs/installation.md#logs)

## Review dialogue and keep names consistent

- In the [local editor](docs/installation.md#studio), check the speakers, rewrite lines and listen before export. We changed two lines in this scene. The editor regenerated all eight. [Time spent on each step](docs/verification.md#what-runs-again-after-an-edit)
- Give Seed Audio the same [list of character names](docs/dubbing-api.md#review) for every episode. At 00:17 in the full dub, 之夏 becomes [Zhixia by default](docs/demos/cake.seed-api.en.mp4) or [Summer with the glossary](docs/demos/cake.seed-local.en.mp4).

<a id="features"></a>

## Choose where to run each step from the CLI

Start with `./lightdubber translate examples/dialogue.mp4 --to en` in the repository root. Append the options below. If either step runs locally, [start the native service](docs/installation.md#native) first.

| Play the video | Options | Media sent to the platform |
| --- | --- | --- |
| [All local](docs/demos/cake.local.en.mp4) | None | None |
| [Seed Audio + local lip sync](docs/demos/cake.seed-local.en.mp4) | `--dub seed --lipsync local` | Original video |
| [Local dub + hosted lip sync](docs/demos/cake.local-api.en.mp4) | `--dub local --lipsync api` | Original video, mix and timed dialogue |
| [All hosted](docs/demos/cake.seed-api.en.mp4) | `--dub seed --lipsync api` | Original video, one job |

Use a different `--output` filename for each combination you try. Hosted steps use platform credits. Set `LIGHTX2V_API_KEY` and add `--quote` to check the estimate. Replace it with `--yes` to submit. A fully hosted run needs only Python 3 and ffprobe on your machine. [Commands, uploads and resuming a download](docs/dubbing-api.md)

**Review the dub first.** Add `--output-type audio` to export a WAV mix. Use `--lipsync off` to export an MP4 with the new soundtrack and the original picture.

**Already have the dub?** Give TBDub the original video and the approved mix to skip translation and speech synthesis. This example uses the local service.

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio mix.wav
```

Keep the original dialogue in the video and line up the start of both tracks. SRT or JSONL cues are optional. Off-screen speech, occlusion or ambiguous speakers can leave the original picture in place.

[Check which intervals changed](docs/services.md#soundtrack)

<a id="pipeline"></a>
<a id="language-support"></a>

## Local models and languages

The default pipeline uses Qwen3.5-9B for translation, Qwen3-TTS for voices and TBDub on LightX2V for lip sync. It dubs into Chinese, English, Japanese, Korean, German, French, Russian, Portuguese, Spanish and Italian. Source recognition also supports Cantonese. [Language codes](runtime/languages.py)

<details>
<summary>Local pipeline diagram</summary>

![Speaker identification, translation, voice synthesis, lip sync and export](docs/assets/lightdubber-pipeline-v2.png)

</details>

[Installation and troubleshooting](docs/installation.md) · [Queue and model services](docs/services.md) · [Optional L40S FP8 deployment](.agents/skills/deploy-lightdubber-l40s/SKILL.md) · [Code map](docs/services.md#code) · [Inference performance](docs/inference-performance.md)

## Rights and credits

Get permission to use the footage, likenesses and voices. Each model has its own terms. [InsightFace pretrained weights](https://github.com/deepinsight/insightface#license) have non-commercial research restrictions. Obtain suitable rights or replace restricted models before commercial distribution.

Thanks to [LightX2V](https://github.com/ModelTC/LightX2V), [vLLM](https://github.com/vllm-project/vllm), [LightLLM](https://github.com/ModelTC/LightLLM) and the upstream projects in [SOURCES.json](SOURCES.json). [Third-party licenses](licenses/)
