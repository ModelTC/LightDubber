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

https://github.com/user-attachments/assets/78054a12-aa22-470b-9914-32e3ccda786a

LightDubber 将对白与背景音分离，按原片节奏为每个角色配音，再混回配乐和环境声。全程在本地运行时，无需 API Key，也不产生 API 费用。

## 安装

本地部署建议预留 150 GB 磁盘空间。可选 [Linux 原生安装](docs/installation.zh-CN.md#native)或 [Docker 部署](docs/installation.zh-CN.md#local)。

<details>
<summary>让 Claude Code 或 Codex 安装并试译一段漫剧</summary>

```text
帮我安装 https://github.com/ModelTC/LightDubber/tree/codex/local-quickstart
按 docs/installation.zh-CN.md 检查显卡和磁盘，用空闲 GPU 启动全本地低显存模式。
把 examples/dialogue.mp4 译成英语，检查成片的画面、声音和口型报告，告诉我文件在哪。
```

</details>

<a id="demo"></a>

## 示例

打开播放器的声音，对比原声和配音。

### 剧情短片

「我还穿着呢。」「对不起，我以为你是假人模特呢。」三版都在本地完成，中文和日语校对过台词，西班牙语保留了初稿。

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

### 漫剧配音

「之夏」到了英语里，叫 Zhixia 还是 Summer？听第 17 秒。混合版用 Seed Audio 翻配，加了人名表，在本地对口型。全云端版没加人名表。

<table>
<tr>
<td colspan="3" align="center"><strong>中文原片</strong>

https://github.com/user-attachments/assets/c0ab5496-4615-4564-91bf-36863784970b

</td>
</tr>
<tr>
<th width="33.33%">全本地</th>
<th width="33.33%">混合 · Seed Audio</th>
<th width="33.33%">全云端 · Seed Audio</th>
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

<details>
<summary>20 秒对比 · 「你很闲？」英语怎么说？</summary>

原声、本地初稿、校对版、Seed Audio，每版 5 秒。

https://github.com/user-attachments/assets/ecda0ef5-c3ed-4f9b-850c-1255faa4eafa

我们在[本地编辑器](docs/installation.zh-CN.md#studio)里改了两句。上一句说到 “Oh, so it was for…” 就被打断了。下一句「你很闲？」从 “You’re so free” 改成了 “Got nothing better to do?”

<table>
<tr>
<td width="50%" valign="top" align="center"><strong>本地初稿</strong>

https://github.com/user-attachments/assets/c8c744d4-6309-4768-a95d-35e06951d5bb

</td>
<td width="50%" valign="top" align="center"><strong>校对后</strong>

https://github.com/user-attachments/assets/622a5687-2e2d-4476-80eb-ddb4dd8221c2

</td>
</tr>
</table>

<strong>校对录屏</strong>

https://github.com/user-attachments/assets/54098526-7bec-473c-be10-b04529da2a07

</details>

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

### 双人访谈

第 21 秒，「我说晚点儿，又没说换人。」中间的英语配音改成了 “I said later. I’d still pick him.”

<table>
<tr>
<td colspan="3" align="center"><strong>中文原片</strong>

https://github.com/user-attachments/assets/5acfcb7d-564c-473a-862a-356a77b8d7a0

</td>
</tr>
<tr>
<th width="33.33%">自动翻配</th>
<th width="33.33%">人工校对</th>
<th width="33.33%">已有英配，只对口型</th>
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

### 人物访谈

聊了一个小时，两个人怎么还在叠同一条毛巾？听听三种本地配音在抖包袱前停了多久。

<table>
<tr>
<td></td>
<td align="center"><strong>英语原片</strong>

https://github.com/user-attachments/assets/290246f4-c5bc-4c27-8c6e-f823a9ab8772

</td>
<td></td>
</tr>
<tr>
<th width="33.33%">中文</th>
<th width="33.33%">日语</th>
<th width="33.33%">西班牙语</th>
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

<details>
<summary>已有配音，单独做口型</summary>

<table>
<tr>
<td width="50%" valign="top" align="center"><strong>剧情短片 · 西语混音 + 本地口型</strong>

https://github.com/user-attachments/assets/1b4403b3-8679-4e14-8fdc-ac22ca7e449e

</td>
<td width="50%" valign="top" align="center"><strong>漫剧配音 · 本地英配 + 云端口型</strong>

https://github.com/user-attachments/assets/4c72226e-00f9-4ba7-bc07-d963b8bff9db

</td>
</tr>
</table>

</details>

[更多示例和原片下载](docs/demos/README.zh-CN.md) · [实测记录](docs/verification.zh-CN.md)

<a id="quick-start"></a>

<a id="features"></a>

## 快速开始

按[安装指南](docs/installation.zh-CN.md#native)启动本地服务后，打开[本地工作台](http://127.0.0.1:18320/)，上传视频，选择目标语言，点击「开始翻译」。

也可以在仓库根目录另开一个终端，直接用命令行翻译。以下示例全程在本地运行，无需 API Key。

**将中文漫剧译成英语**

```bash
./lightdubber translate examples/dialogue.mp4 --to en
```

英文配音版保存在 `examples/dialogue.en.mp4`。原文和译文保存在同一目录，如有 SRT 字幕也会一并导出。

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

- **云端翻配，本地对口型**　用 `--dub seed --lipsync local` 调用 Seed Audio。改用云端 LightDubber 时，将 `--dub seed` 换成 `--dub lightdubber-api`。
- **本地翻配，云端对口型**　用 `--dub local --lipsync api` 将原片、混音和带时间码的台词交给云端 TBDub。

<a id="usage"></a>

## 为什么选 LightDubber

- **多人对话，分角色配音**　自动识别说话人，保留每个角色的音色、原片的配乐和环境声。短剧中常见的停顿、抢话和打断，也可以用 Seed Audio 更自然地还原。
- **跨镜头同步口型**　跟踪不同镜头中的同一角色，只为画面中正在说话的人同步口型。遇到画外音、人脸遮挡或无法确定说话人的情况，可能只替换对白。
- **整季统一译名**　用 Seed Audio 翻译连续剧时，各集可以共用一份[术语表](docs/dubbing-api.zh-CN.md#review)，统一人名、地名和专有名词的译法。
- **逐句校对，按稿配音**　在[本地工作台](docs/installation.zh-CN.md#studio)修改译文、试听配音。已有定稿时，也可以将目标语言的 SRT 字幕交给 Seed Audio 直接配音。
- **单独对口型**　已有配音时，向 [TBDub](docs/dubbing-api.zh-CN.md#mix) 提供带原声的视频和配好的混音即可，无需重新翻译或提供字幕。

<a id="pipeline"></a>
<a id="语言支持"></a>

### 部署方式与语言支持

LightDubber 支持全本地、混合和全云端三种部署方式。可选语言取决于翻配模型，与口型同步在本地还是云端运行无关。

| 部署方式 | 翻译与配音 | 口型同步 | 目标语言及地区 | 费用 |
| --- | --- | --- | --- | --- |
| [全本地](docs/installation.zh-CN.md) | 本地 | 本地 | [10 种语言](runtime/languages.py) | 无 API 费用 |
| [混合部署](docs/dubbing-api.zh-CN.md#hybrid) | 云端 | 本地 | Seed Audio 30 个选项<br>LightDubber [83 个选项](configs/fish_target_languages.json) | 只为翻译配音付费 |
| [混合部署](docs/dubbing-api.zh-CN.md#hybrid) | 本地 | 云端 TBDub | 10 种语言 | 只为口型同步付费 |
| [全云端](docs/dubbing-api.zh-CN.md#cloud) | 云端 | 云端 TBDub | Seed Audio 30 个选项<br>LightDubber [83 个选项](configs/fish_target_languages.json) | 按平台报价计费 |

全本地部署时，视频留在本机。没有本地 GPU，也可以在 [LightX2V Studio](https://x2v.light-ai.top/) 上传视频，或通过[一次 API 请求](docs/dubbing-api.zh-CN.md#cloud)完成翻译、配音和口型同步。

<a id="performance"></a>

### 本地推理性能

单张 H200，每次运行一个任务。将 [25 秒中文漫剧](examples/dialogue.mp4)译成英语，耗时包含翻译、配音和口型同步。

| 运行模式 | 口型模型精度 | 整卡显存峰值 | 提交到成片 |
| --- | --- | ---: | ---: |
| 常规 | BF16 | 79.38 GiB | 186.6 秒 |
| 低显存 | BF16 | 19.43 GiB | 304.8 秒 |
| 低显存 | FP8（首次转换） | 19.43 GiB | 362.8 秒 |
| 低显存 | FP8（复用权重） | **19.40 GiB** | 308.8 秒 |

首次 FP8 测试中，有一句台词过长，额外做了一轮改译和配音。[查看完整测试记录](docs/verification.zh-CN.md#low-vram)

使用 RTX 4090 等 24 GB 显卡，可尝试[低显存模式](docs/installation.zh-CN.md#low-vram)，默认用 FP8 同步口型。

## 文档

[安装与排错](docs/installation.zh-CN.md) · [校对台词](docs/installation.zh-CN.md#studio) · [API 命令与询价](docs/dubbing-api.zh-CN.md) · [处理流程](docs/assets/lightdubber-pipeline-v2.png) · [服务与源码](docs/services.zh-CN.md) · [显存和耗时](docs/verification.zh-CN.md)

<a id="许可与致谢"></a>

## 致谢

感谢 [LightX2V](https://github.com/ModelTC/LightX2V)、[vLLM](https://github.com/vllm-project/vllm)、[LightLLM](https://github.com/ModelTC/LightLLM) 和 [SOURCES.json](SOURCES.json) 中列出的各上游项目。

## 📄 License

LightDubber 目前尚未指定项目级许可证。第三方代码和模型权重分别适用各自的许可条款，详见[第三方许可与声明](licenses/)。

- **模型权重**　默认安装会下载 [InsightFace 的 `buffalo_l` 权重](https://github.com/deepinsight/insightface/tree/master/model_zoo)，仅限非商业研究使用。商用前请另行取得授权或替换这些权重。
- **代码再分发**　本仓库引入的 [LoCoNet 版本](licenses/upstream/loconet/LOCAL_CHANGES.md)未附项目级许可证。再分发这部分代码前，请查阅各文件的许可声明，并向原作者确认授权范围。

请确保你有权使用视频素材及其中涉及的人物肖像和声音。
