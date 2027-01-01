# Video dubbing demos

[Home](../../README.md) · [简体中文](README.zh-CN.md) · [Installation](../installation.md) · [Runtime, memory and limitations](../verification.md)

[Two-person interview](#two-person-interview) · [Interview close-up](#interview-close-up) · [Script review](#review) · [Lip sync only](#lip-sync)

Unmute the videos to compare the dubs. Use the links below each set to download the clips.

<a id="two-person-interview"></a>

## Two-person interview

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

[Original](interview.zh.mp4) · [Automatic dub](interview.en.mp4) · [Edited dub](interview.edit.en.mp4) · [Lip sync only](interview.lipsync.en.mp4)

Watch the speakers trade lines across cuts at **00:05–00:09**. At **00:21**, the edited line is “I said later. I’d still pick him.”

We used separate projects for the automatic and edited dubs, so other lines and voices may differ too.

<a id="interview-close-up"></a>

## Interview close-up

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

[Original English](podcast.en.mp4) · [Mandarin](podcast.zh.mp4) · [Japanese](podcast.ja.mp4)

<a id="review"></a>

## Script review · Animated drama

The [20-second comparison](cake.compare.mp4) plays the same two lines four times, five seconds per version. You’ll hear the [Mandarin original](../../examples/dialogue.mp4), the [local draft](cake.en.mp4) and [edited dub](cake.edit.en.mp4) from the same project, then [Seed Audio with cloud lip sync from TBDub](cake.seed-api.en.mp4). The first set of English subtitles translates the Mandarin. The rest follow the words you hear in each dub.

https://github.com/user-attachments/assets/ecda0ef5-c3ed-4f9b-850c-1255faa4eafa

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

[Local draft](cake.en.mp4) · [After review](cake.edit.en.mp4)

| Mandarin | Local draft | After review |
| --- | --- | --- |
| 哦，原来是给…… | Oh, so it's for you. | Oh, so it was for... |
| 你很闲？ | You're so free. | Got nothing better to do? |

The two clips above came from one project. Only the last two lines were edited. The recording below shows the same scene in the workbench. In [later tests](../verification.md#dialogue), the automatic dub kept the interruption. Turn on sound to compare the Mandarin reply with both English takes.

[![Revising the last two lines and redubbing them together](../assets/workbench.webp)](workbench.mp4?raw=true)

[Watch the 29-second walkthrough with sound](workbench.mp4?raw=true) · [Follow along](../workbench.md#review)

For the [Seed Audio script demo](cake.seed-script.en.mp4), we changed two lines in the [English SRT](../dubbing-api.md#review) to check how closely the dub follows the script. Listen for “That cake was incredible.” at **00:04** and “I'm saving it for you.” at **00:10**.

<a id="lip-sync"></a>

## Lip sync with an existing dub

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

[Short drama · Spanish mix](counter.mix.es.mp4) · [Animated drama · Local English dub](cake.local-api.en.mp4) · [Commands](../dubbing-api.md#mix)

<a id="soundtrack"></a>

### Lip sync without subtitles

The two clips below use the original video with dialogue and a time-aligned English mix. We supplied no subtitles. [Commands](../dubbing-api.md#mix) · [Lip sync coverage](../verification.md#soundtrack)

| Original | Hosted TBDub | What to watch |
| --- | --- | --- |
| [Animated drama](../../examples/dialogue.mp4) | [English dub](cake.lipsync.en.mp4) | The red-haired character on the right speaks at **00:13**. The dark-haired character on the left speaks at **00:23**. |
| [Two-person interview](interview.zh.mp4) | [English dub](interview.lipsync.en.mp4) | The speaker changes as the camera cuts at **00:17**. |

You can also [include timestamps](../services.md#soundtrack). This [local lip sync example](cake.mix.en.mp4) uses a separate Seed Audio 1.5 mix with [eight hand-timed lines](../../examples/dialogue.en.jsonl).

<a id="routes"></a>

## Animated drama · Mandarin → English

[![Play the local dub](cake.en.jpg)](cake.local.en.mp4)

[Mandarin original, 25 seconds](../../examples/dialogue.mp4) · [Commands](../../README.md#features) · [Run notes](../verification.md#routes)

| Play the video | Translation and dubbing | Lip sync |
| --- | --- | --- |
| [All local](cake.local.en.mp4) | Local | Local |
| [Cloud dubbing, local lip sync](cake.seed-local.en.mp4) | Seed Audio with a name glossary | Local |
| [Local dubbing, cloud lip sync](cake.local-api.en.mp4) | Local | Hosted TBDub |
| [All hosted](cake.seed-api.en.mp4) | Seed Audio | Hosted TBDub |

Each version starts with the same video and generates a fresh dub.

- **00:17 · Character names.** The all-cloud version uses “Zhixia” for 之夏. The Seed Audio version with local lip sync uses “Summer” from a [glossary](../dubbing-api.md#review).
- **00:20 · An interruption.** Compare where the first speaker breaks off and when the other character’s lips start moving.

## Short drama · English → Spanish

[English original](counter.en.mp4) · [Local Spanish dub](counter.es.mp4) · [Existing Spanish mix](counter.mix.es.mp4)

At **00:07–00:12**, the customer realizes someone is wearing the skirt she just tugged on. Follow her voice through the reaction shot. Both Spanish versions have two lines where the audio changed and the picture stayed the same.

## Close-ups, hand gestures and wide shots

| Source | Local dub | Where to look |
| --- | --- | --- |
| [Late-night radio · Korean](radio.ko.mp4) | <a href="radio.en.mp4"><img src="radio.en.jpg" width="88" alt="Radio" /></a><br> [English](radio.en.mp4) | **00:08** The pause before the last line. Check the hairline against the dark backdrop. |
| [Podcast · English](email.en.mp4) | <a href="email.fr.mp4"><img src="email.fr.jpg" width="88" alt="Podcast" /></a><br> [French](email.fr.mp4) | **00:04** Three exclamation marks. Watch the teeth and mouth corners. |
| [Product review · Mandarin](review.zh.mp4) | <a href="review.en.mp4"><img src="review.en.jpg" width="88" alt="Product" /></a><br> [English](review.en.mp4) | **00:06–00:12** The presenter lifts the bottle and moves a hand near her face. |
| [Video lesson · Mandarin](lesson.zh.mp4) | <a href="lesson.es.mp4"><img src="lesson.es.jpg" width="156" alt="Lesson" /></a><br> [Spanish](lesson.es.mp4) | **00:10** Follow the 60/30/10 rule from a wider shot. |
| [Stage talk · Mandarin](stage.zh.mp4) | <a href="stage.en.mp4"><img src="stage.en.jpg" width="156" alt="Stage" /></a><br> [English](stage.en.mp4) | **00:06** Listen for the pause. This one required [disabling turn merging](../services.md#separate). |

## How we made the demos

- **Local models.** The earlier clips used Qwen3.5-9B for translation, Qwen3-TTS 1.7B for speech and TBDub Student running in LightX2V at 512 pixels in BF16.
- **Existing mixes.** For two earlier demos, we kept the dubbed audio, timed each line by hand and ran lip sync on the original video. See the [latest tests without subtitles](../verification.md#routes) for results with automatic timing.

- **Preview resolution.** We compressed the videos for streaming. Landscape clips are 540 or 720 pixels high and portrait clips are 960 pixels high. Source encodes and settings vary. See the [test results](../verification.md) for details.

- **Earlier demo.** The [Mandarin original](https://github.com/user-attachments/assets/83d17d3e-f1da-455e-b217-6ded433ff221) and [English dub](https://github.com/user-attachments/assets/ffc9e8b9-be30-41cf-aec9-19c4e5c4f54e) from the original README weren’t part of this test.
