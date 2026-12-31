<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="640" alt="LightDubber" />
  </picture>
</p>

<h3 align="center">短剧出海，支持 10 种语言配音</h3>

<p align="center">
  跨镜头识别说话人，按角色音色配音，同步口型，保留原片配乐和环境声。<br />
  全程本地运行无需 API 密钥。也可以只把翻配或口型交给 API，或直接在网页上译制整片。
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
</p>

<p align="center">
  <a href="#quick-start"><img src="https://img.shields.io/badge/Python-3.11-234c41?style=flat-square" alt="Python 3.11" /></a>
  <a href="#pipeline"><img src="https://img.shields.io/badge/Dubbing_languages-10-477866?style=flat-square" alt="10 种配音目标语" /></a>
  <a href="https://github.com/ModelTC/LightX2V"><img src="https://img.shields.io/badge/Lip--sync-LightX2V-234c41?style=flat-square" alt="LightX2V 口型编辑" /></a>
</p>

<p align="center">
  <a href="#demo">效果展示</a> ·
  <a href="#usage">三种用法</a> ·
  <a href="#quick-start">快速开始</a> ·
  <a href="#pipeline">模型与语言</a> ·
  <a href="docs/dubbing-api.zh-CN.md">API</a> ·
  <a href="https://x2v.light-ai.top/">网页版</a>
</p>

---

<a id="demo"></a>

## 《草莓蛋糕》里的「你很闲？」

https://github.com/user-attachments/assets/f5bc3344-d5bc-4c07-b66a-ca0cc51aed6f

<p align="center">
  <a href="docs/demos/cake.compare.mp4">20 秒对照（MP4）</a> · <a href="examples/dialogue.mp4">原片</a> · <a href="docs/demos/studio.mp4">校对录屏</a> · <a href="docs/demos/README.zh-CN.md">全部样片</a>
</p>

「哦，原来是给……」说到一半就被打断了。我们在本地初稿里改了两处，留住那半句没说完的话，把直译的 “You’re so free” 换成反问。最后五秒是 Seed Audio 直接配出的版本。

<details>
<summary>对照台词，播放四版完整片段</summary>

| 时间 | 版本 | 台词 |
| --- | --- | --- |
| 00:00 | [中文原声](examples/dialogue.mp4) | 哦，原来是给…… / 你很闲？ |
| 00:05 | [本地初稿](docs/demos/cake.en.mp4) | Oh, so it’s for you. / You’re so free. |
| 00:10 | [本地校对版](docs/demos/cake.edit.en.mp4) | Oh, so it was for… / Got nothing better to do? |
| 00:15 | [Seed Audio 自动英配](docs/demos/cake.seed-api.en.mp4) | Oh, so it was for… / Do you have nothing better to do? |

<table>
<tr>
<th width="50%">中文原声</th>
<th width="50%">本地初稿</th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/17e71e07-6426-4ad2-b871-9e96d80a347d

</td>
<td valign="top">

https://github.com/user-attachments/assets/021f06e2-1962-45e0-b701-f1b7932f0afb

</td>
</tr>
<tr>
<th width="50%">本地校对版</th>
<th width="50%">Seed Audio 自动英配</th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/fc11ee50-3f10-49b9-95b6-aaa164e6fb21

</td>
<td valign="top">

https://github.com/user-attachments/assets/12e8a7b8-aaf9-4b64-a21d-c78ff0f70ae1

</td>
</tr>
</table>

</details>

### 更多演示

<table>
<tr>
<th width="50%"><a href="docs/demos/interview.en.mp4">双人访谈 · 中译英</a></th>
<th width="50%"><a href="docs/demos/interview.lipsync.en.mp4">双人访谈 · 已有配音，只做口型</a></th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/991a29c4-688b-43b5-ad36-50c98116075a

</td>
<td valign="top">

https://github.com/user-attachments/assets/14e38e1a-3804-4a23-b877-4a9ae4263c6d

</td>
</tr>
<tr>
<th width="50%"><a href="docs/demos/counter.es.mp4">干洗店 · 英译西</a></th>
<th width="50%"><a href="docs/demos/studio.mp4">草莓蛋糕 · 校对录屏</a></th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/8eb506ae-ff53-4e9a-8fce-2f2bfe4e11ac

</td>
<td valign="top">

https://github.com/user-attachments/assets/52b78868-9fb2-498f-bad7-a7ee33ea31ae

</td>
</tr>
</table>

<a id="usage"></a>

## 三种用法

