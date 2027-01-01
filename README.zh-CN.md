<p id="lightdubber" align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="480" alt="LightDubber" />
  </picture>
</p>

<h3 align="center">一条命令，把你的视频翻译成多种语言</h3>
<p align="center">
  短剧出海、海外视频本地化、跨境电商口播，支持多人对话、跨镜头人物追踪、音色克隆与口型同步。<br>
  单卡即可本地部署，也可按需接入云端 API。
</p>

<p align="center">
  <a href="#demo"><strong>看示例</strong></a> ·
  <a href="#workbench"><strong>工作台</strong></a> ·
  <a href="#quick-start"><strong>快速开始</strong></a> ·
  <a href="docs/installation.zh-CN.md"><strong>安装指南</strong></a> ·
  <a href="docs/dubbing-api.zh-CN.md"><strong>API</strong></a> ·
  <a href="https://x2v.light-ai.top/"><strong>在线试用</strong></a> ·
  <a href="README.md">English</a>
</p>

<p align="center">
  <a href="#pipeline"><img src="https://img.shields.io/badge/Local-10_languages-234c41?style=flat-square" alt="本地 10 种语言" /></a>
  <a href="#pipeline"><img src="https://img.shields.io/badge/Cloud-80%2B_languages-477866?style=flat-square" alt="云端 80 多种语言" /></a>
  <a href="#performance"><img src="https://img.shields.io/badge/Low_VRAM-19.4_GiB-234c41?style=flat-square" alt="低显存模式下 H200 实测峰值 19.4 GiB" /></a>
</p>

https://github.com/user-attachments/assets/76cc57ca-5cae-4f66-bc2c-26969af1491c

LightDubber 将对白与背景音分离，按原片节奏为每个角色配音，再混回配乐和环境声。全程在本地运行时，无需 API Key，也不产生 API 费用。

## 安装

