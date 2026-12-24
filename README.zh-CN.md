<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/lightdubber-logo-v3-dark.png" />
    <img src="docs/assets/lightdubber-logo-v3.png" width="640" alt="LightDubber" />
  </picture>
</p>

<h3 align="center">面向多人、多镜头视频的端到端译制。</h3>

<p align="center">
  多人对白翻译、角色声音克隆与口型同步，衔接镜头切换。<br />
  按原片时间线安排译音，混合原片背景声，让声音与画面协同呈现。
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
</p>

<p align="center">
  <a href="#quick-start"><img src="https://img.shields.io/badge/Python-3.11-234c41?style=flat-square" alt="Python 3.11" /></a>
  <a href="#features"><img src="https://img.shields.io/badge/Dubbing_languages-10-477866?style=flat-square" alt="10 种配音目标语" /></a>
  <a href="https://github.com/ModelTC/LightX2V"><img src="https://img.shields.io/badge/Lip--sync-LightX2V-234c41?style=flat-square" alt="LightX2V 口型编辑" /></a>
</p>

<p align="center">
  <a href="#features">功能特性</a> ·
  <a href="#demo">效果展示</a> ·
  <a href="#pipeline">处理流程</a> ·
  <a href="#quick-start">快速开始</a> ·
  <a href="docs/installation.zh-CN.md">安装与 API 配置</a>
</p>

---

**LightDubber** 是面向**多人对话、角色反复出镜与镜头切换**的开源视频译制框架。它将“谁说了什么”与“画面中是谁”关联起来，完成上下文翻译、角色配音和对应人物的口型同步，并将译音适配到原片时间线。

从访谈、对话场景到单人口播，LightDubber 将译文、声音、口型和时长纳入同一条自动化流程。可使用本地模型，也可独立接入翻译与 TTS API；各阶段通过统一接口替换模型，方便扩展。

<a id="features"></a>
## 功能特性

| 核心能力 | 解决什么问题 |
| :-- | :-- |
| **多人对白处理** | 结合声音、人脸身份与画面中的说话动作，将对白关联到对应角色。 |
| **跨镜头角色关联** | 匹配在不同镜头中出现的同一角色，按镜头边界规划口型编辑。 |
| **上下文翻译** | 结合前后对白和同一角色之前的发言翻译每句台词。 |
| **角色配音与口型同步** | 使用本地 Qwen3-TTS 或 LightX2V Studio 的 Fish Audio S2 Pro 克隆角色音色，再用译音驱动对应人物的口型。 |
| **限时配音** | 生成简洁译文，实测语音时长并利用对白间的静默，贴合原片时间线。 |
| **原片背景氛围** | 分离对白与背景声，将新配音与原片音乐、环境声重新混合。 |
| **本地模型与 API** | 翻译、TTS 可分别选择本地模型或 API，各阶段模型可独立替换，无需重写流程。 |
| **一键网页、画布与 CLI** | 网页上传视频并排队译制，Studio 画布逐节点校对，也可在命令行运行管线。 |

### 语言支持

API 支持 11 种源语言的语音识别和时间对齐。本地 Qwen3-TTS 可以用 10 种目标语言克隆音色并配音。

| 用途 | 支持语言 |
| --- | --- |
| 配音目标（10 种），`target_language` | 中文（`zh`）、英语（`en`）、日语（`ja`）、韩语（`ko`）、德语（`de`）、法语（`fr`）、俄语（`ru`）、葡萄牙语（`pt`）、西班牙语（`es`）、意大利语（`it`）。[Qwen3-TTS 模型卡](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) |
| 视频原声（11 种），`source_language` | 上述 10 种及粤语（`yue`）均可识别并对齐到词级时间戳。默认值 `auto` 自动识别输入语言。[Qwen3-ForcedAligner 模型卡](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B) |

客户端可从 `GET /api/bootstrap` 的 `source_languages` 和 `target_languages.dubbing` 获取源语言和配音目标语言选项。

<a id="demo"></a>
## 效果展示

**中文 → 英语**

<table>
<thead>
<tr>
<th align="center" width="50%">原视频 · 中文</th>
<th align="center" width="50%">LightDubber · 英语</th>
</tr>
</thead>
<tbody>
<tr>
<td width="50%" align="center" valign="top">

