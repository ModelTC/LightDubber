<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="640" alt="LightDubber" />
  </picture>
</p>

<h3 align="center">One command for multilingual video dubbing</h3>
<p align="center">
  Dub a short drama for a new market, translate a video for your channel or localize a product demo in the presenter’s own voice.<br>
  LightDubber tracks each speaker across shots, clones their voice and syncs their lips to the translated dialogue.<br>
  Run everything locally on a single GPU, or use cloud APIs for the steps you choose.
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
  <a href="#quick-start"><img src="https://img.shields.io/badge/Python-3.11-234c41?style=flat-square" alt="Python 3.11" /></a>
  <a href="#pipeline"><img src="https://img.shields.io/badge/Cloud-80%2B_languages-477866?style=flat-square" alt="80+ languages in the cloud" /></a>
  <a href="https://github.com/ModelTC/LightX2V"><img src="https://img.shields.io/badge/Lip--sync-TBDub-234c41?style=flat-square" alt="TBDub lip sync on LightX2V" /></a>
</p>

## LightDubber

LightDubber is a framework for translating and dubbing video. It’s built for short dramas, animated series and interviews where the camera cuts between speakers, sometimes in the middle of a line.

LightDubber separates dialogue from background sound, identifies each speaker and tracks them across shots. It clones each speaker’s voice, fits the translated lines to the original timing and syncs the lips of the person speaking on screen. The original music and ambient sound stay in the mix.

You can revise the translation and adjust the dub in the local editor. If you already have a dubbed audio track, import it and run lip sync on its own.

**You can dub videos into 10 languages entirely on your own GPU.** No API key or fees are required. In our [low VRAM test](docs/verification.md#low-vram), memory use peaked at 19.4 GiB on a single H200.

If GPU memory is tight or you want a more natural delivery, you can use the [LightX2V API](https://x2v.light-ai.top/) for just one step. Use Seed Audio to translate and dub the dialogue, or run TBDub in the cloud for lip sync.

You can also dub a video from start to finish in [LightX2V Studio](https://x2v.light-ai.top/) without installing anything.

## Install

Paste this into Claude Code or Codex.

```text
Install https://github.com/ModelTC/LightDubber/tree/codex/local-quickstart
Follow docs/installation.md. Check disk space and pick an idle GPU.
Start in local low VRAM mode and dub examples/dialogue.mp4 into English.
Check the video, audio and lip sync report. Tell me where to find the result.
```

Prefer to install it yourself? Follow the [Linux](docs/installation.md#native) or [Docker](docs/installation.md#local) guide. Allow 150 GB of disk space.

<a id="demo"></a>

## Demos

Turn the sound on. Each original is followed by three dubs of the same clip.

### Short drama

“I’m still in it.” “Sorry, I thought you were a mannequin.” All three dubs ran locally. We edited the Chinese and Japanese scripts and kept the first Spanish draft.

<table>
<tr>
<td colspan="3" align="center"><strong>Original · English</strong>

https://github.com/user-attachments/assets/d04410ef-e258-4b54-98ce-1e9731fadbf1

</td>
</tr>
<tr>
<th width="33.33%">Chinese</th>
<th width="33.33%">Japanese</th>
<th width="33.33%">Spanish</th>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/654457b1-0ff0-434a-a960-0b2dd5a685a7

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/e51d0ee0-cf62-4815-938e-96cf9899d7e7

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/8eb506ae-ff53-4e9a-8fce-2f2bfe4e11ac

</td>
</tr>
</table>

### Animated drama

Zhixia or Summer? Listen at 00:17. The hybrid dub uses Seed Audio with a glossary and local lip sync. You’ll hear Summer there and Zhixia in the cloud dub.

<table>
<tr>
<td colspan="3" align="center"><strong>Original · Mandarin</strong>

https://github.com/user-attachments/assets/17e71e07-6426-4ad2-b871-9e96d80a347d

</td>
</tr>
<tr>
<th width="33.33%">Local</th>
<th width="33.33%">Hybrid · Seed Audio</th>
<th width="33.33%">Cloud · Seed Audio</th>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/beb65637-3ba4-4eb7-9850-516bd8a9ea89

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/fbf9323f-c663-4f38-a6d1-9ed7baa5ba35

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/12e8a7b8-aaf9-4b64-a21d-c78ff0f70ae1

</td>
</tr>
</table>

<details>
<summary>20 seconds · Four takes on the same comeback</summary>

Original, local draft, revised dub and Seed Audio. Five seconds each.

https://github.com/user-attachments/assets/f5bc3344-d5bc-4c07-b66a-ca0cc51aed6f

We changed two lines in the [local editor](docs/installation.md#studio). One speaker trails off at “Oh, so it was for…” and the other cuts in with “Got nothing better to do?” instead of “You’re so free.”

<table>
<tr>
<td width="50%" valign="top" align="center"><strong>Local draft</strong>

https://github.com/user-attachments/assets/021f06e2-1962-45e0-b701-f1b7932f0afb

</td>
<td width="50%" valign="top" align="center"><strong>After review</strong>

https://github.com/user-attachments/assets/fc11ee50-3f10-49b9-95b6-aaa164e6fb21

</td>
</tr>
</table>

<strong>Editing the two lines</strong>

https://github.com/user-attachments/assets/52b78868-9fb2-498f-bad7-a7ee33ea31ae

</details>

### Two-person interview

Compare the three English versions at 00:21. In the middle clip, listen for “I said later. I’d still pick him.”

<table>
<tr>
<td colspan="3" align="center"><strong>Original · Mandarin</strong>

https://github.com/user-attachments/assets/edf584a1-b95f-4923-be34-a0541f3c20f9

</td>
</tr>
<tr>
<th width="33.33%">Automatic</th>
<th width="33.33%">After review</th>
<th width="33.33%">Lip sync only</th>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/991a29c4-688b-43b5-ad36-50c98116075a

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/abc30d2a-a117-4069-8af4-c1fadd20174d

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/14e38e1a-3804-4a23-b877-4a9ae4263c6d

</td>
</tr>
</table>

### Interview close-up

An hour on the phone and they’re still folding the same towel. Listen for the pause before the punchline in each local dub.

<table>
<tr>
<td></td>
<td align="center"><strong>Original · English</strong>

https://github.com/user-attachments/assets/cd2f6c11-208c-4ce6-b677-92ba3bc9d84e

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

https://github.com/user-attachments/assets/8d6241f1-33c8-4452-b8ce-2f2142ab46ae

</td>
<td valign="top" align="center">

https://github.com/user-attachments/assets/52889e26-05a8-4a0f-8e13-2c10779f57d0

</td>
<td valign="top" align="center">

https://github.com/user-attachments/assets/221ba0c5-c9b5-4041-a3c0-5cc47a636536

</td>
</tr>
</table>

<details>
<summary>Lip sync with an existing dub</summary>

<table>
<tr>
<td width="50%" valign="top" align="center"><strong>Short drama · Spanish mix, local lip sync</strong>

https://github.com/user-attachments/assets/846de5fd-54b9-4ebb-90d7-62136d5abd70

</td>
<td width="50%" valign="top" align="center"><strong>Animated drama · Local dub, cloud lip sync</strong>

https://github.com/user-attachments/assets/ccce295b-de07-4bab-b673-823b6f928edf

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
- **Run on one GPU.** Peak memory use was as low as [**19.4 GiB**](docs/verification.md#low-vram) when we dubbed the 25-second animated scene on one H200. On a 24 GB card such as the RTX 4090, try [low VRAM mode](docs/installation.md#low-vram).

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