本地部署建议预留 150 GB 磁盘空间。可选 [Linux 原生安装](docs/installation.zh-CN.md#native)或 [Docker 部署](docs/installation.zh-CN.md#local)，也可以[交给 Agent 安装和验收](docs/agent-setup.zh-CN.md)。

<details>
<summary>让 Claude Code 或 Codex 安装并试译一段漫剧</summary>

```text
帮我安装 https://github.com/ModelTC/LightDubber/tree/codex/local-quickstart
按 docs/agent-setup.zh-CN.md 检查显卡和磁盘，用空闲 GPU 启动全本地低显存模式。
把 examples/dialogue.mp4 译成英语，检查成片的画面、声音和口型报告，告诉我文件在哪。
```

</details>

<a id="demo"></a>

## 示例

打开播放器的声音，对比原声和配音。

### 剧情短片 · 全本地多语言翻译

同一段英语对白，分别译成中文、日语和西班牙语。中文和日语校对过台词，西班牙语保留了初稿。

<table>
<tr>
<td colspan="3" align="center"><strong>英语原片</strong>

https://github.com/user-attachments/assets/0083d86f-0615-4fcf-baaa-e340f181e9fc

</td>
</tr>
<tr>
<th width="33.33%">中文</th>
<th width="33.33%">日语</th>
<th width="33.33%">西班牙语</th>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/99d1f0b6-0633-42ee-9828-88e690603d93

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/33379d5f-93bc-4c9e-978d-ffc5d2232dee

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/b9d27969-1b5d-4fca-b6a7-3b1eacf62051

</td>
</tr>
</table>

### 漫剧配音 · 三种部署方式对比

同一段中文漫剧，三版英语配音。第 17 秒，混合版按人名表把「之夏」译成了 Summer，全云端版没用人名表，读的是 Zhixia。第 20 秒，听听两人怎么接话。

<table>
<tr>
<td colspan="3" align="center"><strong>中文原片</strong>

https://github.com/user-attachments/assets/c0ab5496-4615-4564-91bf-36863784970b

</td>
</tr>
<tr>
<td width="33.33%" align="center"><strong>全本地</strong><br>本地翻配<br>本地对口型</td>
<td width="33.33%" align="center"><strong>混合部署</strong><br>Seed Audio 翻配<br>本地对口型</td>
<td width="33.33%" align="center"><strong>全云端</strong><br>Seed Audio 翻配<br>云端 TBDub 对口型</td>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/f370d4ea-efcb-415a-8ec8-eb9c708c4e65

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/7b7e2d20-ba21-419a-8e59-01f436eb6d04

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/96c9d8a8-2ba1-4e76-a58e-4591c1329ae4

</td>
</tr>
</table>

### 跨境电商口播

第 12 秒，英语配音在 “once you spread it out…” 后停了一秒，正好是主播展示手背上精华液质地的镜头。

<table>
<tr>
<th width="50%">中文原片</th>
<th width="50%">英语配音 · 全本地</th>
</tr>
<tr>
<td valign="top" align="center">

https://github.com/user-attachments/assets/da967065-b313-4394-810a-c00a637837ec

</td>
<td valign="top" align="center">

https://github.com/user-attachments/assets/39375c15-d246-4ab3-b1b8-3c1d51bfc760

</td>
</tr>
</table>

### 更多示例

<table>
<tr>
<td width="25%" align="center" valign="top">
  <a href="docs/demos/README.zh-CN.md#two-person-interview"><img src="docs/demos/interview-cover.jpg" alt="" /><br>双人访谈</a>
</td>
<td width="25%" align="center" valign="top">
  <a href="docs/demos/README.zh-CN.md#interview-close-up"><img src="docs/demos/podcast-cover.jpg" alt="" /><br>人物访谈</a>
</td>
<td width="25%" align="center" valign="top">
  <a href="docs/demos/README.zh-CN.md#review"><img src="docs/demos/review-cover.jpg" alt="" /><br>译文校对</a>
</td>
<td width="25%" align="center" valign="top">
  <a href="docs/demos/README.zh-CN.md#lip-sync"><img src="docs/demos/lipsync-cover.jpg" alt="" /><br>单独对口型</a>
</td>
</tr>
</table>

[全部示例和原片下载](docs/demos/README.zh-CN.md) · [实测记录](docs/verification.zh-CN.md)

<a id="workbench"></a>

## 本地工作台

### 翻译项目管理

- **多语言翻译**　上传视频，选择目标语言，生成配音视频和字幕。
- **灵活配置**　翻配和口型同步可以分别使用本地模型或云端 API。
- **项目管理**　查看翻译进度、预览成片、下载字幕。也可以导入命令行项目，清理本地文件。

[![从最近项目切换到《草莓蛋糕》，下载英文字幕，查看各项目占用的磁盘空间](docs/assets/workbench-projects.webp)](docs/workbench.zh-CN.md#projects)

### 译文校对

- **逐句校对**　对照原文和视频画面，直接修改译文。
- **配音试听**　点时间轴定位台词，分别听原声和配音，检查语气和节奏。
- **增量重配**　本地翻配只更新改过的台词。可以单独重配一句，也可以改完多句后一起更新。

《草莓蛋糕》里的「你很闲？」是句反问。我们把直译的 “You're so free.” 改成 “Got nothing better to do?”，重新配音后，连着上一句一起试听。

[![在工作台修改最后两句译文，一次更新配音](docs/assets/workbench.webp)](docs/demos/workbench.mp4?raw=true)

[看 29 秒校对实录（有声）](docs/demos/workbench.mp4?raw=true) · [工作台指南](docs/workbench.zh-CN.md)

<a id="quick-start"></a>

<a id="features"></a>

## 快速开始

按[安装指南](docs/installation.zh-CN.md#native)启动服务，打开[工作台](http://127.0.0.1:18320/)。选左侧「漫剧配音」试一遍，或上传自己的视频。选好目标语言，点「直接翻译」就能出片。想先听一遍配音，选「先校对译文」。

翻配和口型同步可以[分别选本地或云端](docs/workbench.zh-CN.md#settings)。没有显卡，可以先用 [`--quote` 确认云端模型权限和报价](docs/dubbing-api.zh-CN.md#cloud)，再[用 CPU 启动工作台](docs/installation.zh-CN.md#cloud)。

<details>
<summary>用命令行翻译单条视频、批量生成多语版或调用 API</summary>

在仓库根目录另开终端。前两个示例全程在本地运行，无需 API Key。

**将中文漫剧译成英语**

```bash
./lightdubber translate examples/dialogue.mp4 --to en
```

英文配音版保存在 `examples/dialogue.en.mp4`。原文和译文保存在同一目录，如有 SRT 字幕也会一并导出。需要改台词，可以把[命令行项目导入工作台](docs/workbench.zh-CN.md#import)。

**为同一条视频生成多个语言版本**

以第一组剧情短片为例，依次生成中文、日语和西班牙语配音版。

```bash
for lang in zh ja es; do
  ./lightdubber translate docs/demos/counter.en.mp4 --to "$lang" --output "outputs/counter.$lang.mp4"
done
```

三份成片保存在 `outputs/` 目录，文件名分别以 `.zh.mp4`、`.ja.mp4` 和 `.es.mp4` 结尾。翻译自己的视频时，替换输入文件路径和[语言代码](runtime/languages.py)即可。

**只把翻配或口型同步交给云端**

配置好 [LightX2V API 密钥](docs/dubbing-api.zh-CN.md#cloud)后，在上面的翻译命令后追加参数即可。建议先加 `--quote` 查看费用，确认后将 `--quote` 换成 `--yes` 提交任务。

- **云端翻配，本地对口型**　用 `--dub seed --lipsync local` 调用 Seed Audio 1.5。使用 LightDubber Pro 时，将 `--dub seed` 换成 `--dub lightdubber-api`。
- **本地翻配，云端对口型**　用 `--dub local --lipsync api` 将原片、混音和带时间码的台词交给云端 TBDub。

</details>

<a id="usage"></a>

## 为什么选 LightDubber

- **多人对话，分角色配音**　自动识别说话人，保留每个角色的音色、原片的配乐和环境声。短剧中常见的停顿、抢话和打断，也可以用 Seed Audio 更自然地还原。
- **跨镜头同步口型**　跟踪不同镜头中的同一角色，只为画面中正在说话的人同步口型。遇到画外音、人脸遮挡或无法确定说话人的情况，可能只替换对白。
- **整季统一译名**　用 Seed Audio 翻译连续剧时，各集可以共用一份[术语表](docs/dubbing-api.zh-CN.md#review)，统一人名、地名和专有名词的译法。
- **逐句校对，按稿配音**　在[本地工作台](docs/workbench.zh-CN.md#review)修改译文、试听配音。已有定稿时，也可以将目标语言的 SRT 字幕交给 Seed Audio 直接配音。
- **单独对口型**　已有配音时，向 [TBDub](docs/dubbing-api.zh-CN.md#mix) 提供带原声的视频和配好的混音即可，无需重新翻译或提供字幕。
- **自选翻译和配音模型**　部署时可以通过 [OpenAI 兼容接口](docs/services.zh-CN.md#接入其他翻译服务)分别接入其他翻译模型和语音合成服务。

<a id="pipeline"></a>
<a id="语言支持"></a>

### 部署方式与语言支持

本地可以分别配置翻译和配音模型。选择 Seed Audio 1.5 或 LightDubber Pro 时，一次 API 调用就能完成翻译和配音。

| 翻配方案 | 翻译 | 配音 | 目标语言 | 适用场景 |
| --- | --- | --- | --- | --- |
| LightDubber（本地） | Qwen3.5-9B | Qwen3-TTS | [10 种](runtime/languages.py) | 逐句校对，只重配改过的台词 |
| Seed Audio 1.5 | 云端 | 云端 | 30 种 | 短剧、多人对白，改稿后整段重配 |
| LightDubber Pro | 云端 | 云端 | [83 种](configs/cloud_target_languages.json) | 多语种发行，支持试听和导出字幕 |

表中列出本地默认模型。连接云端后，工作台会按服务返回的语言列表更新数量。

**口型同步可以单独选。** 无论用哪种方案翻配，都可以在本地或云端运行 TBDub，也可以关闭口型同步，保留原画面。

| 部署方式 | 翻译与配音 | 口型同步 | 显存峰值 | API 费用 |
| --- | --- | --- | ---: | --- |
| [全本地](docs/installation.zh-CN.md) | 本地 LightDubber | 本地 TBDub | 19.4 GiB | 免费 |
| [混合部署](docs/dubbing-api.zh-CN.md#hybrid) | Seed Audio 1.5 或 LightDubber Pro | 本地 TBDub | 12.4 GiB | 只收翻配费用 |
| [混合部署](docs/dubbing-api.zh-CN.md#hybrid) | 本地 LightDubber | 云端 TBDub | 19.4 GiB | 只收口型同步费用 |
| [全云端](docs/dubbing-api.zh-CN.md#cloud) | Seed Audio 1.5 或 LightDubber Pro | 云端 TBDub | 无需本地 GPU | 按平台报价计费 |

表中显存数据来自[早期对照测试](docs/verification.zh-CN.md#low-vram)。四种组合使用同一段 [25 秒漫剧](examples/dialogue.mp4)，本地在单张 H200 上开启[低显存模式](docs/installation.zh-CN.md#low-vram)，云端翻配用 Seed Audio 1.5。显存峰值出现在翻译阶段，单独把口型同步放到云端不会降低这部分显存占用。

全本地部署时，视频留在本机。没有本地 GPU 时，已开通视频翻译的账号可以使用 [LightX2V 网页版](https://x2v.light-ai.top/)，或通过[一次 API 请求](docs/dubbing-api.zh-CN.md#cloud)完成翻译、配音和口型同步。

<a id="performance"></a>

### 本地推理性能

在单张 H200 上用低显存模式把 [25 秒中文漫剧](examples/dialogue.mp4)译成英语，整卡显存峰值约 **19.5 GiB**。在翻译策略相同的对照测试中，首次运行从 587 秒缩短到 423 秒。更新对白提示后，我们重新安装并试译，首次用时 **489 秒**，保留缓存重启后用时 **333 秒**。[查看各阶段耗时](docs/verification.zh-CN.md#first-run)

下表是早期版本的精度对照，耗时包含翻译、配音和口型同步。

| 运行模式 | 口型模型精度 | 整卡显存峰值 | 提交到成片 |
| --- | --- | ---: | ---: |
| 常规 | BF16 | 79.38 GiB | 186.6 秒 |
| 低显存 | BF16 | 19.43 GiB | 304.8 秒 |
| 低显存 | FP8（首次转换） | 19.43 GiB | 362.8 秒 |
| 低显存 | FP8（复用权重） | **19.40 GiB** | 308.8 秒 |

首次 FP8 测试中，有一句台词过长，额外做了一轮改译和配音。[精度对比](docs/verification.zh-CN.md#low-vram) · [改一句台词后重新导出](docs/verification.zh-CN.md#re-export)

使用 RTX 4090 等 24 GB 显卡，可尝试[低显存模式](docs/installation.zh-CN.md#low-vram)，默认用 FP8 同步口型。

## 文档

[安装指南](docs/installation.zh-CN.md) · [常见问题](docs/troubleshooting.zh-CN.md) · [工作台图解](docs/workbench.zh-CN.md) · [API 命令与询价](docs/dubbing-api.zh-CN.md) · [处理流程](docs/assets/lightdubber-pipeline-v2.png) · [服务与源码](docs/services.zh-CN.md) · [显存和耗时](docs/verification.zh-CN.md)

<a id="许可与致谢"></a>

## 致谢

感谢 [LightX2V](https://github.com/ModelTC/LightX2V)、[vLLM](https://github.com/vllm-project/vllm)、[LightLLM](https://github.com/ModelTC/LightLLM) 和 [SOURCES.json](SOURCES.json) 中列出的各上游项目。

## 📄 License

LightDubber 目前尚未指定项目级许可证。第三方代码和模型权重分别适用各自的许可条款，详见[第三方许可与声明](licenses/)。

- **模型权重**　默认安装会下载 [InsightFace 的 `buffalo_l` 权重](https://github.com/deepinsight/insightface/tree/master/model_zoo)，仅限非商业研究使用。商用前请另行取得授权或替换这些权重。
- **代码再分发**　本仓库引入的 [LoCoNet 版本](licenses/upstream/loconet/LOCAL_CHANGES.md)未附项目级许可证。再分发这部分代码前，请查阅各文件的许可声明，并向原作者确认授权范围。

请确保你有权使用视频素材及其中涉及的人物肖像和声音。
