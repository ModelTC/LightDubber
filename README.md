<p id="lightdubber" align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="480" alt="LightDubber" />
  </picture>
</p>

<h3 align="center">One command for multilingual video dubbing</h3>
<p align="center">
  Localize short dramas, online videos and product demos with voice cloning, lip sync and speaker tracking across shots.<br>
  Run everything locally on a single GPU or use cloud APIs as needed.
</p>

<p align="center">
  <a href="#demo"><strong>Demos</strong></a> ·
  <a href="#workbench"><strong>Workbench</strong></a> ·
  <a href="#quick-start"><strong>Quick start</strong></a> ·
  <a href="docs/installation.md"><strong>Install</strong></a> ·
  <a href="docs/dubbing-api.md"><strong>API</strong></a> ·
  <a href="https://x2v.light-ai.top/"><strong>Try it online</strong></a> ·
  <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="#pipeline"><img src="https://img.shields.io/badge/Local-10_languages-234c41?style=flat-square" alt="10 languages locally" /></a>
  <a href="#pipeline"><img src="https://img.shields.io/badge/Cloud-80%2B_languages-477866?style=flat-square" alt="80+ languages in the cloud" /></a>
  <a href="#performance"><img src="https://img.shields.io/badge/Low_VRAM-19.4_GiB-234c41?style=flat-square" alt="19.4 GiB peak on one H200 in low VRAM mode" /></a>
</p>

https://github.com/user-attachments/assets/01da9628-75fd-44bd-aa71-66ebcff244f5

LightDubber isolates the dialogue, matches each speaker’s new lines to the original timing and mixes the voices back in with the music and ambient sound. You can run the whole process locally without an API key or fees.

## Install

