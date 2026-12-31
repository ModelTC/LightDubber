<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="640" alt="LightDubber" />
  </picture>
</p>

<h3 align="center">一条命令，把你的视频翻译成多种语言</h3>
<p align="center">
  给出海短剧配音，把海外视频译成中文，或让同一位主播用多种语言介绍商品。<br>
  支持多人对话、跨镜头人物追踪、音色克隆与口型同步。<br>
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
  <a href="#quick-start"><img src="https://img.shields.io/badge/Python-3.11-234c41?style=flat-square" alt="Python 3.11" /></a>
  <a href="#pipeline"><img src="https://img.shields.io/badge/Cloud-80%2B_languages-477866?style=flat-square" alt="云端 80 多种语言" /></a>
  <a href="https://github.com/ModelTC/LightX2V"><img src="https://img.shields.io/badge/Lip--sync-TBDub-234c41?style=flat-square" alt="TBDub 口型同步" /></a>
</p>

## LightDubber

LightDubber 是一个端到端视频翻译框架，结合说话人识别、跨镜头人物追踪、人声与背景音分离、音色克隆和口型同步等技术，实现短剧、漫剧、访谈等多人对话、复杂切镜场景下的高质量视频翻译。

在翻译过程中，LightDubber 会保留不同角色的音色、原片的对白节奏、背景音乐和环境声，并为画面中正在说话的角色同步口型。你也可以在本地工作台校对译文、修改配音，或直接导入已有配音进行口型同步。

