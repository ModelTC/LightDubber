<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="640" alt="LightDubber" />
  </picture>
</p>

<h3 align="center">让短剧里的每个角色都用自己的声音说外语</h3>
<p align="center">一部剧，一张显卡，10 种语言。</p>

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

LightDubber 是一个开源视频翻译工具。给它一集中文短剧，选好语言，就能拿到配好音、对好口型的成片和字幕。

两个人吵架，话说到一半，镜头已经切到听的人脸上了。LightDubber 会跟着声音认人，切了镜头也沿用同一个角色的音色。等对方开口，再给对方同步口型。原片的配乐和环境声也会混回去。

全程本地运行，不用 API Key，也不花积分。想用 Seed Audio 配音，可以只调用翻配 API，口型照样在本地跑。没有显卡，直接用[网页版](https://x2v.light-ai.top/)。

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
<th width="12%">原片</th>
<td colspan="3" align="center">

https://github.com/user-attachments/assets/d04410ef-e258-4b54-98ce-1e9731fadbf1

</td>
</tr>
<tr>
<th>全本地</th>
<td width="29%" valign="top" align="center"><strong>中文</strong>

https://github.com/user-attachments/assets/654457b1-0ff0-434a-a960-0b2dd5a685a7

</td>
<td width="30%" valign="top" align="center"><strong>日语</strong>

https://github.com/user-attachments/assets/e51d0ee0-cf62-4815-938e-96cf9899d7e7

</td>
<td width="29%" valign="top" align="center"><strong>西班牙语</strong>

https://github.com/user-attachments/assets/8eb506ae-ff53-4e9a-8fce-2f2bfe4e11ac

</td>
</tr>
</table>

### 漫剧配音

「之夏」到了英语里，叫 Zhixia 还是 Summer？听第 17 秒。中间一版给 Seed Audio 加了人名表，右边一版没加。

<table>
<tr>
<th width="12%">原片</th>
<td colspan="3" align="center">

https://github.com/user-attachments/assets/17e71e07-6426-4ad2-b871-9e96d80a347d

</td>
</tr>
<tr>
<th>英配</th>
<td width="25%" valign="top" align="center"><strong>全本地</strong>

https://github.com/user-attachments/assets/beb65637-3ba4-4eb7-9850-516bd8a9ea89

</td>
<td width="32%" valign="top" align="center"><strong>Seed Audio + 本地口型</strong>

https://github.com/user-attachments/assets/fbf9323f-c663-4f38-a6d1-9ed7baa5ba35

</td>
<td width="31%" valign="top" align="center"><strong>全云端 · Seed Audio</strong>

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

第 21 秒，「我说晚点儿，又没说换人。」中间这版改成了 “I said later. I’d still pick him.”

<table>
<tr>
<th width="12%">原片</th>
<td colspan="3" align="center">

https://github.com/user-attachments/assets/edf584a1-b95f-4923-be34-a0541f3c20f9

</td>
</tr>
<tr>
<th>英配</th>
<td width="27%" valign="top" align="center"><strong>自动翻配</strong>

https://github.com/user-attachments/assets/991a29c4-688b-43b5-ad36-50c98116075a

</td>
<td width="27%" valign="top" align="center"><strong>人工校对</strong>

https://github.com/user-attachments/assets/abc30d2a-a117-4069-8af4-c1fadd20174d

</td>
<td width="34%" valign="top" align="center"><strong>已有英配，只对口型</strong>

https://github.com/user-attachments/assets/14e38e1a-3804-4a23-b877-4a9ae4263c6d

</td>
</tr>
</table>

### 人物访谈

聊了一个小时，两个人怎么还在叠同一条毛巾？听听她说出「同一条」之前停了多久。

<table>
<tr>
<th width="12%">原片</th>
<td></td>
<td align="center">

https://github.com/user-attachments/assets/cd2f6c11-208c-4ce6-b677-92ba3bc9d84e

</td>
<td></td>
</tr>
<tr>
<th>全本地</th>
<td width="29%" valign="top" align="center"><strong>中文</strong>

https://github.com/user-attachments/assets/8d6241f1-33c8-4452-b8ce-2f2142ab46ae

</td>
<td width="30%" valign="top" align="center"><strong>日语</strong>

https://github.com/user-attachments/assets/52889e26-05a8-4a0f-8e13-2c10779f57d0

</td>
<td width="29%" valign="top" align="center"><strong>西班牙语</strong>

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

按[安装指南](docs/installation.zh-CN.md#native)启动本地服务，在仓库目录另开一个终端。用这条命令把上面的漫剧译成英语。

```bash
./lightdubber translate examples/dialogue.mp4 --to en
```

成片是 `examples/dialogue.en.mp4`，原文、译文和可用的 SRT 字幕都保存在同一目录。要给第一组剧情短片配三种语言，跑下面这个循环。

```bash
for lang in zh ja es; do
  ./lightdubber translate docs/demos/counter.en.mp4 --to "$lang" --output "outputs/counter.$lang.mp4"
done
```

同一条命令也可以[只用 Seed Audio 翻配、只用云端对口型](docs/dubbing-api.zh-CN.md#hybrid)，或[全程在云端运行](docs/dubbing-api.zh-CN.md#cloud)。

也可以打开[本地工作台](http://127.0.0.1:18320/)，上传视频，选择语言，点「开始翻译」。

<a id="usage"></a>

## 为什么选 LightDubber

**台词只说了一半，翻译也该停在一半。** 听听漫剧云端版的最后 5 秒。一个人说到 “Oh, so it was for…” 就停了，另一个人接了句 “Do you have nothing better to do?” 这两句都是 Seed Audio 直接配的，没改稿。

**整季共用一份人名表。** 第一集把「之夏」定成 Summer，后面每集都可以沿用同一份[词表](docs/dubbing-api.zh-CN.md#review)。有定稿也可以直接用 SRT 配音。

**有现成的配音，可以只对口型。** 把原片和配好的音轨交给 [TBDub](docs/dubbing-api.zh-CN.md#mix) 就行。没有字幕也能做。画外音、脸被挡住或分不清谁在说话时，画面可能保持原样。

**三种部署方式。**

| 方式 | 翻译、配音和口型 | 费用 |
| --- | --- | --- |
| [全本地](docs/installation.zh-CN.md) | 全在自己的 GPU 上完成，视频留在本机 | 无 API 费用 |
| [本地 + API](docs/dubbing-api.zh-CN.md#hybrid) | Seed Audio 翻配、本地对口型，或本地翻配、云端对口型 | 只为云端步骤付费 |
| [全云端](docs/dubbing-api.zh-CN.md#cloud) | 用[网页版](https://x2v.light-ai.top/)或一次 API 请求完成整集，无需显卡 | 按平台报价计费 |

<a id="pipeline"></a>
<a id="语言支持"></a>

本地能配[10 种语言](runtime/languages.py)，包括中文、英语、日语和西班牙语。云端 LightDubber 有 [83 个目标语选项](configs/fish_target_languages.json)，Seed Audio 有 30 个语言和地区选项，包含西班牙和墨西哥两种西语。

**单卡低显存模式。** 我们在一张 H200 上给上面那段 25 秒的漫剧配英语，显存峰值从 79.4 GiB 降到 [**19.4 GiB**](docs/verification.zh-CN.md#low-vram)。用 RTX 4090 这类 24 GB 显卡，可以先试[这个配置](docs/installation.zh-CN.md#low-vram)。我们还没在 4090 上实测。

## 文档

[安装与排错](docs/installation.zh-CN.md) · [校对台词](docs/installation.zh-CN.md#studio) · [API 命令与询价](docs/dubbing-api.zh-CN.md) · [处理流程](docs/assets/lightdubber-pipeline-v2.png) · [服务与源码](docs/services.zh-CN.md) · [显存和耗时](docs/verification.zh-CN.md)

## 许可与致谢

请先获得视频、声音及人物使用授权。模型条款分别适用。[InsightFace 公开预训练权重](https://github.com/deepinsight/insightface#license)有非商业研究限制，商业发行前请取得相应许可或替换受限模型。

感谢 [LightX2V](https://github.com/ModelTC/LightX2V)、[vLLM](https://github.com/vllm-project/vllm)、[LightLLM](https://github.com/ModelTC/LightLLM) 和各上游项目。[模型及代码来源](SOURCES.json) · [第三方许可](licenses/)