https://github.com/user-attachments/assets/83d17d3e-f1da-455e-b217-6ded433ff221

</td>
<td width="50%" align="center" valign="top">

https://github.com/user-attachments/assets/ffc9e8b9-be30-41cf-aec9-19c4e5c4f54e

</td>
</tr>
</tbody>
</table>

<a id="pipeline"></a>
## 处理流程

<p align="center">
  <img src="docs/assets/lightdubber-pipeline-v2.png" width="1100" alt="LightDubber 流程：识别语音与说话人、分离对白与背景、通过本地模型或 API 翻译与合成语音、使用 LightX2V 编辑口型、混音合成输出。" />
</p>

**让译文、角色声音、人物口型与视频时长，在同一条流程中协同。**

1. **跨镜头理解对话。** 检测镜头边界、提取对白与时间信息，将台词关联到反复出镜的角色。
2. **按角色翻译与配音。** 结合对话上下文翻译每句台词，通过本地声音克隆或选定的 TTS API 生成目标语言语音。
3. **同步对应人物的口型。** 用译音驱动匹配人物的嘴部动作，将编辑区域融合回原镜头。
4. **将译音放回原时间线。** 在对白窗口内安排实测时长合适的译音，并混合原片背景声。

<details>
<summary>配音时长与音色选择</summary>

本地模型和 API 共用时长规则。每句最多尝试三个译文版本，每版最多合成三个样本并实测时长，达标即停止。尝试结束后仍偏长就加速到窗口内，偏短就将剩余对白区间留空。

LightX2V Studio 会为同一角色的台词复用克隆音色。OpenAI 兼容 TTS 使用配置的预设音色。没有可靠可见人脸的对白只做配音。

</details>

<a id="quick-start"></a>
## 快速开始

