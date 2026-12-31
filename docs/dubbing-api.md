# Video dubbing and lip sync with the LightX2V API

[Home](../README.md) · [简体中文](dubbing-api.zh-CN.md) · [Local setup](installation.md)

Run these examples from the repository root with the [25-second sample](../examples/dialogue.mp4). For a local-only run, follow [the native setup](installation.md#native). It needs no platform key.

| You have | Next step | Local GPU |
| --- | --- | --- |
| A video in Mandarin | [Get the finished English video](#cloud) | No |
| A local workbench | [Use Seed Audio for dubbing or TBDub for hosted lip sync](#hybrid) | Yes, for the local step |
| An approved mix | [Run lip sync alone](#mix) | Optional |
| Character names or reviewed dialogue | [Check the dub before rendering](#review) | No, with the commands below |

[Resume a download](#resume) · [LightX2V Studio](https://x2v.light-ai.top/)

<a id="cloud"></a>

## Submit dubbing and lip sync as one job

Check that `ffprobe -version` works. You need Python 3, ffprobe and a LightX2V API key. You can skip the local service, model downloads and CUDA. Run these commands in Bash from the repository root.

```bash
read -rs -p 'LightX2V API key: ' LIGHTX2V_API_KEY
export LIGHTX2V_API_KEY
echo
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync api \
  --include audio subtitles.srt subtitles.jsonl --output outputs/hosted.mp4 --quote
```

A quote creates no job and uploads no audio or video. It sends media dimensions, durations and task parameters, including any script, timed dialogue or glossary you supply. Check the estimate and your permission to upload the material. Replace `--quote` with `--yes` to submit. This example creates one dubbing job with lip sync. You get an MP4, the full WAV mix with background sound, English SRT and JSONL cues, and a lip sync report.

- Use `--dub seed` for Seed Audio or `--dub lightdubber-api` for hosted LightDubber. Check availability, languages and supported outputs with a quote.
- To use a different endpoint, set `LIGHTX2V_API_URL` or pass `--api-url`. Use the HTTPS origin without `/api/v1`. Only point the client at a service you trust with your key. Loopback HTTP also works for local testing.
- Both `--lipsync off` and `--no-sync-lips` keep the picture and replace the soundtrack. Use `--output-type audio` to get a WAV alone, with lip sync off.
- [Starting a local service with `--backend api`](installation.md#api) still runs the video pipeline on your GPU and calls translation and speech services line by line.

[Watch the English dub from one hosted job](demos/cake.seed-api.en.mp4)

<a id="hybrid"></a>

## Host just one step

Set `LIGHTX2V_API_KEY` as above and [start the native service](installation.md#native). **With just `--dub seed`, lip sync still runs locally.** Choose one command below, then replace `--quote` with `--yes` to proceed. Both routes use the original video for lip sync.

```bash
# Upload the original video. Match faces locally to the returned mix and cues.
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync local \
  --output outputs/seed-local.mp4 --quote

# Generate the dub locally. Send the original video, full mix and timed lines to TBDub.
./lightdubber translate examples/dialogue.mp4 --to en --dub local --lipsync api \
  --output outputs/local-api.en.mp4 --quote
```

The second command estimates the initial cost using the duration of the video. It requests an updated quote once the local mix is ready.

Use a separate output and receipt for each language. Omit `--output` to include the language code automatically. When a local dub goes to hosted lip sync, the CLI stops if the receipt lists a different language or predates language tracking. Keep the receipt and check the original job before starting a new one.

The [Seed dub with local lip sync](demos/cake.seed-local.en.mp4) also used `--dubbing-config glossary.json` with the [glossary below](#review). The [local dub with hosted lip sync](demos/cake.local-api.en.mp4) used the second command.

<a id="mix"></a>

## Sync an approved soundtrack

Save the approved mix as `mix.wav`, including dialogue, music and ambience. Align the start of both tracks. Check the quote, then replace `--quote` with `--yes`. Submission uploads the video and mix and skips translation and voice synthesis.

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio mix.wav --lipsync api \
  --output outputs/synced.mp4 --quote
```

Omit `--lipsync api --quote` to use the local service. For timed lines, add `--subtitles cues.srt` or `--subtitles cues.jsonl`. Use one record per JSONL line, such as `{"start":4.0,"end":5.6,"text":"That cake was incredible."}`. Times are seconds from the start of the mix.

If you have no cues, keep the original dialogue in the video. LightDubber compares both recordings and checks which face is speaking in each shot. The shorter input sets the output length.

Check `synced.lipsync.json`. The `rendered` list shows where lip sync was applied. In `audio_only` intervals, the picture stays unchanged. If several people appear together in a muted video, use a copy with the original dialogue. Subtitle timing alone cannot identify the speaker.

Watch two runs without subtitle files, a [short drama](demos/cake.lipsync.en.mp4) and an [interview](demos/interview.lipsync.en.mp4).

<a id="review"></a>

## Keep character names consistent and review the dub

At 00:17 a character mentions 之夏. Seed Audio used Zhixia by default. With the glossary below, cue 6 used Summer. Save this as `glossary.json`.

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

Replace `--quote` with `--yes` to generate the mix. Listen to `outputs/draft.wav` and compare `outputs/draft.source.srt` with `outputs/draft.srt`.

**If the dub is approved**, reuse the WAV and timed lines for lip sync alone.

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio outputs/draft.wav \
  --subtitles outputs/draft.jsonl --lipsync api --output outputs/approved.mp4 --quote
```

**If you need to change a line**, save the revised target subtitles as `outputs/reviewed.srt`. Use UTF-8 and sequential cue numbers. Keep cues within the video, at most 15 seconds each, with no overlap. Dubbing the revised script creates a new paid job. Choose a new output path.

```bash
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync api \
  --custom-subtitle outputs/reviewed.srt --include audio subtitles.srt subtitles.jsonl \
  --output outputs/revised.mp4 --quote
```

The reviewed text and timings drive the new performance. Omit the glossary and source subtitle requests for this job. In `revised.lipsync.json`, `rendered` lists intervals actually composited into the picture. The `audio_only` entries explain where the picture stayed unchanged. If no interval was rendered, the CLI keeps the video and report and exits with an error.

[Watch the revised dub](demos/cake.seed-script.en.mp4). We rewrote cues 1 and 4. The returned English SRT matched the submitted script byte for byte.

<a id="resume"></a>

## Resume after a disconnect

The CLI writes a receipt such as `outputs/hosted.task.json` before upload. If a link expires or a download stalls, the CLI queries the same task once for fresh links. If the transfer still fails, keep the receipt and repeat the command with the same inputs and output path. The CLI checks saved file hashes and resumes large files from partial ranges in `$XDG_STATE_HOME/lightdubber/downloads` (default `~/.local/state/lightdubber/downloads`). It removes each cache entry after success. If you abandon a transfer, you can delete its cached ranges. You can omit `--yes` when resuming. Set `--receipt` to choose a different receipt location.

- If the submission response was lost, the client looks up the original job using the receipt key. If it cannot find the job, check your account before starting another one.
- Only after confirming failure, append `--retry-failed --yes` to request recovery of that job. Use a new output name for changed inputs or a new performance.
- Cancel a pending or running cloud task with `./lightdubber cancel outputs/hosted.task.json`. Keep the same API origin when using a custom service.
