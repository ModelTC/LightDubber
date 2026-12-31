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

Follow the [Linux](docs/installation.md#native) or [Docker](docs/installation.md#local) guide. Allow 150 GB of free disk space.

<details>
<summary>Ask Claude Code or Codex to install LightDubber and dub a sample clip</summary>

```text
Install https://github.com/ModelTC/LightDubber/tree/codex/local-quickstart
Follow docs/installation.md. Check disk space and pick an idle GPU.
Start in local low VRAM mode and dub examples/dialogue.mp4 into English.
Check the video, audio and lip sync report. Tell me where to find the result.
```

</details>

<a id="demo"></a>

## Demos

Unmute the videos to compare the original voices with the dubs.

### Short drama

“I’m still in it.” “Sorry, I thought you were a mannequin.” All three dubs ran locally. We edited the Chinese and Japanese scripts and kept the first Spanish draft.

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

### Animated drama

Zhixia or Summer? Listen at 00:17. The hybrid dub uses Seed Audio with a glossary and local lip sync. You’ll hear Summer there and Zhixia in the cloud dub.

<table>
<tr>
<td colspan="3" align="center"><strong>Original · Mandarin</strong>

https://github.com/user-attachments/assets/c0ab5496-4615-4564-91bf-36863784970b

</td>
</tr>
<tr>
<th width="33.33%">Local</th>
<th width="33.33%">Hybrid · Seed Audio</th>
<th width="33.33%">Cloud · Seed Audio</th>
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

<details>
<summary>20 seconds · Four takes on the same comeback</summary>

Original, local draft, revised dub and Seed Audio. Five seconds each.

https://github.com/user-attachments/assets/ecda0ef5-c3ed-4f9b-850c-1255faa4eafa

We changed two lines in the [local editor](docs/installation.md#studio). One speaker trails off at “Oh, so it was for…” and the other cuts in with “Got nothing better to do?” instead of “You’re so free.”

<table>
<tr>
<td width="50%" valign="top" align="center"><strong>Local draft</strong>

https://github.com/user-attachments/assets/c8c744d4-6309-4768-a95d-35e06951d5bb

</td>
<td width="50%" valign="top" align="center"><strong>After review</strong>

https://github.com/user-attachments/assets/622a5687-2e2d-4476-80eb-ddb4dd8221c2

</td>
</tr>
</table>

<strong>Editing the two lines</strong>

https://github.com/user-attachments/assets/54098526-7bec-473c-be10-b04529da2a07

</details>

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

### Two-person interview

Compare the three English versions at 00:21. In the middle clip, listen for “I said later. I’d still pick him.”

<table>
<tr>
<td colspan="3" align="center"><strong>Original · Mandarin</strong>

https://github.com/user-attachments/assets/5acfcb7d-564c-473a-862a-356a77b8d7a0

</td>
</tr>
<tr>
<th width="33.33%">Automatic</th>
<th width="33.33%">After review</th>
<th width="33.33%">Lip sync only</th>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/06482b94-99ce-410f-9efb-3c6b877ab674

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/978a01b9-9411-4268-80be-41c4d3fa4dac

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/7538749f-c6af-4ce7-a64e-53ddfab7419e

</td>
</tr>
</table>

### Interview close-up

An hour on the phone and they’re still folding the same towel. Listen for the pause before the punchline in each local dub.

<table>
<tr>
<td></td>
<td align="center"><strong>Original · English</strong>

https://github.com/user-attachments/assets/290246f4-c5bc-4c27-8c6e-f823a9ab8772

</td>
<td></td>
</tr>
<tr>
<th width="33.33%">Chinese</th>
<th width="33.33%">Japanese</th>
<th width="33.33%">Spanish</th>
</tr>
<tr>
<td valign="top" align="center">

https://github.com/user-attachments/assets/385a613a-f89b-48b3-89c3-04e23c75117e

</td>
<td valign="top" align="center">

https://github.com/user-attachments/assets/4d31112f-d7fa-4782-940d-8d6709e6efb1

</td>
<td valign="top" align="center">

https://github.com/user-attachments/assets/f1c2f492-832b-43a2-a5a2-7d641a570b76

</td>
</tr>
</table>

<details>
<summary>Lip sync with an existing dub</summary>

<table>
<tr>
<td width="50%" valign="top" align="center"><strong>Short drama · Spanish mix, local lip sync</strong>

https://github.com/user-attachments/assets/1b4403b3-8679-4e14-8fdc-ac22ca7e449e

</td>
<td width="50%" valign="top" align="center"><strong>Animated drama · Local dub, cloud lip sync</strong>

https://github.com/user-attachments/assets/4c72226e-00f9-4ba7-bc07-d963b8bff9db

</td>
</tr>
</table>

</details>

[More clips and downloads](docs/demos/README.md) · [Run notes](docs/verification.md)

<a id="quick-start"></a>

<a id="features"></a>

## Quick start

[Start the local service](docs/installation.md#native) and open the [workbench](http://127.0.0.1:18320/). Upload a video, choose a target language and click **开始翻译** (Start translation).

To use the command line, open a second terminal in the repository root. Both examples below run locally without an API key.

**Dub the animated scene from Mandarin into English**

```bash
./lightdubber translate examples/dialogue.mp4 --to en
```

The English dub is saved as `examples/dialogue.en.mp4`. The transcript, translation and any available SRT subtitles go in the same directory.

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

- **Dub in the cloud, sync lips locally.** Use `--dub seed --lipsync local` for Seed Audio. For hosted LightDubber, replace `--dub seed` with `--dub lightdubber-api`.
- **Dub locally, sync lips in the cloud.** Use `--dub local --lipsync api` to send the original video, finished mix and timed dialogue to TBDub.

<a id="usage"></a>

## Why LightDubber?

- **Keep each character’s voice.** LightDubber identifies each speaker and mixes the new dialogue with the original music and ambience. Seed Audio can also preserve the timing of pauses and interruptions.
- **Follow the speaker across cuts.** LightDubber syncs the lips of the person speaking on screen. If the speaker is off camera, obscured or hard to identify, it may leave the shot unchanged and replace only the dialogue.
- **Keep names consistent across episodes.** Give Seed Audio one [glossary](docs/dubbing-api.md#review) for the whole season, including character names, places and terms specific to the series.
- **Edit the dub line by line.** Revise the translation and preview the voices in the [local editor](docs/installation.md#studio). If you’ve already approved the script, give Seed Audio an SRT file in the target language.
- **Use a dub you already have.** [TBDub](docs/dubbing-api.md#mix) can sync lips using the original video with its audio intact and your finished mix. You don’t need subtitles or another translation pass.

<a id="pipeline"></a>
<a id="language-support"></a>

### Deployment options and languages

You can run dubbing and lip sync on the same machine or split the work between your GPU and the cloud. The dubbing model determines which languages are available.

| Setup | Dubbing | Lip sync | Languages and regional variants | API fees |
| --- | --- | --- | --- | --- |
| [Local](docs/installation.md) | Local | Local | [10 languages](runtime/languages.py) | None |
| [Hybrid](docs/dubbing-api.md#hybrid) | Cloud | Local | Seed Audio (30)<br>[LightDubber (83)](configs/fish_target_languages.json) | Translation and dubbing only |
| [Hybrid](docs/dubbing-api.md#hybrid) | Local | Cloud (TBDub) | 10 languages | Lip sync only |
| [Cloud](docs/dubbing-api.md#cloud) | Cloud | Cloud (TBDub) | Seed Audio (30)<br>[LightDubber (83)](configs/fish_target_languages.json) | Platform rates |

With a fully local setup, your footage stays on your machine. Without a GPU, you can upload your video to [LightX2V Studio](https://x2v.light-ai.top/) or submit the entire job in [one API request](docs/dubbing-api.md#cloud).

<a id="performance"></a>

### Local inference performance

We dubbed this [25-second animated scene](examples/dialogue.mp4) from Mandarin to English on a single H200, one job at a time. Times include translation, dubbing and lip sync.

| Mode | Lip sync precision | Peak GPU memory | End-to-end time |
| --- | --- | ---: | ---: |
| Regular | BF16 | 79.38 GiB | 186.6 s |
| Low VRAM | BF16 | 19.43 GiB | 304.8 s |
| Low VRAM | FP8 (first conversion) | 19.43 GiB | 362.8 s |
| Low VRAM | FP8 (cached weights) | **19.40 GiB** | 308.8 s |

The first FP8 run also included a second pass to shorten and re-record one line. [Full benchmark results](docs/verification.md#low-vram)

On a 24 GB card such as the RTX 4090, try [low VRAM mode](docs/installation.md#low-vram). It uses FP8 for lip sync by default.

## Docs

[Setup and troubleshooting](docs/installation.md) · [Edit dialogue](docs/installation.md#studio) · [API and quotes](docs/dubbing-api.md) · [Pipeline](docs/assets/lightdubber-pipeline-v2.png) · [Services and code](docs/services.md) · [Benchmarks](docs/verification.md)

<a id="rights-and-credits"></a>

## Acknowledgments

Thanks to [LightX2V](https://github.com/ModelTC/LightX2V), [vLLM](https://github.com/vllm-project/vllm), [LightLLM](https://github.com/ModelTC/LightLLM) and the upstream projects listed in [SOURCES.json](SOURCES.json).

## 📄 License

LightDubber has no project-wide license at this time. Third-party code and model weights have their own terms. See the [licenses and notices](licenses/) for individual components.

- **Model weights.** The default setup downloads [InsightFace’s `buffalo_l` weights](https://github.com/deepinsight/insightface/tree/master/model_zoo), which are available for non-commercial research only. For commercial use, obtain a separate license or replace the weights.
- **Redistribution.** The [LoCoNet version included here](licenses/upstream/loconet/LOCAL_CHANGES.md) came without a repository-wide license. Check the file notices and confirm redistribution rights with the authors before sharing that code.

Make sure you have permission to use the footage, voices and likenesses in your videos.