克隆仓库，在安装指南中按所选后端准备环境和权重。[首次安装](docs/installation.zh-CN.md#setup)

```bash
git clone https://github.com/ModelTC/LightDubber.git
cd LightDubber
```

| 要启动的服务 | 启动命令 | 浏览器地址 |
| --- | --- | --- |
| 一键译制，本地 LightLLM 翻译、Qwen3-TTS 配音 | `bash scripts/serve.sh local` | `http://127.0.0.1:18320/` |
| 一键译制，TokenHub 翻译、LightX2V Studio 克隆音色并配音 | `bash scripts/serve.sh api` | `http://127.0.0.1:18320/` |
| LightDubber Studio 节点画布，可校对时间戳、台词、配音与人脸绑定 | `bash scripts/serve.sh studio` | `http://127.0.0.1:18321/studio` |

启动器按所选模式拉起本地模型服务。使用 API 时需先设置 TokenHub 模型 ID，再按终端提示输入服务端密钥。[API 配置](docs/installation.zh-CN.md#api)

Studio 默认使用本地模型，加 `--backend api` 即可调用云端翻译和配音。需要分享网页时，在命令末尾加 `--public`。[分配 GPU、查看日志与停止服务](docs/installation.zh-CN.md#operations) · [画布操作](docs/studio.md)

### LightX2V Studio 视频翻译

在 **创作 → 视频生成 → 视频翻译** 中上传视频，选择模型、目标语言和是否同步口型。

- **LightDubber** 逐句翻译、克隆音色，再混回原片背景声，适合需要保留环境音的素材。
- **Seed Audio 1.5**（`SeedAudioDub`）通过火山方舟生成译配音轨和字幕，译文偏口语化，注重保留原声的音色与语气，背景声可能变弱。

开启口型同步后，两者都用 LightDubber 识别说话人、匹配画面中的人物，再由 TBDub 同步口型。无法可靠匹配人脸的片段仅配音。

**接入 Seed**（需配套的 LightX2V Studio 服务）：在 Studio 的任务管线和 Worker 配置中启用 `dub / SeedAudioDub`。为 Worker 设置 `ARK_API_KEY`（或 `VOLCENGINE_LLM_API_KEY`）和 S3 兼容存储配置 `DATA_URL`，将其 `$LIGHTDUBBER_STATE_DIR/seed` 共享挂载到 LightDubber 服务的 `configs/seed-inbox`。

### 八张 L40S 部署译制 API

每个 worker 按顺序执行完整的视频译制流程。TokenHub 翻译对白，本地 Qwen3-TTS 按角色音色生成译音，LightX2V TBDub 渲染口型。首次部署或更新时，先准备两个仓库、运行环境和共享模型包。[L40S 部署 skill](.agents/skills/deploy-lightdubber-l40s/SKILL.md)

在 LightDubber 根目录为 GPU 0–7 选择一种启动方式。切换前先停止当前服务。

| 部署方式 | 视频并发数 | GPU 分工 | 启动命令 |
| --- | ---: | --- | --- |
| 单卡一个 worker，共八个 | 8 | 每张卡运行自己任务的全部本地模型，业务端口为 18320–18327。 | `bash scripts/serve_gpus.sh` |
| 八卡一个 worker | 1 | GPU 0 运行语音与人脸模型，TBDub 在 GPU 0–7 上做序列并行（SP），业务端口为 18320。 | `.venv/bin/python -m scripts.serve_gpu --sp-gpus 0,1,2,3,4,5,6,7` |

本机同时提交 8 条 2 秒短片，八个单卡 worker 共用 36.3 秒，八卡单 worker 用 202.7 秒。单独渲染一段 125 帧口型，单卡用时 10.11 秒，SP8 用时 8.45 秒。[测试条件与结果](docs/local-precision.md#八张-l40s-上的部署对照)

服务就绪后，从同机另一个终端提交视频。客户端自动选择空闲 worker，并下载成片、原文和译文。八卡单 worker 可加 `--api http://127.0.0.1:18320` 直接投到该队列。[并发提交与就绪检查](.agents/skills/deploy-lightdubber-l40s/SKILL.md) · [L40S 性能实测](docs/local-precision.md)

```bash
.venv/bin/python scripts/dub_video.py --source input.mp4 \
  --target-language en --output outputs/example/final.mp4
```

## 输出与开发

L40S API 在每个成功任务的 `output/` 目录保留四个文件，分别是上传原片 `original.<扩展名>`、成片（通常为 `final.mp4`）、原文 `source.txt` 和译文 `translated.txt`。执行了配音的任务可从 `GET /api/jobs/{id}` 查看翻译和本地 TTS 各自的耗时。[任务和分阶段日志位置](docs/installation.zh-CN.md#logs)

<details>
<summary>目录结构与阶段接口</summary>

```text
main.py                  命令行入口
runtime/                 管线、配置、客户端与常驻模型进程
stages/
  prepare/               视频与音频标准化
  recognition/           ASR、对齐、声学说话人标签
  speakers/              人脸检测、活跃说话人、身份绑定
  separation/            对白与背景分离
  speech/                翻译与语音合成
  lipsync/               裁剪规划与 LightX2V 请求
  postprocess/           混音、回贴与导出
workflow/                节点、工作流执行与结果复用
studio/                  画布 API、工作流存储与执行队列
web/                     上传、任务队列、结果查看与前端静态文件
scripts/                 安装、下载与服务启动脚本
```

CLI 和网页 worker 共用 `Pipeline`。模型阶段在 `run.py` 暴露 `run_stage(...)`，在 `model.py` 放模型或服务适配，在 `utils.py` 放工具函数；导出阶段按音频、视频职责组织模块。`runtime/paths.py` 统一管理任务文件路径。S3FD、LoCoNet 和 SAM-Audio 推理代码放在使用它们的阶段目录内。

TTS 对相同请求复用已有音频。人脸检测缓存固定形状的先验框，并行处理帧编码与检测。CPU 回归测试覆盖缓存、阶段调度和任务续跑：

```bash
.venv/bin/python -m unittest discover -s tests -v
```

</details>

## 致谢

项目基于 [LightX2V](https://github.com/ModelTC/LightX2V)、[LightLLM](https://github.com/ModelTC/LightLLM) 及 [SOURCES.json](SOURCES.json) 中列出的上游模型构建，原始许可证与声明保留在 [licenses/](licenses/) 中。本地翻译也可使用 [vLLM](https://github.com/vllm-project/vllm) 后端。
