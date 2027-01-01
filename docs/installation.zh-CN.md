# 安装 LightDubber

[返回首页](../README.zh-CN.md) · [English](installation.md) · [工作台图解](workbench.zh-CN.md) · [服务配置与多卡](services.zh-CN.md)

有 NVIDIA 显卡，可以用 [Docker](#local) 或[直接安装](#native)运行本地模型，无需 API Key。没有显卡，可以[用 CPU 启动工作台](#cloud)，也可以直接使用[云端 API](dubbing-api.zh-CN.md#cloud) 或 [LightX2V 网页版](https://x2v.light-ai.top/)。

下面用仓库自带的 [25 秒中文漫剧](../examples/dialogue.mp4)生成英文配音版。片中有多人对白、切镜和画外音，适合检查说话人和口型。你也可以换成已获授权的视频。

<a id="cloud"></a>

## 没有显卡时，用 CPU 启动工作台

准备好 Python 3、FFmpeg 和 `ffprobe`，在仓库目录运行以下命令。安装脚本会在需要时安装 `uv`。工作台无需 CUDA、PyTorch 或模型权重。

```bash
./lightdubber setup --backend cloud
./lightdubber check --backend cloud
./lightdubber start --backend cloud
```

打开[工作台](http://127.0.0.1:18320/)，点击左下角「连接云端」，填入 [LightX2V API Key](https://x2v.light-ai.top/api-keys)，点击「验证并连接」。上传视频或选择「漫剧配音」示例，选好目标语言，再点「直接翻译」。CPU 只负责工作台和文件传输，翻配和口型同步都在云端运行。项目保存在 `outputs/cloud/data/`。

### 分别选择翻配和口型服务

若已启动本地 GPU 工作台，点击左下角「本地运行」即可连接同一套 API。点视频下方的设置可以只更改本次任务，勾选「设为新项目默认选项」可沿用到下次。

| 翻译与配音 | 口型同步 | 确认后发给云端的内容 |
| --- | --- | --- |
| 本地 LightDubber | 本地 TBDub | 无，免 API 费用 |
| Seed Audio 1.5 或 LightDubber Pro | 本地 TBDub | 原片。收到配音和字幕后，在本地同步口型 |
| 本地 LightDubber | 云端 TBDub | 原片、本地配音和字幕 |
| Seed Audio 1.5 或 LightDubber Pro | 云端 TBDub | 原片，云端直接返回成片 |

只需要配音时，选「只换配音」保留原画面，或选「仅导出音频」下载 WAV。工作台会在上传到云端前显示预估积分。选择「先校对译文」时，先生成配音和字幕，确认译文后再同步口型。修改过的 Seed Audio 台词会以整份字幕重新提交，按整段重新报价。LightDubber Pro 支持试听和导出字幕，暂不支持改稿重配。

下载中断时，在原项目点「继续下载」，无需重新生成或付费。云端处理失败时，先核对原订单和预估积分，再点「重试原任务」。重试可能再次计费。

密钥仅保存在工作台服务的内存中，按浏览器会话隔离。断开连接、重启服务或闲置 8 小时后需要重新填写。远程运行时，建议通过 SSH 转发端口，用自己的浏览器连接。

<a id="setup"></a>

## 本地 GPU 安装前准备

在 Linux x86-64 上进入仓库根目录，运行 `ls lightdubber compose.yaml` 确认两个文件都在，再用 `nvidia-smi` 选择空闲的 GPU。

| 项目 | 配置与用量 |
| --- | --- |
| GPU | 测试使用单张 NVIDIA H200 141 GB，驱动版本为 580.126.09。[查看显存和耗时](verification.zh-CN.md)。使用 RTX 4090 等 24 GB 显卡可尝试[低显存模式](#low-vram)。 |
| 模型 | 默认权重约 61.65 GB。保留 `models/` 目录，重启时可直接复用。 |
| 磁盘 | 全新安装建议预留 150 GB，用于存放模型、依赖、下载缓存和短片中间文件。默认上传检查要求任务盘至少有 21 GiB 可用空间。长视频需要更多空间。 |
| 网络 | 安装时需要访问 Python 和 PyTorch 软件源、GitHub、Hugging Face、ModelScope 及 Google 文件服务。离线部署可在[另一台机器上下载权重](#downloads)。 |

**使用授权**　请确认你有权使用视频、肖像和声音。[InsightFace 公开权重](https://github.com/deepinsight/insightface#license)仅限非商业研究使用，商用前需另行取得授权或替换权重。各组件的许可条款见 [SAM Audio](https://huggingface.co/facebook/sam-audio-large-tv/blob/main/LICENSE)、[模型与代码来源](../SOURCES.json)和[第三方许可](../licenses/)。

[交给 AI Agent 安装与验收](agent-setup.zh-CN.md) · [分步安装和离线校验](#downloads)

<a id="local"></a>

## 用 Docker 启动

安装 Docker Engine、Compose v2、BuildKit 和 NVIDIA Container Toolkit，确认容器能访问 GPU。首次启动会构建镜像并下载模型，镜像内不含预装权重。

**可选配置**　默认使用宿主机的 GPU 0。在启动前运行 `export GPU_ID=1 WEB_PORT=18330`，即可改用 GPU 1 和主机端口 18330。容器内的 GPU 编号仍为 0。模型和输出目录可以通过 `MODEL_DIR`、`DUB_RUN_ROOT` 指定，两个变量都使用宿主机上的绝对路径。其他终端执行 Compose 命令时请沿用相同配置。

```bash
DUB_LOW_VRAM=1 docker compose up --build
```

另开一个终端，在仓库根目录运行 `docker compose ps`。状态变为 `healthy` 后，按[工作台图解](#workbench)试译视频，或运行下面的命令翻译示例。

远程部署时，在自己的电脑上运行 `ssh -N -L 18320:127.0.0.1:18320 user@host`。如果修改了主机端口，请同步调整转发命令和访问地址。

```bash
docker compose cp examples/dialogue.mp4 lightdubber:/app/outputs/dialogue.mp4
docker compose exec -T lightdubber ./lightdubber translate /app/outputs/dialogue.mp4 --to en
```

成片保存在宿主机的 `outputs/dialogue.en.mp4`。

- **停止或重启**　运行 `docker compose down` 停止服务，之后用 `docker compose up` 重新启动。模型和任务文件保存在宿主机的挂载目录。

<a id="native"></a>

## 在 Linux 上直接安装

先在仓库目录运行预检。以下示例使用 GPU 0。如果这张卡有人在用，把命令中的编号都换成空闲卡的编号。

```bash
./lightdubber check --preflight --gpu 0
./lightdubber setup --gpu 0
./lightdubber check --gpu 0
./lightdubber start --gpu 0 --low-vram
```

- **没有 sudo 权限**　用可写的目录安装。启动器可以用系统 Python 3.8，推理用独立的 Python 3.11。缺少 `uv` 时，安装脚本会下载并校验对应的 wheel。Debian 和 Ubuntu 缺少 SoX 时，脚本会尝试下载软件包并解压到 `.runtime/bin/`。两步都不改系统 Python，也不依赖 `ensurepip`。
- **预检**　`--preflight` 会检查显卡和驱动、端口、系统工具、可用空间和下载源。请先准备好 `ffprobe`、`curl`、`tar` 和 `sha256sum`。如果主机无法使用软件源，请看[离线安装](#downloads)。
- **安装**　`setup` 分别安装主程序、配音、翻译和口型环境，再下载模型。默认目录是 `.runtime/` 和 `models/`，可用 `DUB_RUNTIME`、`MODEL_DIR` 和 `DUB_RUN_ROOT` 分别指定环境、模型和输出目录。对同一目录重复执行会复用已安装的环境，`--refresh` 可重新检查依赖。
- **检查**　服务启动前运行 `check`。它逐个环境测试 CUDA 和关键依赖，读取示例的画面和声音、检测镜头并核对[权重清单](../configs/weights.json)。`WARN` 不阻止启动，`FAIL` 需要先处理。[查看诊断说明](troubleshooting.zh-CN.md)
- **启动**　保持这个终端打开。低显存模式会在收到任务后按需加载模型。按 Ctrl+C 停止服务。使用显存较大的 GPU 时，可以去掉 `--low-vram`。

打开[本地工作台](http://127.0.0.1:18320/)，按[图解](#workbench)试译一段视频。也可以保持服务运行，在另一个终端提交任务。

```bash
./lightdubber translate examples/dialogue.mp4 --to en --output outputs/dialogue.en.mp4
```

如果修改了 `PORT` 或 `DUB_RUNTIME`，请在两个终端使用相同的端口和安装目录。远程部署时，在自己的电脑上运行 `ssh -N -L 18320:127.0.0.1:18320 user@host`。

<a id="low-vram"></a>

## 单卡低显存模式

在单张 H200 上翻译这段 25 秒漫剧，低显存模式下实测峰值最低为 **19.4 GiB**。RTX 4090 等 24 GB 显卡可尝试以下配置。

完成原生安装和检查后，用下面的命令替换常规启动命令。如果服务已经启动，先按 Ctrl+C 停止。另开终端提交同一段视频。

```bash
./lightdubber start --gpu 0 --low-vram
```

工作台一次处理一条视频。翻译模型在配音期间可以把权重暂存到内存里。遇到配音太长的句子，改译时直接恢复模型。可用内存不足 32 GiB 或不支持暂存时，服务会按需重新加载模型。要关闭这项优化，在启动前设置 `DUB_REUSE_TRANSLATOR=0`。

低显存模式默认用 FP8 同步口型。首次运行时，CPU 会把公开的 TBDub Student 权重转换为 FP8，缓存在 `outputs/local/`，额外占用约 5.9 GiB 磁盘空间。后续任务直接使用缓存。

要对比 BF16 效果，停止服务后用以下命令重启。

```bash
./lightdubber start --gpu 0 --low-vram --lipsync-precision bf16
```

常规模式默认使用 BF16。切换口型精度不会改变语音编码器、VAE、512 × 512 的人脸区域或两步推理设置。整条流程的显存峰值可能出现在翻译阶段。

本地翻译和校对共用同一个低显存队列。视频长度、说话人数和其他进程占用都会影响实际显存需求。[查看 H200 实测数据](verification.zh-CN.md#low-vram)

## 查看成片与字幕

- **输出文件**　命令行会保存成片 `dialogue.en.mp4`、原文 `.source.txt` 和译文 `.translated.txt`。有字幕时还会导出 `.srt`。需要在网页继续校对时，用[一次性导入码](workbench.zh-CN.md#import)接着做。
- **保留原画面**　给 `translate` 加上 `--no-sync-lips` 即可只换音轨。只需要混音 WAV 时，使用 `--output-type audio`。
- **已有配音**　运行 `./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4`。混音应包含所需的音乐和环境声，多人对白的顺序和时间应与原片接近。成片时长取视频与音频中较短的一方。
- **核对口型**　查看任务目录中的 `output/report.json`。`video_mode` 为 `audio_only` 时，成片只替换了音轨。独立 `lipsync` 任务还会记录 `speaker_binding`。已有逐句时间码可参考[混音与字幕导入](services.zh-CN.md#soundtrack)。
- **检查画面**　口型模型处理 512 × 512 的人脸区域，合成时贴回原片，按原分辨率和 25 fps 导出。建议检查近景的嘴唇、下巴和贴回区域边缘。画外音、人脸遮挡或说话人不明确时，画面可能保持原样。

<a id="studio"></a>
<a id="workbench"></a>

## 试译第一段视频

打开[工作台](http://127.0.0.1:18320/)。左侧「漫剧配音」就是仓库自带的《草莓蛋糕》，点一下即可试译。也可以把自己的视频拖到右侧上传区。

![工作台首页，左侧是三段示例，右侧可以上传视频](assets/workbench-home.png)

选好目标语言后，点「直接翻译」生成成片。想先改台词，保留「配音并同步口型」，使用本地翻配，点「先校对译文」。修改多句后可以一起更新配音，也可以直接生成成片。

[跟着示例校对最后两句](workbench.zh-CN.md#review) · [切换翻配和口型服务](workbench.zh-CN.md#settings) · [下载视频和字幕](workbench.zh-CN.md#export)

<a id="api"></a>

## 按句调用外部翻译和语音服务

使用 Seed Audio 或云端 TBDub，可在[工作台](#cloud)连接 LightX2V API Key，或参考[任务 API 指南](dubbing-api.zh-CN.md)。下面的 `--backend api` 用于让本地工作台逐句调用外部翻译和语音服务。

TokenHub 接收对白和翻译上下文，LightX2V 语音服务接收参考音频与译文。两项服务均需要账号，可能产生费用。提交前请确认素材允许上传。语音识别、音频分离、人脸分析和口型同步仍在本地 GPU 上运行。

```bash
./lightdubber setup --backend api
./lightdubber check --backend api --gpu 0
export TRANSLATION_MODEL="替换为账号可用的完整模型 ID"
./lightdubber start --backend api --gpu 0
```

按终端提示输入 `TOKENHUB_API_KEY` 和 `LIGHTX2V_API_KEY`，请勿将密钥写入仓库。导入已有的 Seed Audio 译音请使用独立口型命令。其他翻译与语音服务、独立口型服务、FP8 和多卡配置见[服务说明](services.zh-CN.md)。

<a id="logs"></a>

## 常见问题与日志

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18320/healthz
```

`warming` 表示模型仍在加载，`ok` 表示可以提交任务。

- **Docker**　运行 `docker compose logs -f lightdubber` 查看日志。
- **原生安装**　先检查启动终端，再查看 `outputs/local/latest/` 下的 `translation.log`、`tbdub-18441.log` 和 `web.log`。API 模式将 `local` 换成 `api`。

<a id="downloads"></a>

## 分开安装依赖和模型

需要换下载源或中途断网时，只要重跑下载这一步。下面的设置适合带宽不稳定的服务器。

```bash
./lightdubber setup --packages-only --gpu 0
./lightdubber check --packages-only --gpu 0
./lightdubber setup --models-only --workers 1 --retries 5
./lightdubber check --models-only --offline
```

进度行显示校验通过的文件数、当前和总大小、正在处理的文件名。默认并行下载 2 个文件，每个文件失败后最多重试 3 次。下载中断后保留 `.part` 文件，再执行同一条命令。支持 Range 的源可断点续传。源不支持时，只重新下载当前文件。校验失败会列出具体文件，重新运行 `setup --models-only` 即可修复，无需清空目录。

| 网络条件 | 设置 |
| --- | --- |
| Python 软件源 | 将 `UV_DEFAULT_INDEX` 设为可信的 Python Simple 索引。安装脚本也会从这里获取指定版本的 uv，并校验 SHA-256。PyTorch 和源码包可能另有下载地址。 |
| 只有 Hugging Face 需要换源 | 设置 `HF_ENDPOINT`。其他站点仍走各自的下载地址。 |
| 统一 HTTP 镜像或本地目录 | 通过 `--mirror` 或 `DUB_MODEL_MIRROR` 指定根目录，子路径与[清单](../configs/weights.json)一致。 |
| 通过代理联网 | 在当前终端设置 `HTTPS_PROXY`，并设置 `NO_PROXY=127.0.0.1,localhost`。不要把代理密码写进仓库。 |
| 容器启动时下载 | 通过 Compose 设置 `DUB_DOWNLOAD_WORKERS`、`DUB_DOWNLOAD_RETRIES`、`HF_ENDPOINT` 或 `DUB_MODEL_MIRROR`。目录路径应在容器内可读。 |

### 离线安装

联网机器可以只运行 `setup --models-only`，无需 GPU。把校验过的 `models/` 复制到目标机。要从另一份本地模型目录补文件，运行 `./lightdubber setup --models-only --offline --mirror /path/to/models`，请替换最后的目录。

要离线安装依赖，还需准备同架构的 Python 3.11、系统工具和以下文件。可预设 `UV_PYTHON_INSTALL_DIR` 指向已有的 uv Python 目录。

- `DUB_PACKAGE_DIR` 指向本地软件包目录。`wheels/` 里放四个推理环境所需的 wheel、源码包和构建依赖。根目录放 `transformers-<版本号>.tar.gz` 与 `LightX2V-<版本号>.tar.gz`，版本号分别用 [requirements-unified.txt](../requirements-unified.txt) 和 [install.sh](../scripts/install.sh) 中的完整提交哈希。
- 如果 `PATH` 中缺少 `uv` 或 SoX，将 `DUB_TOOLS_DIR` 指向存放 [uv 0.10.8 wheel](../scripts/bootstrap.py) 和系统匹配的 SoX、libsox 及依赖包的目录。解压 `.deb` 需要 `dpkg-deb`。

```bash
./lightdubber check --preflight --offline --gpu 0
./lightdubber setup --offline --gpu 0
./lightdubber check --offline --gpu 0
```

[按症状排查](troubleshooting.zh-CN.md) · [提交脱敏诊断](troubleshooting.zh-CN.md#diagnostics)

<a id="operations"></a>

[运行记录](verification.zh-CN.md) · [多卡与进阶配置](services.zh-CN.md) · [原片和译片](demos/README.zh-CN.md)
