# Video translation and lip sync with the LightX2V API

[Home](../README.md) · [简体中文](dubbing-api.zh-CN.md) · [Local setup](installation.md)

The examples use the [25-second demo clip](../examples/dialogue.mp4). Run the commands from the repository root. To keep everything on your machine, follow the [local setup guide](installation.md#native). You won’t need an API key.

| What you need | How to run it | Local GPU |
| --- | --- | --- |
| A finished video without a local GPU | [Run dubbing and lip sync in the cloud](#cloud) | No |
| One step in the cloud | [Dub in the cloud and sync locally, or dub locally and sync in the cloud](#hybrid) | Yes, for the local step |
| Lip sync for an existing mix | [Use your own soundtrack](#mix) | Only for local lip sync |
| Consistent names or a chance to review the script | [Apply a glossary and listen before rendering](#review) | None for this example |

[Resume a download](#resume) · [LightX2V web app](https://x2v.light-ai.top/)

<a id="workbench"></a>

## Connect the API in the workbench

Click **本地翻配 · 本地口型** below the video. Here we’ve selected Seed Audio 1.5 for dubbing and kept lip sync on the local GPU. Enter your [LightX2V API key](https://x2v.light-ai.top/api-keys) and click **验证并连接** (Verify and connect).

<img src="assets/workbench-settings.png" width="420" alt="Seed Audio 1.5 for cloud dubbing and local lip sync" />

Before submitting, check which files will be uploaded and how many credits the job is likely to cost. The 20 credits shown below are a test value. Check the estimate for your own clip, or click **取消** (Cancel) to change the settings.

<img src="assets/workbench-quote.png" width="420" alt="Example confirmation dialog showing a test estimate and the option to cancel" />

If the price goes up before submission or a retry, the workbench pauses and shows both estimates. Click **查看新报价** (View new estimate) to review the cost. The workbench waits for your confirmation before it submits or retries the job.

[See what each setup uploads](installation.md#cloud) · [Compare editing options by model](workbench.md#settings)

<a id="cloud"></a>

## Run the entire job in the cloud

You’ll need Python 3, `ffprobe` and a LightX2V API key. Check that `ffprobe -version` works, then run the following in Bash. You can skip CUDA, model downloads and the local service.

```bash
read -rs -p 'LightX2V API key: ' LIGHTX2V_API_KEY
export LIGHTX2V_API_KEY
echo
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync api \
  --include audio subtitles.srt subtitles.jsonl --output outputs/hosted.mp4 --quote
```

- **Check the price.** `--quote` sends the dimensions, duration and job settings, including any script, timed dialogue or glossary you supply. It doesn’t upload media or create a job.
- **Submit the job.** Once you’ve checked the price and have permission to upload the material, replace `--quote` with `--yes`. One job covers translation, dubbing and lip sync.
- **Find the results.** The CLI saves `outputs/hosted.mp4` alongside a WAV mix with background sound, English subtitles in SRT and JSONL, and a lip sync report.

**Common options**

- **Dubbing model.** Choose `--dub seed` for Seed Audio 1.5 or `--dub lightdubber-api` for LightDubber Pro. Request a quote to check availability, languages and output formats.
- **API endpoint.** Set `LIGHTX2V_API_URL` or pass `--api-url` to change the default. Use the HTTPS origin without `/api/v1` and only send your key to a service you trust. HTTP works on loopback addresses for local testing.
- **Audio output.** Use `--lipsync off` or `--no-sync-lips` to replace the soundtrack and keep the picture intact. For a WAV file alone, also pass `--output-type audio`.
- **Line-by-line dubbing.** [The local service’s `--backend api` option](installation.md#api) calls translation and speech services for each line and runs the video pipeline on your GPU. You can skip this option for the cloud job above.

[Watch the English dub](demos/cake.seed-api.en.mp4)

<a id="hybrid"></a>

## Run one step in the cloud

Set `LIGHTX2V_API_KEY` as shown above and [start the local service](installation.md#native). Both options use the original video for lip sync. Check the quote for the command you choose, then replace `--quote` with `--yes`.

- **Cloud dubbing, local lip sync.** `--dub seed` sends the video to Seed Audio and leaves lip sync on your GPU. For LightDubber Pro, use `--dub lightdubber-api` instead.
- **Local dubbing, cloud lip sync.** `--dub local --lipsync api` generates the dub locally, then sends the video, mix and timed lines to TBDub.

```bash
# Upload the original video. Match faces locally to the returned mix and cues.
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync local \
  --output outputs/seed-local.mp4 --quote

# Generate the dub locally. Send the original video, full mix and timed lines to TBDub.
./lightdubber translate examples/dialogue.mp4 --to en --dub local --lipsync api \
  --output outputs/local-api.en.mp4 --quote
```

For cloud lip sync, the first estimate uses the video duration. The CLI requests a new quote once it knows the length of the local mix.

**Use a separate output and receipt for each language.** Leave out `--output` to add the language code automatically. When you send a local dub for cloud lip sync, the CLI stops if the receipt names another language or has no language field. Keep the receipt and check the original job before starting another.

The [Seed Audio dub with local lip sync](demos/cake.seed-local.en.mp4) used `--dubbing-config glossary.json` with [this glossary](#review). The second command produced the [local dub with cloud lip sync](demos/cake.local-api.en.mp4).

<a id="mix"></a>

## Sync lips to an existing soundtrack

Save the final mix as `mix.wav`, including dialogue, music and ambience. Make sure it starts at the same point as the video. Check the quote, then replace `--quote` with `--yes` to upload both files. This step skips translation and voice synthesis.

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio mix.wav --lipsync api \
  --output outputs/synced.mp4 --quote
```

- **Run locally.** Remove `--lipsync api --quote` to use the local service.
- **Supply timestamps.** Add `--subtitles cues.srt` or `--subtitles cues.jsonl`. Each JSONL line describes one cue in seconds from the start of the mix, for example `{"start":4.0,"end":5.6,"text":"That cake was incredible."}`.

**Without subtitles**, keep the original dialogue in the video. LightDubber compares the two recordings to identify the speaker in each shot. The shorter input determines the length of the output.

Open `synced.lipsync.json` to see which shots changed. The `rendered` list covers lip-synced intervals. In `audio_only` intervals, the picture stays the same. If several people share a shot, timestamps alone can’t tell you who’s speaking. Use a copy with the original audio.

Both the [animated drama](demos/cake.lipsync.en.mp4) and the [interview](demos/interview.lipsync.en.mp4) used the original audio without a subtitle file.

<a id="review"></a>

## Review a dub and keep names consistent

At 00:17 in the demo, Seed Audio translates 之夏 as “Zhixia.” To use “Summer” in cue 6 and throughout the series, save the glossary below as `glossary.json` and reuse it for each episode.

```json
{
  "glossaries": [
    {"source": "草莓蛋糕", "target": "strawberry cake"},
    {"source": "之夏", "target": "Summer"}
  ],
  "dialogue_enhancement": "medium",
  "loudness_mode": "adaptive"
}
```

```bash
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --output-type audio \
  --dubbing-config glossary.json --include subtitles.srt subtitles.jsonl subtitles_source.srt subtitles_source.jsonl \
  --output outputs/draft.wav --quote
```

Replace `--quote` with `--yes` to generate the mix. Listen to `outputs/draft.wav` and compare the source subtitles in `outputs/draft.source.srt` with the translation in `outputs/draft.srt`.

**Use the current dub.** Reuse the mix and subtitles for lip sync.

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio outputs/draft.wav \
  --subtitles outputs/draft.jsonl --lipsync api --output outputs/approved.mp4 --quote
```

**Revise the script.** Save the edited translation as `outputs/reviewed.srt` in UTF-8. Number the cues in order and keep them within the video. Cues must be 15 seconds or shorter and must not overlap. Dubbing the revised script starts a new paid job. Choose a new output path.

```bash
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync api \
  --custom-subtitle outputs/reviewed.srt --include audio subtitles.srt subtitles.jsonl \
  --output outputs/revised.mp4 --quote
```

The new dub follows the wording and timing in your SRT. Leave out the glossary and requests for source subtitles.

In `revised.lipsync.json`, `rendered` lists the intervals with new mouth movements. The `audio_only` entries explain why other intervals kept the original picture. If no interval was rendered, the CLI returns an error and keeps the video and report for inspection.

[Watch the revised dub](demos/cake.seed-script.en.mp4). We rewrote cues 1 and 4. The returned English SRT matched the submitted script byte for byte.

<a id="resume"></a>

## Resume a download or recover a job

**Keep the task receipt** so you can resume downloads. Before uploading, the CLI saves it next to your output, for example `outputs/hosted.task.json`. Git ignores `*.task.json` by default. If you choose a different path with `--receipt`, keep that file out of commits and shared folders too.

If a link expires or a download stalls, the CLI requests fresh links for the same task once. If the transfer still fails, repeat the command with the same inputs and output path. You can omit `--yes`. The CLI checks file hashes and resumes from the saved ranges.

Partial downloads live in `$XDG_STATE_HOME/lightdubber/downloads` (default `~/.local/state/lightdubber/downloads`). The CLI clears each entry once the download finishes. You can delete the cached ranges if you abandon a download.

- **Missing confirmation.** The CLI uses the receipt key to look up the original job. If it can’t find the job, check your account before submitting again.
- **Failed job.** Check the task status and original charge before adding `--retry-failed --yes`. Retrying a failed task can incur another charge, even with the original task ID. Use a new output name for new inputs or a fresh dub.
- **Lost connection during a retry.** Run the same command with the original receipt and output path, leaving out `--retry-failed` and `--yes`. The workbench also checks the original job first. If the receipt is missing or damaged, check the job and its charges on the platform.
- **Cancellation.** Run `./lightdubber cancel outputs/hosted.task.json` to cancel a queued or running cloud job. If you use a custom service, keep the original API address.
