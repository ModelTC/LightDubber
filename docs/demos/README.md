# Dubs and original clips

[Home](../../README.md) · [简体中文](README.zh-CN.md) · [Installation](../installation.md) · [Runtime, memory and limitations](../verification.md)

The posters link to full clips with sound. Download an MP4 if your viewer does not show playback controls. For a first run use the [Mandarin source](../../examples/dialogue.mp4).

The [20-second comparison](cake.compare.mp4) plays the last two lines of *Strawberry Cake* four times, five seconds each. Hear the [Mandarin original](../../examples/dialogue.mp4), the [local draft](cake.en.mp4) and [reviewed dub](cake.edit.en.mp4) from the same project, then [Seed Audio with hosted TBDub lip sync](cake.seed-api.en.mp4). The first English subtitle track translates the Mandarin. The others transcribe each dub.

<a id="routes"></a>

## Strawberry Cake · Four English dubs of one scene

[![Play the local dub](cake.en.jpg)](cake.local.en.mp4)

[Mandarin original, 25 seconds](../../examples/dialogue.mp4) · [Commands](../../README.md#features) · [Run notes](../verification.md#routes)

| Play the video | Translation and dubbing | Lip sync |
| --- | --- | --- |
| [All local](cake.local.en.mp4) | Local | Local |
| [Hosted dubbing only](cake.seed-local.en.mp4) | Seed Audio with a name glossary | Local |
| [Hosted lip sync only](cake.local-api.en.mp4) | Local | Hosted TBDub |
| [All hosted](cake.seed-api.en.mp4) | Seed Audio | Hosted TBDub |

Each run started from the same original video and generated its own dub. At **00:17**, the fully hosted run uses Zhixia for 之夏. The second run uses Summer from a [glossary](../dubbing-api.md#review). At **00:20**, listen for the interruption and watch whose lips move as the speaker changes.

<a id="review"></a>

### Editing two lines

[Local draft](cake.en.mp4) · [After review](cake.edit.en.mp4) · [Screen recording](studio.mp4)

| Mandarin | Local draft | After review |
| --- | --- | --- |
| 哦，原来是给…… | Oh, so it's for you. | Oh, so it was for... |
| 你很闲？ | You're so free. | Got nothing better to do? |

These two clips come from a separate project in the local editor. We revised two lines, reran voice synthesis, auditioned the comeback and exported the scene. All eight lines were voiced again. The recording skips the wait.

The [Seed Audio script demo](cake.seed-script.en.mp4) uses a [revised English SRT](../dubbing-api.md#review). Listen for “That cake was incredible.” at **00:04** and “I'm saving it for you.” at **00:10**. We deliberately changed the story to check whether the dub followed the script.

<a id="soundtrack"></a>

### Lip sync with an approved mix

For both clips, we supplied the original video with dialogue and a time-aligned English mix, without subtitles. [Commands](../dubbing-api.md#mix) · [Lip sync coverage](../verification.md#soundtrack)

| Original | Hosted TBDub | What to watch |
| --- | --- | --- |
| [Drama](../../examples/dialogue.mp4) | [English dub](cake.lipsync.en.mp4) | The red-haired speaker on the right at **00:13**, then the dark-haired speaker on the left at **00:23**. |
| [Interview](interview.zh.mp4) | [English dub](interview.lipsync.en.mp4) | The change of speaker across the cut at **00:17**. |

You can also [supply timed lines](../services.md#soundtrack). This [local lip sync demo](cake.mix.en.mp4) uses a separate Seed Audio 1.5 mix with [eight hand-timed lines](../../examples/dialogue.en.jsonl).

## Follow the speaker across a cut

| Dry cleaner · English → Spanish | Interview · Mandarin → English |
| --- | --- |
| [![A customer at the counter](counter.es.jpg)](counter.es.mp4) | [![Two speakers in an interview](interview.en.jpg)](interview.en.mp4) |
| [English](counter.en.mp4) · [Local Spanish](counter.es.mp4) · [Existing Spanish mix](counter.mix.es.mp4) | [Mandarin](interview.zh.mp4) · [Automatic English dub](interview.en.mp4) · [Studio revision](interview.edit.en.mp4) |
| **00:07–00:12** The customer realizes someone is wearing the skirt she just tugged on. Follow the voice through the reaction shot. | **00:05–00:09** Watch the handoff between speakers. At **00:21**, listen for the laugh after the guest says she would still pick him. |

[Watch the interview edit](interview-studio.mp4). We searched for “又没说换人” in the speech output, changed the line to “I said later. I'd still pick him.” and listened before exporting. The recording skips processing waits. The automatic example came from the regular workbench. Studio starts a separate project from the source, so wording and voices may vary.

In both Spanish versions, two lines kept the original picture throughout. Check who is visible at each cut. You can review speaker assignments in Studio.

## One podcast in two languages

[Original English](podcast.en.mp4) · [Mandarin](podcast.zh.mp4) · [Japanese](podcast.ja.mp4)

<a href="podcast.zh.mp4"><img src="podcast.zh.jpg" width="176" alt="A story about folding towels" /></a>

Eleven seconds, one breath. Listen for the pause before the punchline about folding the same towel. Compare mouth corners and jaw movement across languages.

## Close-ups, gestures and small faces

| Source | Local dub | Where to look |
| --- | --- | --- |
| [Late-night radio · Korean](radio.ko.mp4) | <a href="radio.en.mp4"><img src="radio.en.jpg" width="88" alt="Radio" /></a><br> [English](radio.en.mp4) | **00:08** The pause before the last line. Check the hairline against the dark backdrop. |
| [Email joke · English](email.en.mp4) | <a href="email.fr.mp4"><img src="email.fr.jpg" width="88" alt="Podcast" /></a><br> [French](email.fr.mp4) | **00:04** Three exclamation marks. Watch the teeth and mouth corners. |
| [Serum review · Mandarin](review.zh.mp4) | <a href="review.en.mp4"><img src="review.en.jpg" width="88" alt="Product" /></a><br> [English](review.en.mp4) | **00:06–00:12** The presenter lifts the bottle and moves a hand near her face. |
| [Color lesson · Mandarin](lesson.zh.mp4) | <a href="lesson.es.mp4"><img src="lesson.es.jpg" width="156" alt="Lesson" /></a><br> [Spanish](lesson.es.mp4) | **00:10** Follow the 60/30/10 rule from a wider shot. |
| [Stage talk · Mandarin](stage.zh.mp4) | <a href="stage.en.mp4"><img src="stage.en.jpg" width="156" alt="Stage" /></a><br> [English](stage.en.mp4) | **00:06** Listen for the pause. This one required [disabling turn merging](../services.md#separate). |

## How these clips were made

The earlier local samples use Qwen3.5-9B, Qwen3-TTS 1.7B and LightX2V running TBDub Student in BF16 at 512 pixels. For the two existing mixes, we took the dubbed audio alone, timed the lines by hand and rendered the picture again from the original. These earlier examples used a different setup from the latest [standalone tests without cues](../verification.md#routes).

These are compressed previews. Landscape videos are 540 or 720 pixels high, portrait clips 960 pixels high. Source encodes and generation runs can differ. See [verification notes](../verification.md) for settings and timings.

**Earlier demo** [Chinese source](https://github.com/user-attachments/assets/83d17d3e-f1da-455e-b217-6ded433ff221) · [English version](https://github.com/user-attachments/assets/ffc9e8b9-be30-41cf-aec9-19c4e5c4f54e). These two links are from the earlier README and were outside this test.
