# 用 LightX2V API 翻译视频和同步口型

[首页](../README.zh-CN.md) · [English](dubbing-api.md) · [本地安装](installation.zh-CN.md)

以下示例都用仓库里的 [25 秒短剧](../examples/dialogue.mp4)。在仓库根目录执行命令。只跑本地版可直接用[默认服务](installation.zh-CN.md#native)，无需设置平台密钥。

| 你已经有 | 要做什么 | 需要本地 GPU 吗 |
| --- | --- | --- |
| 中文原片 | [直接得到英文成片](#cloud) | 不需要 |
| 本地工作台 | [只用 Seed Audio 翻配，或只用云端 TBDub](#hybrid) | 本地步骤需要 |
| 定稿混音 | [只做口型](#mix) | 可选 |
| 人名表或校对稿 | [先审译音，再出成片](#review) | 下方示例不需要 |

[断线后取回结果](#resume) · [LightX2V Studio 官网](https://x2v.light-ai.top/)

<a id="cloud"></a>

## 一次提交翻配和口型

先运行 `ffprobe -version`。云端示例只需要 Python 3、ffprobe 和一个 LightX2V API 密钥。无需启动工作台、下载权重或安装 CUDA。以下命令使用 Bash。

```bash
read -rs -p 'LightX2V API key: ' LIGHTX2V_API_KEY
export LIGHTX2V_API_KEY
echo
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync api \
  --include audio subtitles.srt subtitles.jsonl --output outputs/hosted.mp4 --quote
```

`--quote` 不上传音视频，也不创建任务。它读取本地媒体信息，发送时长、尺寸和任务参数。若指定了校对稿、字幕或词表，这些内容也会送去校验。确认报价和素材授权后，把 `--quote` 换成 `--yes`。本例只提交一个带口型的翻配任务，交付 MP4、完整背景混音 WAV、英文 SRT、逐句 JSONL 和口型报告。

- `--dub seed` 使用 Seed Audio。改用 `--dub lightdubber-api` 可调用平台上的 LightDubber。可用语言和产物由服务端声明。请先询价确认所选服务支持这套参数。
- 默认请求 LightX2V。自定义服务用 `LIGHTX2V_API_URL` 或 `--api-url` 设置 HTTPS 站点根地址，不要附加 `/api/v1`。只向可信服务发送密钥。命令行也支持本机回环地址。
- `--lipsync off` 和 `--no-sync-lips` 都保留原画面并换音。只要 WAV 时用 `--output-type audio`，不要同时开启口型。
- `--backend api` 属于[本地服务启动参数](installation.zh-CN.md#api)，控制逐句翻译和语音合成，和这里按整条视频提交的任务分开配置。

[播放一次提交的英文成片](demos/cake.seed-api.en.mp4)

<a id="hybrid"></a>

## 只把一步交给平台

先按上节设置 `LIGHTX2V_API_KEY`，再启动[本地服务](installation.zh-CN.md#native)。**只写 `--dub seed` 时，默认仍在本地做口型。** 下列命令选择所需的一条，确认估价后再替换为 `--yes`。两种方式都用原片做口型。

```bash
# 上传原片，取回完整译音和逐句时间，再用本地口型模型
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync local \
  --output outputs/seed-local.mp4 --quote

# 本地配音，上传原片、混音和逐句台词给 TBDub
./lightdubber translate examples/dialogue.mp4 --to en --dub local --lipsync api \
  --output outputs/local-api.en.mp4 --quote
```

第二条初次询价按原片时长估算。混音完成后会按实际音频时长重新询价。

每种语言用独立的输出名和回执。省略 `--output` 时，文件名自动带语言代码。本地翻配后接云端口型时，若回执中的目标语言不同，或旧回执没有记录语言，命令会停止。保留旧回执，先核对原任务再决定是否另开任务。

[Seed 翻配、本地口型](demos/cake.seed-local.en.mp4)这次还加了 `--dubbing-config glossary.json`，使用[下方的词表](#review)。[本地翻配、云端口型](demos/cake.local-api.en.mp4)使用第二条命令。

<a id="mix"></a>

## 已有配音，只做口型

把定稿混音保存为 `mix.wav`，包含对白、音乐和环境声。原片和混音的起点要对齐。用这条命令询价，确认后换成 `--yes`。提交时会上传原片和混音，不重复翻译或合成声音。

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio mix.wav --lipsync api \
  --output outputs/synced.mp4 --quote
```

去掉 `--lipsync api --quote` 即使用本地服务。如果有逐句时间，可加 `--subtitles cues.srt` 或 `--subtitles cues.jsonl`。JSONL 每行写一条，例如  `{"start":4.0,"end":5.6,"text":"That cake was incredible."}`。时间以混音开始为零点，单位为秒。

没有字幕时请保留原片对白。LightDubber 会对照两条音轨，按镜头判断每段发言对应哪张脸。成片时长取两者中较短的一方。

检查 `synced.lipsync.json`。实际改过口型的时段在 `rendered` 里，只换音轨的时段在 `audio_only` 里。如果多人同框的原片已经静音，请先换回带原声的版本。字幕能标出说话时间，单靠时间无法确定谁在说话。

不传字幕的样片有[多人短剧](demos/cake.lipsync.en.mp4)和[双人访谈](demos/interview.lipsync.en.mp4)。

<a id="review"></a>

## 统一角色名，试听后按稿配音

样片第 17 秒提到「之夏」。Seed Audio 在这次测试中默认译为 Zhixia。加上词表后，第 6 句用的是 Summer。把词表存为 `glossary.json`。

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

确认报价后换成 `--yes`。听 `outputs/draft.wav`，对照原文 `outputs/draft.source.srt` 和译文 `outputs/draft.srt`。

**台词已定稿**，沿用 WAV 和逐句时间，只做口型。

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio outputs/draft.wav \
  --subtitles outputs/draft.jsonl --lipsync api --output outputs/approved.mp4 --quote
```

**需要改词**，把修改后的目标语字幕另存为 `outputs/reviewed.srt`。使用 UTF-8 编码，按顺序编号，每句不超过 15 秒。时间不能重叠或超出原片。按稿配音会新建计费任务，请使用新输出名。

```bash
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync api \
  --custom-subtitle outputs/reviewed.srt --include audio subtitles.srt subtitles.jsonl \
  --output outputs/revised.mp4 --quote
```

校对稿直接决定台词和时间，不能同时使用词表或索要原文字幕。检查 `revised.lipsync.json` 的 `rendered` 和 `audio_only`。前者记录实际贴回的区间，后者记录仅换音的区间和原因。零个贴回区间时，命令保留成片与报告并返回失败，便于检查镜头。

[播放按稿配音版](demos/cake.seed-script.en.mp4)。我们特意改写了第 1 句和第 4 句，返回的英文 SRT 与提交的校对稿一致。

<a id="resume"></a>

## 断线后取回结果

云端命令在上传前写入 `<输出文件名>.task.json`（例如 `outputs/hosted.task.json`）。下载持续中断或链接过期时，命令会查询原任务，刷新一次链接后继续下载。若仍失败，保留回执，用相同参数和输出路径重跑即可续传，无需再次确认付费。命令会校验已下载文件的哈希。大文件的未完成分片保存在 `$XDG_STATE_HOME/lightdubber/downloads`（默认 `~/.local/state/lightdubber/downloads`），完成后自动清理。放弃下载时可以手动删除对应分片。也可用 `--receipt` 指定固定路径。

- 未收到提交响应时，客户端用回执中的键查原任务。查不到时请先核实订单，保留回执。
- 只有确认任务已失败后，才用同一命令加 `--retry-failed --yes` 请求恢复。修改输入或重配台词时请另起文件名。
- 取消还在执行的云端任务可运行 `./lightdubber cancel outputs/hosted.task.json`。自定义服务须沿用原站点地址。