**全流程支持本地部署，支持 10 种目标语言。** 低显存模式下单卡实测峰值仅 [19.4 GiB](docs/verification.zh-CN.md#low-vram)，无需 API Key，无需支付任何 API 费用。

如果 GPU 资源有限，或希望获得更高质量的翻译效果，也可以按需接入 [LightX2V](https://x2v.light-ai.top/) 的 API。例如，使用 Seed Audio 获得更自然的跨语言配音，或调用云端的 TBDub 完成口型同步。

无需本地部署，也可以直接在 [LightX2V Studio](https://x2v.light-ai.top/) 上体验完整的视频翻译功能。

## 安装

把这段话发给 Claude Code 或 Codex，让它装好后试译一段漫剧。

```text
帮我安装 https://github.com/ModelTC/LightDubber/tree/codex/local-quickstart
按 docs/installation.zh-CN.md 检查显卡和磁盘，用空闲 GPU 启动全本地低显存模式。
把 examples/dialogue.mp4 译成英语，检查成片的画面、声音和口型报告，告诉我文件在哪。
```

自己装请看 [Linux 安装指南](docs/installation.zh-CN.md#native) 或 [Docker](docs/installation.zh-CN.md#local)。建议预留 150 GB 磁盘。

<a id="demo"></a>

## 示例

打开声音。上面是原片，下面是同一段视频的三个版本。

### 剧情短片

「我还穿着呢。」「对不起，我以为你是假人模特呢。」三版都在本地完成，中文和日语校对过台词，西班牙语保留了初稿。

<table>
<tr>
<td colspan="3" align="center"><strong>英语原片</strong>

https://github.com/user-attachments/assets/d04410ef-e258-4b54-98ce-1e9731fadbf1

</td>
</tr>
<tr>
<th width="33.33%">中文</th>
<th width="33.33%">日语</th>
<th width="33.33%">西班牙语</th>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/654457b1-0ff0-434a-a960-0b2dd5a685a7

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/e51d0ee0-cf62-4815-938e-96cf9899d7e7

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/8eb506ae-ff53-4e9a-8fce-2f2bfe4e11ac

</td>
</tr>
</table>

### 漫剧配音

「之夏」到了英语里，叫 Zhixia 还是 Summer？听第 17 秒。混合版用 Seed Audio 翻配，加了人名表，在本地对口型。全云端版没加人名表。

<table>
<tr>
<td colspan="3" align="center"><strong>中文原片</strong>

https://github.com/user-attachments/assets/17e71e07-6426-4ad2-b871-9e96d80a347d

</td>
</tr>
<tr>
<th width="33.33%">全本地</th>
<th width="33.33%">混合 · Seed Audio</th>
<th width="33.33%">全云端 · Seed Audio</th>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/beb65637-3ba4-4eb7-9850-516bd8a9ea89

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/fbf9323f-c663-4f38-a6d1-9ed7baa5ba35

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/12e8a7b8-aaf9-4b64-a21d-c78ff0f70ae1

</td>
</tr>
</table>

<details>
<summary>20 秒对比 · 「你很闲？」英语怎么说？</summary>

原声、本地初稿、校对版、Seed Audio，每版 5 秒。

https://github.com/user-attachments/assets/f5bc3344-d5bc-4c07-b66a-ca0cc51aed6f

我们在[本地编辑器](docs/installation.zh-CN.md#studio)里改了两句。上一句说到 “Oh, so it was for…” 就被打断了。下一句「你很闲？」从 “You’re so free” 改成了 “Got nothing better to do?”

<table>
<tr>
<td width="50%" valign="top" align="center"><strong>本地初稿</strong>

https://github.com/user-attachments/assets/021f06e2-1962-45e0-b701-f1b7932f0afb

</td>
<td width="50%" valign="top" align="center"><strong>校对后</strong>

https://github.com/user-attachments/assets/fc11ee50-3f10-49b9-95b6-aaa164e6fb21

</td>
</tr>
</table>

<strong>校对录屏</strong>

https://github.com/user-attachments/assets/52b78868-9fb2-498f-bad7-a7ee33ea31ae

</details>

### 双人访谈

第 21 秒，「我说晚点儿，又没说换人。」中间的英语配音改成了 “I said later. I’d still pick him.”

<table>
<tr>
<td colspan="3" align="center"><strong>中文原片</strong>

https://github.com/user-attachments/assets/edf584a1-b95f-4923-be34-a0541f3c20f9

</td>
</tr>
<tr>
<th width="33.33%">自动翻配</th>
<th width="33.33%">人工校对</th>
<th width="33.33%">已有英配，只对口型</th>
</tr>
<tr>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/991a29c4-688b-43b5-ad36-50c98116075a

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/abc30d2a-a117-4069-8af4-c1fadd20174d

</td>
<td valign="bottom" align="center">

https://github.com/user-attachments/assets/14e38e1a-3804-4a23-b877-4a9ae4263c6d

</td>
</tr>
</table>

### 人物访谈

聊了一个小时，两个人怎么还在叠同一条毛巾？听听三种本地配音在抖包袱前停了多久。

<table>
<tr>
<td></td>
<td align="center"><strong>英语原片</strong>

https://github.com/user-attachments/assets/cd2f6c11-208c-4ce6-b677-92ba3bc9d84e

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

https://github.com/user-attachments/assets/8d6241f1-33c8-4452-b8ce-2f2142ab46ae

</td>
<td valign="top" align="center">

https://github.com/user-attachments/assets/52889e26-05a8-4a0f-8e13-2c10779f57d0

</td>
<td valign="top" align="center">

https://github.com/user-attachments/assets/221ba0c5-c9b5-4041-a3c0-5cc47a636536

</td>
</tr>
</table>

<details>
<summary>已有配音，单独做口型</summary>

<table>
<tr>
<td width="50%" valign="top" align="center"><strong>剧情短片 · 西语混音 + 本地口型</strong>

https://github.com/user-attachments/assets/846de5fd-54b9-4ebb-90d7-62136d5abd70

</td>
<td width="50%" valign="top" align="center"><strong>漫剧配音 · 本地英配 + 云端口型</strong>

https://github.com/user-attachments/assets/ccce295b-de07-4bab-b673-823b6f928edf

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
- **单卡低显存部署**　在单张 H200 上翻译 25 秒漫剧，实测显存峰值最低为 [**19.4 GiB**](docs/verification.zh-CN.md#low-vram)。RTX 4090 等 24 GB 显卡可尝试[低显存模式](docs/installation.zh-CN.md#low-vram)。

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
