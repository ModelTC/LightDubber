# Video dubbing demos

[Home](../../README.md) · [简体中文](README.zh-CN.md) · [Installation](../installation.md) · [Runtime, memory and limitations](../verification.md)

Select a thumbnail to play the full clip with sound. If the player doesn’t appear, download the MP4. To try the first example yourself, start with the [25-second Mandarin clip](../../examples/dialogue.mp4).

The [20-second comparison](cake.compare.mp4) plays the same two lines four times, five seconds per version. You’ll hear the [Mandarin original](../../examples/dialogue.mp4), the [local draft](cake.en.mp4) and [edited dub](cake.edit.en.mp4) from the same project, then [Seed Audio with cloud lip sync from TBDub](cake.seed-api.en.mp4). The first set of English subtitles translates the Mandarin. The rest follow the words you hear in each dub.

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

<a id="review"></a>

### Before and after review

[Local draft](cake.en.mp4) · [After review](cake.edit.en.mp4) · [Screen recording](studio.mp4)

| Mandarin | Local draft | After review |
| --- | --- | --- |
| 哦，原来是给…… | Oh, so it's for you. | Oh, so it was for... |
| 你很闲？ | You're so free. | Got nothing better to do? |

We opened a separate project in the local editor and changed two lines. Rerunning voice synthesis generated all eight lines again. We listened to the second line before exporting the scene. The recording skips the wait.

For the [Seed Audio script demo](cake.seed-script.en.mp4), we changed two lines in the [English SRT](../dubbing-api.md#review) to check how closely the dub follows the script. Listen for “That cake was incredible.” at **00:04** and “I'm saving it for you.” at **00:10**.

<a id="soundtrack"></a>

### Lip sync with an existing mix

Both clips use the original video with dialogue and a time-aligned English mix. We supplied no subtitles. [Commands](../dubbing-api.md#mix) · [Lip sync coverage](../verification.md#soundtrack)

| Original | Hosted TBDub | What to watch |
| --- | --- | --- |
| [Animated drama](../../examples/dialogue.mp4) | [English dub](cake.lipsync.en.mp4) | The red-haired character on the right speaks at **00:13**. The dark-haired character on the left speaks at **00:23**. |
| [Two-person interview](interview.zh.mp4) | [English dub](interview.lipsync.en.mp4) | The speaker changes as the camera cuts at **00:17**. |

You can also [include timestamps](../services.md#soundtrack). This [local lip sync example](cake.mix.en.mp4) uses a separate Seed Audio 1.5 mix with [eight hand-timed lines](../../examples/dialogue.en.jsonl).

## Short drama and interview · Dialogue across cuts

| Short drama · English → Spanish | Two-person interview · Mandarin → English |
| --- | --- |
| [![A customer at the counter](counter.es.jpg)](counter.es.mp4) | [![Two speakers in an interview](interview.en.jpg)](interview.en.mp4) |
| [English](counter.en.mp4) · [Local Spanish](counter.es.mp4) · [Existing Spanish mix](counter.mix.es.mp4) | [Mandarin](interview.zh.mp4) · [Automatic English dub](interview.en.mp4) · [Studio revision](interview.edit.en.mp4) |
| **00:07–00:12** The customer realizes someone is wearing the skirt she just tugged on. Follow the voice through the reaction shot. | **00:05–00:09** Watch the handoff between speakers. At **00:21**, listen for the laugh after the guest says she would still pick him. |

- **Interview.** The automatic dub came from the local workbench. We opened a new Studio project with the original clip, found “又没说换人” and changed the line to “I said later. I'd still pick him.” [Watch the edit, playback and export](interview-studio.mp4). The recording skips processing time. The projects generate their own dialogue and voices, so both can vary.

- **Short drama.** Both Spanish versions have two lines where the audio changed and the picture stayed the same. If a face is obscured or the wrong speaker was selected, check the speaker assignments in Studio.

## Podcast · English → Mandarin and Japanese

[Original English](podcast.en.mp4) · [Mandarin](podcast.zh.mp4) · [Japanese](podcast.ja.mp4)

<a href="podcast.zh.mp4"><img src="podcast.zh.jpg" width="176" alt="A story about folding towels" /></a>

The original clip lasts about 11 seconds. Compare the pause before the punchline about folding the same towel, then watch how the speaker’s mouth and jaw move in each dub.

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
