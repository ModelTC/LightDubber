# Local workbench

[Home](../README.md) · [简体中文](workbench.zh-CN.md) · [Installation](installation.md) · [Watch the 29-second walkthrough with sound](demos/workbench.mp4?raw=true)

<a id="projects"></a>

## Manage translation projects

Open the [workbench](http://127.0.0.1:18320/) and look under **最近项目** (Recent projects) in the sidebar. You can check progress or find a finished dub by its thumbnail and target language. Open a project to switch between **原片** (Original) and **译制版** (Dub), then click **下载** (Download) to save the video, audio or subtitles.

![Switching from an interview to Strawberry Cake, downloading English subtitles and checking disk usage](assets/workbench-projects.webp)

Use **项目管理** (Manage projects) in the lower left to [import CLI jobs](#import) or [free up disk space](#storage). If your project has a **校对译文** (Review translation) button, click it and skip to [step 2](#review).

## Dub and review *Strawberry Cake*

We’ll dub this sample from Mandarin into English and revise the last two lines. The recording uses local models for dubbing and lip sync, with processing time cut out.

<a id="start"></a>

### 1. Pick a clip and a language

Select **漫剧配音** in the sidebar, or drag your own video into the upload area.

Choose English (英语) under **翻译为** and leave **配音并同步口型** (Dub and sync lips) selected. Click **先校对译文** (Review first) to hear the dub before rendering. For a finished video in one pass, click **直接翻译** (Translate).

![The sample clip with English selected and both translation options below the video](assets/workbench-choose.png)

If the workbench detects that the original is already in English, pick a different target language and click **继续翻译** (Continue). You can reuse the upload.

<a id="review"></a>

### 2. Compare the dialogue and edit the script

Click line 7 on the timeline. Use the play buttons to hear the original on the left and the dub on the right. The speaker gets cut off mid-sentence. In the recording, we used an earlier build and removed the extra “you” from the draft, then turned the reply into a question. If your version already captures the interruption, you can leave the line as it is.

| Original | First draft | Revised |
| --- | --- | --- |
| 哦，原来是给…… | Oh, so it's for you. | Oh, so it was for... |
| 你很闲？ | You're so free. | Got nothing better to do? |

Click the English text to edit it. After you change both lines, **更新配音 (2)** (Redub 2 lines) appears next to the heading. To keep the edits and come back later, click **保存** (Save).

![Two edits awaiting new audio, with a single button to redub both lines](assets/workbench-review.png)

### 3. Listen to the revised dub

Click **更新配音 (2)**. The workbench keeps the first six takes and redubs the last two. Switch to **配音预览** (Dub preview) and play from line 7 to hear how the reply lands. The preview pairs the new audio with the original picture.

![Dub preview with line 7 selected on the timeline](assets/workbench-preview.png)

- **Try a single line.** Click **为这句配音** after an edit. To hear another take with the same wording, click **重新配音**.
- **Skip the preview.** Click **生成成片** (Render). The workbench picks up any outstanding edits before it syncs the lips.

<a id="export"></a>

### 4. Download the video and subtitles

Click **生成成片** (Render). Once the video is ready, open **校对译文** (Review) and switch to **成片** (Final video) to check lip sync. Open **下载** (Download) at the top right for the dubbed video (MP4), audio mix (WAV) and separate source and translated subtitles (SRT).

![Download menu with two subtitle tracks, the audio mix and the dubbed video](assets/workbench-export.png)

To make another edit, open the finished video under **最近项目** (Recent projects) in the same browser. Click **校对译文**, then **生成新版** (Render a new version) when you’re done. Keep the source and intermediate files so you can reopen the project.

<a id="report"></a>

## Read the lip sync report

Expand **处理详情** below the video. Select a time range to replay a section that kept the original picture. This can happen when the camera cuts away or the speaker can't be matched to a face. A gap in a face track alone can't tell us whether the face was obscured or the speaker was off camera.

- **Lines** count translated and dubbed lines and show how many were fully or partly synced.
- **Intervals** can split one line across several shots. The duration shown covers only the listed speech intervals where the picture stayed unchanged.
- **Frames** count the frames that received a new mouth patch. The total also includes silent shots and cutaways.

If the picture stays unchanged throughout the clip, the workbench shows **已配音，画面未改动** (Dubbed, original picture). You can still play and download the dub. The report omits counts the cloud service didn’t provide.

<a id="import"></a>

## Bring a CLI project into the workbench

If you already dubbed the sample locally from the command line, run this in the same terminal. If you used `--output`, substitute the path you chose. Use the same `PORT` as the original job.

```bash
./lightdubber import examples/dialogue.en.mp4
```

Open **项目管理** (Manage projects) in the lower left. Paste the code under **导入命令行项目** and click **导入** (Import). Keep the code private. It works once and expires in ten minutes. The project moves to this browser session. If the job supports review and you kept the intermediate files, you can pick up where you left off.

![One-time code field in the Import CLI project dialog](assets/workbench-import.png)

For older projects without an import code, choose **上传成片** (Upload finished video). This gives you playback and downloads only.

The CLI looks up a private receipt under the original OS account. If you set `XDG_STATE_HOME`, keep that setting. Once you transfer a project, its filename alone won't restore access in a different browser or after clearing the session.

<a id="storage"></a>

## Resume jobs and free up space

- **Find a project.** Reopen the workbench in the browser you used to create the project. Each data directory has its own history, so you can open several workbenches side by side. Clearing site data removes your session.
- **Resume a job.** Open the canceled or failed job under **最近项目**. After a restart, check whether it has resumed before clicking **继续处理**. Keep the inputs and intermediate files so the worker can reuse completed steps.
- **Compare versions.** You can open both the previous and current exports. Download the video and subtitles you want to keep.
- **Remove a project.** Open **项目管理** to see free space and project sizes. Deleting a project removes its local files, all versions and processing records. Deletion stays disabled while a job runs, its cloud status is uncertain or another version depends on it.

<a id="settings"></a>

## Choosing where to run each step

When starting a translation, click **本地翻配 · 本地口型** below the video. To dub with **Seed Audio 1.5** and sync lips on your GPU, select that model and keep **本地** (Local) selected for lip sync. Leave **设为新项目默认选项** unchecked to apply the change to this project only.

<img src="assets/workbench-settings.png" width="440" alt="Seed Audio 1.5 selected for dubbing, local lip sync and an empty API key field" />

| Dubbing model | What happens when you edit the script |
| --- | --- |
| Local LightDubber | Preview individual takes and redub just the lines you change. |
| Seed Audio 1.5 | Review a fresh estimate before redubbing the entire clip from the revised script. |
| LightDubber Pro | Preview the dub and download subtitles. Redubbing an edited script isn’t supported yet. |

For cloud services, enter your [LightX2V API key](https://x2v.light-ai.top/api-keys) and click **验证并连接** (Verify and connect). [Check the estimate before submitting](dubbing-api.md#workbench). With a [CPU-only installation](installation.md#cloud), the cloud handles both steps. You can also turn off lip sync.
