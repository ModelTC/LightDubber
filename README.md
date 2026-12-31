<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="640" alt="LightDubber" />
  </picture>
</p>

<h3 align="center">Dub short dramas in 10 languages</h3>

<p align="center">
  Keep each character’s voice across cuts, sync their lips and preserve the original music and ambience.<br />
  Run locally without an API key, use the API for dubbing or lip sync, or dub the whole video in Studio.
</p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="#quick-start"><img src="https://img.shields.io/badge/Python-3.11-234c41?style=flat-square" alt="Python 3.11" /></a>
  <a href="#pipeline"><img src="https://img.shields.io/badge/Dubbing_languages-10-477866?style=flat-square" alt="10 dubbing target languages" /></a>
  <a href="https://github.com/ModelTC/LightX2V"><img src="https://img.shields.io/badge/Lip--sync-LightX2V-234c41?style=flat-square" alt="Lip-sync powered by LightX2V" /></a>
</p>

<p align="center">
  <a href="#demo">Demo</a> ·
  <a href="#usage">Local &amp; cloud</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#pipeline">Models &amp; languages</a> ·
  <a href="docs/dubbing-api.md">API</a> ·
  <a href="https://x2v.light-ai.top/">Studio</a>
</p>

---

<a id="demo"></a>

## Strawberry Cake · Four takes

https://github.com/user-attachments/assets/f5bc3344-d5bc-4c07-b66a-ca0cc51aed6f

<p align="center">
  <a href="docs/demos/cake.compare.mp4">20s comparison (MP4)</a> · <a href="examples/dialogue.mp4">Original</a> · <a href="docs/demos/studio.mp4">The edit</a> · <a href="docs/demos/README.md">All samples</a>
</p>

One classmate cuts the other off mid-sentence. We edited two lines in the local draft to keep the interruption and turn “You’re so free” into a comeback. The last five seconds are Seed Audio’s take, with no script edits.

<details>
<summary>Compare the lines and watch the full scene in each version</summary>

| Starts at | Version | Dialogue |
| --- | --- | --- |
| 00:00 | [Mandarin original](examples/dialogue.mp4) | 哦，原来是给…… / 你很闲？ |
| 00:05 | [Local draft](docs/demos/cake.en.mp4) | Oh, so it’s for you. / You’re so free. |
| 00:10 | [Edited locally](docs/demos/cake.edit.en.mp4) | Oh, so it was for… / Got nothing better to do? |
| 00:15 | [Seed Audio, unedited](docs/demos/cake.seed-api.en.mp4) | Oh, so it was for… / Do you have nothing better to do? |

<table>
<tr>
<th width="50%">Mandarin original</th>
<th width="50%">Local draft</th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/17e71e07-6426-4ad2-b871-9e96d80a347d

</td>
<td valign="top">

https://github.com/user-attachments/assets/021f06e2-1962-45e0-b701-f1b7932f0afb

</td>
</tr>
<tr>
<th width="50%">After review</th>
<th width="50%">Seed Audio</th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/fc11ee50-3f10-49b9-95b6-aaa164e6fb21

</td>
<td valign="top">

https://github.com/user-attachments/assets/12e8a7b8-aaf9-4b64-a21d-c78ff0f70ae1

</td>
</tr>
</table>

</details>

### More demos

<table>
<tr>
<th width="50%"><a href="docs/demos/interview.en.mp4">Interview · Mandarin to English</a></th>
<th width="50%"><a href="docs/demos/interview.lipsync.en.mp4">Interview · Lip sync with an existing dub</a></th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/991a29c4-688b-43b5-ad36-50c98116075a

</td>
<td valign="top">

https://github.com/user-attachments/assets/14e38e1a-3804-4a23-b877-4a9ae4263c6d

</td>
</tr>
<tr>
<th width="50%"><a href="docs/demos/counter.es.mp4">Dry cleaner · English to Spanish</a></th>
<th width="50%"><a href="docs/demos/studio.mp4">Strawberry Cake · Editing two lines</a></th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/8eb506ae-ff53-4e9a-8fce-2f2bfe4e11ac

</td>
<td valign="top">

https://github.com/user-attachments/assets/52b78868-9fb2-498f-bad7-a7ee33ea31ae

</td>
</tr>
</table>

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

| Setup (MP4) | Options | Media sent to the platform |
| --- | --- | --- |
| [All local](docs/demos/cake.local.en.mp4) | None | None |
| [Seed Audio + local lip sync](docs/demos/cake.seed-local.en.mp4) | `--dub seed --lipsync local` | Original video |
| [Local dub + hosted lip sync](docs/demos/cake.local-api.en.mp4) | `--dub local --lipsync api` | Original video, mix and timed dialogue |
| [All hosted](docs/demos/cake.seed-api.en.mp4) | `--dub seed --lipsync api` | Original video, one job |

<details>
<summary>Watch the same scene dubbed with all four setups</summary>

<table>
<tr>
<th width="50%">All local</th>
<th width="50%">Seed Audio + local lip sync</th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/beb65637-3ba4-4eb7-9850-516bd8a9ea89

</td>
<td valign="top">

https://github.com/user-attachments/assets/fbf9323f-c663-4f38-a6d1-9ed7baa5ba35

</td>
</tr>
<tr>
<th width="50%">Local dub + hosted lip sync</th>
<th width="50%">All hosted</th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/ccce295b-de07-4bab-b673-823b6f928edf

</td>
<td valign="top">

https://github.com/user-attachments/assets/12e8a7b8-aaf9-4b64-a21d-c78ff0f70ae1

</td>
</tr>
</table>

</details>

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