Follow the [Linux](docs/installation.md#native) or [Docker](docs/installation.md#local) guide. Allow 150 GB of free disk space. [Instructions for a coding agent](docs/agent-setup.md)

<details>
<summary>Ask Claude Code or Codex to install LightDubber and dub a sample clip</summary>

```text
Install https://github.com/ModelTC/LightDubber/tree/codex/local-quickstart
Follow docs/agent-setup.md. Check disk space and pick an idle GPU.
Start in local low VRAM mode and dub examples/dialogue.mp4 into English.
Check the video, audio and lip sync report. Tell me where to find the result.
```

</details>

<a id="demo"></a>

## Demos

Unmute the videos to compare the original voices with the dubs.

### Short drama · Three languages, all local

We dubbed the same scene into Chinese, Japanese and Spanish. We revised the Chinese and Japanese scripts and used the first Spanish draft.

<table>
<tr>
<td colspan="3" align="center"><strong>Original · English</strong>

https://github.com/user-attachments/assets/0083d86f-0615-4fcf-baaa-e340f181e9fc

</td>
</tr>
<tr>
<th width="33.33%">Chinese</th>
<th width="33.33%">Japanese</th>
<th width="33.33%">Spanish</th>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/99d1f0b6-0633-42ee-9828-88e690603d93

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/33379d5f-93bc-4c9e-978d-ffc5d2232dee

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/b9d27969-1b5d-4fca-b6a7-3b1eacf62051

</td>
</tr>
</table>

### Animated drama · Local, hybrid and cloud

Compare three English dubs of the same scene. At 00:17, the hybrid version uses “Summer” from a glossary. The cloud version uses “Zhixia” without a glossary. At 00:20, listen for the interruption.

<table>
<tr>
<td colspan="3" align="center"><strong>Original · Mandarin</strong>

https://github.com/user-attachments/assets/c0ab5496-4615-4564-91bf-36863784970b

</td>
</tr>
<tr>
<td width="33.33%" align="center"><strong>Local</strong><br>Local dubbing<br>Local lip sync</td>
<td width="33.33%" align="center"><strong>Hybrid</strong><br>Seed Audio dubbing<br>Local lip sync</td>
<td width="33.33%" align="center"><strong>Cloud</strong><br>Seed Audio dubbing<br>Hosted TBDub lip sync</td>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/f370d4ea-efcb-415a-8ec8-eb9c708c4e65

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/7b7e2d20-ba21-419a-8e59-01f436eb6d04

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/96c9d8a8-2ba1-4e76-a58e-4591c1329ae4

</td>
</tr>
</table>

### E-commerce product demo

At 00:12, the English dub pauses for a second after “once you spread it out…” as the presenter shows the texture of the serum on the back of her hand.

<table>
<tr>
<th width="50%">Original · Mandarin</th>
<th width="50%">English dub · Fully local</th>
</tr>
<tr>
<td valign="top" align="center">

https://github.com/user-attachments/assets/da967065-b313-4394-810a-c00a637837ec

</td>
<td valign="top" align="center">

https://github.com/user-attachments/assets/39375c15-d246-4ab3-b1b8-3c1d51bfc760

</td>
</tr>
</table>

### More demos

<table>
<tr>
<td width="25%" align="center" valign="top">
  <a href="docs/demos/README.md#two-person-interview"><img src="docs/demos/interview-cover.jpg" alt="" /><br>Two-person interview</a>
</td>
<td width="25%" align="center" valign="top">
  <a href="docs/demos/README.md#interview-close-up"><img src="docs/demos/podcast-cover.jpg" alt="" /><br>Interview close-up</a>
</td>
<td width="25%" align="center" valign="top">
  <a href="docs/demos/README.md#review"><img src="docs/demos/review-cover.jpg" alt="" /><br>Script review</a>
</td>
<td width="25%" align="center" valign="top">
  <a href="docs/demos/README.md#lip-sync"><img src="docs/demos/lipsync-cover.jpg" alt="" /><br>Lip sync only</a>
</td>
</tr>
</table>

[All demos and downloads](docs/demos/README.md) · [Run notes](docs/verification.md)

<a id="workbench"></a>

## Local workbench

### Manage translation projects

- **Translate a video.** Upload a clip and choose a target language to get a dubbed video and subtitles.
- **Choose where each step runs.** Run dubbing and lip sync locally or use the cloud API for either step.
- **Manage projects.** Track progress, preview finished videos and download subtitles. You can also import CLI jobs and free up disk space.

[![Switching between recent projects, downloading English subtitles for Strawberry Cake and checking disk usage](docs/assets/workbench-projects.webp)](docs/workbench.md#projects)

### Review the translation

- **Edit line by line.** Revise the translation alongside the original dialogue as you watch the scene.
- **Compare takes.** Select a line on the timeline and listen to the original and the dub to check tone and timing.
- **Redub only your edits.** With local dubbing, you can redo a single line or update all your edits at once.

In *Strawberry Cake*, one classmate cuts the other off with “你很闲？” The first draft read “You're so free.” Watch us change it to “Got nothing better to do?” and play back the new take.

[![Editing the last two lines and redubbing them together in the workbench](docs/assets/workbench.webp)](docs/demos/workbench.mp4?raw=true)

[Watch the 29-second editing demo with sound](docs/demos/workbench.mp4?raw=true) · [Workbench guide](docs/workbench.md)

<a id="quick-start"></a>

<a id="features"></a>

## Quick start

[Start the service](docs/installation.md#native) and open the [workbench](http://127.0.0.1:18320/). Try the **漫剧配音** sample in the sidebar or upload a video. Pick a target language, then choose **直接翻译** (Translate) for a finished video or **先校对译文** (Review first) to listen before rendering.

You can [choose where to run dubbing and lip sync](docs/workbench.md#settings) separately. If you don’t have a GPU, [check model access and pricing with `--quote`](docs/dubbing-api.md#cloud) before you [start the CPU-only workbench](docs/installation.md#cloud).

<details>
<summary>Use the CLI to dub a video, make several language versions or call the API</summary>

Open a second terminal in the repository root. The first two examples run locally without an API key.

**Dub the animated scene from Mandarin into English**

```bash
./lightdubber translate examples/dialogue.mp4 --to en
```

The English dub is saved as `examples/dialogue.en.mp4`. The transcript, translation and any available SRT subtitles go in the same directory. [Import the CLI job](docs/workbench.md#import) to review it in the workbench.

**Dub one video into several languages**

This loop dubs the short drama from the first demo into Chinese, Japanese and Spanish.

```bash
for lang in zh ja es; do
  ./lightdubber translate docs/demos/counter.en.mp4 --to "$lang" --output "outputs/counter.$lang.mp4"
done
```

Look in `outputs/` for the three videos ending in `.zh.mp4`, `.ja.mp4` and `.es.mp4`. To dub your own video, change the input path and [language codes](runtime/languages.py).

**Run just one step in the cloud**

Set your [LightX2V API key](docs/dubbing-api.md#cloud), then add the flags for your preferred setup to either command above. Use `--quote` to check the cost and replace it with `--yes` to submit the job.

- **Dub in the cloud, sync lips locally.** Use `--dub seed --lipsync local` for Seed Audio 1.5. For LightDubber Pro, replace `--dub seed` with `--dub lightdubber-api`.
- **Dub locally, sync lips in the cloud.** Use `--dub local --lipsync api` to send the original video, finished mix and timed dialogue to TBDub.

</details>

<a id="usage"></a>

## Why LightDubber?

- **Keep each character’s voice.** LightDubber identifies each speaker and mixes the new dialogue with the original music and ambience. Seed Audio can also preserve the timing of pauses and interruptions.
- **Follow the speaker across cuts.** LightDubber syncs the lips of the person speaking on screen. If the speaker is off camera, obscured or hard to identify, it may leave the shot unchanged and replace only the dialogue.
- **Keep names consistent across episodes.** Give Seed Audio one [glossary](docs/dubbing-api.md#review) for the whole season, including character names, places and terms specific to the series.
- **Edit the dub line by line.** Revise the translation and preview the voices in the [workbench](docs/workbench.md#review). If you’ve already approved the script, give Seed Audio an SRT file in the target language.
- **Use a dub you already have.** [TBDub](docs/dubbing-api.md#mix) can sync lips using the original video with its audio intact and your finished mix. You don’t need subtitles or another translation pass.
- **Bring your own models.** You can [configure translation and text-to-speech separately](docs/services.md#use-another-translation-provider) using OpenAI-compatible APIs.

<a id="pipeline"></a>
<a id="language-support"></a>

### Deployment options and languages

When you run LightDubber locally, you can choose separate models for translation and speech synthesis. Seed Audio 1.5 and LightDubber Pro handle both in a single API call.

| Dubbing option | Translation | Speech synthesis | Languages | When to use it |
| --- | --- | --- | --- | --- |
| LightDubber (local) | Qwen3.5-9B | Qwen3-TTS | [10](runtime/languages.py) | Edit the script and redub just the lines you change. |
| Seed Audio 1.5 | Cloud | Cloud | 30 | Dub scenes with several speakers. After edits, redub the full clip. |
| LightDubber Pro | Cloud | Cloud | [83](configs/cloud_target_languages.json) | Dub in more languages, preview the audio and export subtitles. |

The table shows the default local models. The workbench refreshes the language counts when you connect to the cloud.

**Choose lip sync separately.** With any of these options, you can run TBDub locally or in the cloud, or skip lip sync to keep the original footage.

| Setup | Translation and dubbing | Lip sync | Peak GPU memory | API fees |
| --- | --- | --- | ---: | --- |
| [Local](docs/installation.md) | Local LightDubber | Local TBDub | 19.4 GiB | None |
| [Hybrid](docs/dubbing-api.md#hybrid) | Seed Audio 1.5 or LightDubber Pro | Local TBDub | 12.4 GiB | Translation and dubbing only |
| [Hybrid](docs/dubbing-api.md#hybrid) | Local LightDubber | Cloud TBDub | 19.4 GiB | Lip sync only |
| [Cloud](docs/dubbing-api.md#cloud) | Seed Audio 1.5 or LightDubber Pro | Cloud TBDub | No local GPU needed | Platform rates |

The figures above come from an [earlier comparison](docs/verification.md#low-vram) of the same [25-second clip](examples/dialogue.mp4) on one H200 in [low VRAM mode](docs/installation.md#low-vram). We used Seed Audio 1.5 for cloud dubbing. Local translation accounted for the peak, so offloading lip sync alone didn’t reduce it.

With a fully local setup, your footage stays on your machine. If your account has access to video translation, you can use [the LightX2V web app](https://x2v.light-ai.top/) or submit the entire job in [one API request](docs/dubbing-api.md#cloud) without a local GPU.

<a id="performance"></a>

### Local inference performance

Dubbing this [25-second scene](examples/dialogue.mp4) from Mandarin to English in low VRAM mode used about **19.5 GiB** on one H200. With the same translation prompts, the optimizations cut the first run from 587 to 423 seconds. We also tested the revised dialogue prompts on a fresh installation. The first run took **489 seconds**. A later run with a warm disk cache took **333 seconds** after a restart. [See timings by stage](docs/verification.md#first-run).

The table below compares BF16 and FP8 on an earlier build. Times include translation, dubbing and lip sync.

| Mode | Lip sync precision | Peak GPU memory | End-to-end time |
| --- | --- | ---: | ---: |
| Regular | BF16 | 79.38 GiB | 186.6 s |
| Low VRAM | BF16 | 19.43 GiB | 304.8 s |
| Low VRAM | FP8 (first conversion) | 19.43 GiB | 362.8 s |
| Low VRAM | FP8 (cached weights) | **19.40 GiB** | 308.8 s |

The first FP8 run also included a second pass to shorten and re-record one line. [Precision comparison](docs/verification.md#low-vram) · [Re-exporting after a one-line edit](docs/verification.md#re-export)

On a 24 GB card such as the RTX 4090, try [low VRAM mode](docs/installation.md#low-vram). It uses FP8 for lip sync by default.

## Docs

[Installation](docs/installation.md) · [Troubleshooting](docs/troubleshooting.md) · [Workbench guide](docs/workbench.md) · [API and quotes](docs/dubbing-api.md) · [Pipeline](docs/assets/lightdubber-pipeline-v2.png) · [Services and code](docs/services.md) · [Benchmarks](docs/verification.md)

<a id="rights-and-credits"></a>

## Acknowledgments

Thanks to [LightX2V](https://github.com/ModelTC/LightX2V), [vLLM](https://github.com/vllm-project/vllm), [LightLLM](https://github.com/ModelTC/LightLLM) and the upstream projects listed in [SOURCES.json](SOURCES.json).

## 📄 License

LightDubber has no project-wide license at this time. Third-party code and model weights have their own terms. See the [licenses and notices](licenses/) for individual components.

- **Model weights.** The default setup downloads [InsightFace’s `buffalo_l` weights](https://github.com/deepinsight/insightface/tree/master/model_zoo), which are available for non-commercial research only. For commercial use, obtain a separate license or replace the weights.
- **Redistribution.** The [LoCoNet version included here](licenses/upstream/loconet/LOCAL_CHANGES.md) came without a repository-wide license. Check the file notices and confirm redistribution rights with the authors before sharing that code.

Make sure you have permission to use the footage, voices and likenesses in your videos.