| 方式 | 怎么用 | 需要什么 |
| --- | --- | --- |
| [全本地](#quick-start) | 原片留在本机，翻译、配音、口型都在自己的 GPU 上跑 | NVIDIA GPU，无需平台积分 |
| [本地 + API](docs/dubbing-api.zh-CN.md#hybrid) | 用 Seed Audio 翻配、本地对口型，或本地翻配、用云端 TBDub 对口型 | 本地 GPU 和 API 密钥，仅云端步骤消耗积分 |
| 全云端 | 在 [LightX2V Studio](https://x2v.light-ai.top/) 上传视频，或用 [API](docs/dubbing-api.zh-CN.md#cloud) 一次提交整条视频 | 无需本地 GPU，按平台规则计费 |

<a id="quick-start"></a>

## 在本地翻译这段短剧

准备 Linux x86-64、NVIDIA GPU、Docker Compose v2 和 NVIDIA Container Toolkit。首次下载模型约 61.65 GB，建议预留 150 GB 磁盘。

在单张 H200 上翻译这段 25 秒的短剧，常规模式峰值 79.4 GiB，[低显存模式](docs/installation.zh-CN.md#low-vram)峰值 **19.4 GiB**。如果你用的是 24 GB 显卡，建议先看低显存启动命令。RTX 4090 还没实测。[耗时与画面对比](docs/verification.zh-CN.md#low-vram)

```bash
git clone --depth 1 https://github.com/ModelTC/LightDubber.git
cd LightDubber
docker compose up --build
```

另开终端，在仓库目录运行 `docker compose ps`。状态变为 `healthy` 后打开[本地工作台](http://127.0.0.1:18320/)，上传 `examples/dialogue.mp4`，选择英语，点击「开始翻译」。完成后可下载视频和台词。

[原生安装与命令行](docs/installation.zh-CN.md#native) · [改译文、核对说话人](docs/installation.zh-CN.md#studio) · [下载与排错](docs/installation.zh-CN.md#logs)

## 校对台词与统一人名

- 在[本地编辑器](docs/installation.zh-CN.md#studio)核对说话人、改译文、试听后再导出。上面这段短剧改了两句，八句都重新配了音。[查看各步骤耗时](docs/verification.zh-CN.md#改一句需要重跑哪些步骤)
- 用 Seed Audio 配整季短剧时，每集可以共用一份[人名词表](docs/dubbing-api.zh-CN.md#review)。听完整英配的第 17 秒，「之夏」默认读作 [Zhixia](docs/demos/cake.seed-api.en.mp4)，加了词表后读作 [Summer](docs/demos/cake.seed-local.en.mp4)。

<a id="features"></a>

## 在命令行选择翻配和口型模型

在仓库根目录执行 `./lightdubber translate examples/dialogue.mp4 --to en`，按需追加参数。涉及本地步骤时，先按[原生安装说明](docs/installation.zh-CN.md#native)启动服务。

| 方案（MP4） | 追加参数 | 提交到平台的素材 |
| --- | --- | --- |
| [全本地](docs/demos/cake.local.en.mp4) | 默认，无需参数 | 无 |
| [Seed Audio＋本地口型](docs/demos/cake.seed-local.en.mp4) | `--dub seed --lipsync local` | 原片 |
| [本地翻配＋云端口型](docs/demos/cake.local-api.en.mp4) | `--dub local --lipsync api` | 原片、混音和逐句台词 |
| [全云端](docs/demos/cake.seed-api.en.mp4) | `--dub seed --lipsync api` | 原片，一次提交 |

<details>
<summary>播放四种方案的完整成片</summary>

<table>
<tr>
<th width="50%">全本地</th>
<th width="50%">Seed Audio＋本地口型</th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/beb65637-3ba4-4eb7-9850-516bd8a9ea89

</td>
<td valign="top">

https://github.com/user-attachments/assets/fbf9323f-c663-4f38-a6d1-9ed7baa5ba35

</td>
</tr>
<tr>
<th width="50%">本地翻配＋云端口型</th>
<th width="50%">全云端</th>
</tr>
<tr>
<td valign="top">

https://github.com/user-attachments/assets/ccce295b-de07-4bab-b673-823b6f928edf

</td>
<td valign="top">

https://github.com/user-attachments/assets/12e8a7b8-aaf9-4b64-a21d-c78ff0f70ae1

</td>
</tr>
</table>

</details>

尝试多种组合时，用 `--output` 分别指定文件名。云端步骤使用平台积分。配置 `LIGHTX2V_API_KEY` 后，先加 `--quote` 询价，确认后换成 `--yes` 提交。全云端只需 Python 3 和 ffprobe。[完整命令、上传内容和断线续传](docs/dubbing-api.zh-CN.md)

**先审配音。** 加 `--output-type audio` 只导出混音 WAV。加 `--lipsync off` 则导出换了配音、保留原画面的 MP4。

**已有配音。** 把定稿混音存为 `mix.wav`，交给本地 TBDub。无需重跑翻译和配音。

```bash
./lightdubber lipsync examples/dialogue.mp4 --audio mix.wav
```

保留原片对白，让混音从同一时间点开始。可选传 SRT 或逐句 JSONL。画外音、遮挡或说话人不确定的片段可能只换声音。

[怎样检查哪些镜头改了口型](docs/services.zh-CN.md#soundtrack)

<a id="pipeline"></a>
<a id="语言支持"></a>

## 本地模型和语言

默认用 Qwen3.5-9B 翻译、Qwen3-TTS 配音、LightX2V 运行 TBDub。可译成中文、英语、日语、韩语、德语、法语、俄语、葡萄牙语、西班牙语和意大利语。原片还支持粤语。[语言代码](runtime/languages.py)

<details>
<summary>查看本地处理流程</summary>

![说话人识别、翻译、配音、口型同步和合成](docs/assets/lightdubber-pipeline-v2.png)

</details>

[部署与排错](docs/installation.zh-CN.md) · [任务队列与独立服务](docs/services.zh-CN.md) · [可选 L40S FP8 部署](.agents/skills/deploy-lightdubber-l40s/SKILL.md) · [代码结构](docs/services.zh-CN.md#code) · [推理性能](docs/inference-performance.md)

## 许可与致谢

请先获得视频、声音及人物使用授权。模型条款分别适用。[InsightFace 公开预训练权重](https://github.com/deepinsight/insightface#license)有非商业研究限制，商业发行前请取得相应许可或替换受限模型。

感谢 [LightX2V](https://github.com/ModelTC/LightX2V)、[vLLM](https://github.com/vllm-project/vllm)、[LightLLM](https://github.com/ModelTC/LightLLM) 和各上游项目。[模型及代码来源](SOURCES.json) · [第三方许可](licenses/)
