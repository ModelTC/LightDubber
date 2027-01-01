# LightX2V API 视频翻译与口型同步

[首页](../README.zh-CN.md) · [English](dubbing-api.md) · [本地安装](installation.zh-CN.md)

可以把整条视频交给云端，也可以只调用翻配或口型同步服务。以下命令均在仓库根目录运行，使用同一段 [25 秒中文漫剧](../examples/dialogue.mp4)。[全本地部署](installation.zh-CN.md#native)无需平台密钥。

| 使用场景 | 运行方式 | 本地 GPU |
| --- | --- | --- |
| 没有本地 GPU | [云端翻配和口型同步](#cloud) | 无需 |
| 只想调用一项云端服务 | [云端翻配、本地对口型，或本地翻配、云端对口型](#hybrid) | 本地步骤需要 |
| 已有配音 | [单独同步口型](#mix) | 仅本地同步时需要 |
| 需要统一译名或校对台词 | [用术语表生成配音，试听后再出片](#review) | 下方示例无需 |

[断线后取回结果](#resume) · [LightX2V 网页版](https://x2v.light-ai.top/)

<a id="workbench"></a>

## 在工作台接入 API

点视频下方的「本地翻配 · 本地口型」。下图选了 Seed Audio 1.5 翻配，口型同步留在本地。填入 [LightX2V API Key](https://x2v.light-ai.top/api-keys) 后，点「验证并连接」。

<img src="assets/workbench-settings.png" width="420" alt="选择云端翻配和本地口型同步" />

提交前，工作台会列出要上传的素材和预估积分。下面的 20 积分是界面测试用的示例值，实际费用以提交时的报价为准。点「取消」可以返回修改设置。

<img src="assets/workbench-quote.png" width="420" alt="云端询价示例，确认前可取消，图中数字为测试值" />

如果提交或重试时价格上涨，工作台会暂停，显示原价和新价。点「查看新报价」核对积分，确认后才会继续。取消不会提交，也不会触发重试。

[比较四种组合上传的素材](installation.zh-CN.md#cloud) · [查看各模型的改稿方式](workbench.zh-CN.md#settings)

<a id="cloud"></a>

## 全云端翻译与配音

使用 Python 3、ffprobe 和 LightX2V API 密钥即可完成翻译、配音和口型同步。全云端运行无需安装 CUDA、下载权重或启动工作台。

在 Bash 中运行 `ffprobe -version` 确认安装成功，再用以下命令查询英文配音版的费用。

```bash
read -rs -p 'LightX2V API key: ' LIGHTX2V_API_KEY
export LIGHTX2V_API_KEY
echo
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync api \
  --include audio subtitles.srt subtitles.jsonl --output outputs/hosted.mp4 --quote
```

- **查询费用**　`--quote` 只发送视频尺寸、时长和任务参数，不上传音视频，也不创建任务。若提供校对稿、字幕或术语表，询价时会一并发送给平台校验。
- **提交任务**　确认费用和素材授权后，将 `--quote` 换成 `--yes`。翻译、配音和口型同步只需提交一次。
- **下载结果**　成片保存在 `outputs/hosted.mp4`。同一目录还会保存含背景音的 WAV 混音、英文 SRT、带时间码的逐句 JSONL 和口型报告。

**常用参数**

- **翻配模型**　`--dub seed` 使用 Seed Audio 1.5，`--dub lightdubber-api` 使用 LightDubber Pro。询价时可确认模型是否支持所选语言和输出格式。
- **服务地址**　默认调用 LightX2V。通过 `LIGHTX2V_API_URL` 或 `--api-url` 指定其他可信服务时，填写 HTTPS 站点根地址，省略 `/api/v1`。本机测试也支持回环地址。请勿将密钥发送到不可信的服务。
- **输出格式**　`--lipsync off` 或 `--no-sync-lips` 保留原画面，只换音轨。仅需 WAV 混音时，使用 `--output-type audio` 并关闭口型同步。
- **逐句翻译**　`--backend api` 是[本地工作台的启动参数](installation.zh-CN.md#api)，用于逐句调用翻译和语音服务。上面的整片翻译命令无需设置该参数。

[播放英文配音版](demos/cake.seed-api.en.mp4)

<a id="hybrid"></a>

## 混合部署

设置 `LIGHTX2V_API_KEY` 并[启动本地服务](installation.zh-CN.md#native)后，选择以下一种方式。两种方式都使用原片同步口型。

- **云端翻配，本地对口型**　上传原片，下载混音和逐句时间码，用本地 TBDub 同步口型。使用 `--dub seed` 时，口型默认在本地运行。将其换成 `--dub lightdubber-api` 即可使用 LightDubber Pro 翻配。
- **本地翻配，云端对口型**　在本地生成配音，将原片、混音和带时间码的台词发送给云端 TBDub。

```bash
# 上传原片，取回完整译音和逐句时间，再用本地口型模型
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync local \
  --output outputs/seed-local.mp4 --quote

# 本地配音，上传原片、混音和逐句台词给 TBDub
./lightdubber translate examples/dialogue.mp4 --to en --dub local --lipsync api \
  --output outputs/local-api.en.mp4 --quote
```

确认报价后，将所选命令中的 `--quote` 换成 `--yes`。第二种方式先按原片时长估价，混音完成后再按实际音频时长询价。

每种语言使用独立的输出文件和任务回执。省略 `--output` 时，文件名自动包含语言代码。本地翻配后调用云端口型时，如果回执中的语言不匹配或旧回执缺少语言记录，命令会停止。请保留回执，核对原任务后再决定是否新建任务。

[云端翻配、本地口型示例](demos/cake.seed-local.en.mp4)在第一条命令中加了 `--dubbing-config glossary.json`，使用[下文的术语表](#review)。[本地翻配、云端口型示例](demos/cake.local-api.en.mp4)使用第二条命令。

<a id="mix"></a>

## 为已有配音同步口型

将对白、音乐和环境声混成 `mix.wav`，与原片起点对齐。以下命令先询价，确认后将 `--quote` 换成 `--yes`。平台会接收原片和混音，直接同步口型，无需重新翻译或配音。

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio mix.wav --lipsync api \
  --output outputs/synced.mp4 --quote
```

- **本地运行**　去掉 `--lipsync api --quote`，改用本地服务。
- **导入字幕**　有逐句时间码时，可加 `--subtitles cues.srt` 或 `--subtitles cues.jsonl`。JSONL 每行对应一句，时间从混音开头算起，单位为秒。例如 `{"start":4.0,"end":5.6,"text":"That cake was incredible."}`。

请保留原片对白。多人同框时，字幕只能标出发言时间。LightDubber 会对照原声与混音，逐镜判断说话人。成片时长取视频和混音中较短的一方。

查看 `synced.lipsync.json` 中的 `rendered` 和 `audio_only`，分别核对已同步口型和仅替换音轨的时段。

无需字幕的示例有[漫剧配音](demos/cake.lipsync.en.mp4)和[双人访谈](demos/interview.lipsync.en.mp4)。

<a id="review"></a>

## 统一译名与按稿配音

**1. 设置术语表**　漫剧第 17 秒提到「之夏」。Seed Audio 默认将其译为 Zhixia，加入术语表后，第 6 句使用了 Summer。将以下内容保存为 `glossary.json`，后续各集可以沿用这份文件。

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

**2. 试听并校对**　将 `--quote` 换成 `--yes` 生成混音。试听 `outputs/draft.wav`，对照原文 `outputs/draft.source.srt` 和译文 `outputs/draft.srt`。

**3. 生成成片**　如果配音已确认，直接使用 WAV 和逐句时间码同步口型。

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio outputs/draft.wav \
  --subtitles outputs/draft.jsonl --lipsync api --output outputs/approved.mp4 --quote
```

如果需要改词，将校对后的目标语言字幕另存为 `outputs/reviewed.srt`。使用 UTF-8 编码，按顺序编号。每句最长 15 秒，时间段不能重叠或超出原片。按稿重新配音会创建新的计费任务，请指定新的输出文件名。

```bash
./lightdubber translate examples/dialogue.mp4 --to en --dub seed --lipsync api \
  --custom-subtitle outputs/reviewed.srt --include audio subtitles.srt subtitles.jsonl \
  --output outputs/revised.mp4 --quote
```

按稿配音时，台词和时间以校对稿为准。此时不能同时传入术语表或请求原文字幕。

查看 `revised.lipsync.json`。`rendered` 列出实际同步口型的时段，`audio_only` 说明哪些时段只换了声音及原因。如果没有任何时段完成口型同步，命令会返回失败，并保留成片和报告供排查。

[播放按稿配音版](demos/cake.seed-script.en.mp4)。我们特意改写了第 1 句和第 4 句，返回的英文 SRT 与提交的校对稿一致。

<a id="resume"></a>

## 断线续传与任务恢复

上传前，命令行会保存任务回执 `<输出文件名>.task.json`，例如 `outputs/hosted.task.json`。请保留回执，以便断线后继续下载。Git 默认忽略 `*.task.json`。用 `--receipt` 自定义路径时，也请将回执保存在本地，避免提交或分享。

下载中断或链接过期时，客户端会查询原任务并刷新一次链接。若仍未完成，请使用相同参数和输出路径重新运行，无需再加 `--yes`。客户端会校验已下载的文件并续传剩余内容。

未完成的分片保存在 `$XDG_STATE_HOME/lightdubber/downloads`，默认路径为 `~/.local/state/lightdubber/downloads`。下载完成后自动清理。若决定放弃下载，可以手动删除对应分片。

- **未收到提交响应**　客户端会用回执中的键查询原任务。查不到时，请保留回执并先核对订单。
- **任务失败**　先核对任务状态和原订单，再在原命令中加 `--retry-failed --yes`。即使沿用原任务编号，重试也可能重新计费。更换素材或重新配音时请使用新文件名。
- **重试后断线**　用同一份回执和输出路径重新运行，去掉 `--retry-failed` 和 `--yes`。工作台也会先查询原任务。回执丢失或损坏时，先在平台核对处理状态和费用。
- **取消任务**　运行 `./lightdubber cancel outputs/hosted.task.json` 可取消排队中或运行中的云端任务。自定义服务需沿用原站点地址。
