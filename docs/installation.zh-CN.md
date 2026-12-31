# 单卡安装与视频翻译

[返回首页](../README.zh-CN.md) · [English](installation.md) · [服务配置与多卡](services.zh-CN.md)

在 Linux 上部署 LightDubber，可以用 [Docker](#local)，也可以[直接安装](#native)。两种方式都能在本地完成翻译、配音和口型同步，无需 API Key。没有本地 GPU，可以使用[云端 API](dubbing-api.zh-CN.md#cloud) 或 [LightX2V Studio](https://x2v.light-ai.top/)。

下面用仓库自带的 [25 秒中文漫剧](../examples/dialogue.mp4)生成英文配音版。片中有多人对白、切镜和画外音，适合检查说话人和口型。你也可以换成已获授权的视频。

<a id="setup"></a>

## 安装前准备

在 Linux x86-64 上进入仓库根目录，运行 `ls lightdubber compose.yaml` 确认两个文件都在，再用 `nvidia-smi` 选择空闲的 GPU。

| 项目 | 配置与用量 |
| --- | --- |
| GPU | 测试使用单张 NVIDIA H200 141 GB，驱动版本为 580.126.09。[查看显存和耗时](verification.zh-CN.md)。使用 RTX 4090 等 24 GB 显卡可尝试[低显存模式](#low-vram)。 |
| 模型 | 默认权重约 61.65 GB。保留 `models/` 目录，重启时可直接复用。 |
| 磁盘 | 全新安装建议预留 150 GB，用于存放模型、依赖、下载缓存和短片中间文件。默认上传检查要求任务盘至少有 21 GiB 可用空间。长视频需要更多空间。 |
| 网络 | 安装时需要访问 Python 和 PyTorch 软件源、GitHub、Hugging Face、ModelScope 及 Google 文件服务。离线部署可在[另一台机器上下载权重](#downloads)。 |

**使用授权**　请确认你有权使用视频、肖像和声音。[InsightFace 公开权重](https://github.com/deepinsight/insightface#license)仅限非商业研究使用，商用前需另行取得授权或替换权重。各组件的许可条款见 [SAM Audio](https://huggingface.co/facebook/sam-audio-large-tv/blob/main/LICENSE)、[模型与代码来源](../SOURCES.json)和[第三方许可](../licenses/)。

<a id="local"></a>

## 用 Docker 启动

安装 Docker Engine、Compose v2、BuildKit 和 NVIDIA Container Toolkit，确认容器能访问 GPU。首次启动会构建镜像并下载模型，镜像内不含预装权重。

**可选配置**　默认使用宿主机的 GPU 0。在启动前运行 `export GPU_ID=1 WEB_PORT=18330`，即可改用 GPU 1 和主机端口 18330。容器内的 GPU 编号仍为 0。模型和输出目录可以通过 `MODEL_DIR`、`DUB_RUN_ROOT` 指定，两个变量都使用宿主机上的绝对路径。其他终端执行 Compose 命令时请沿用相同配置。

```bash
docker compose up --build
```

另开一个终端，在仓库根目录运行 `docker compose ps`。状态变为 `healthy` 后，打开[本地工作台](http://127.0.0.1:18320/)上传视频，或运行下面的命令翻译示例。

远程部署时，在自己的电脑上运行 `ssh -N -L 18320:127.0.0.1:18320 user@host`。如果修改了主机端口，请同步调整转发命令和访问地址。

```bash
docker compose cp examples/dialogue.mp4 lightdubber:/app/outputs/dialogue.mp4
docker compose exec -T lightdubber ./lightdubber translate /app/outputs/dialogue.mp4 --to en
```

成片保存在宿主机的 `outputs/dialogue.en.mp4`。

- **停止或重启**　运行 `docker compose down` 停止服务，之后用 `docker compose up` 重新启动。模型和任务文件保存在宿主机的挂载目录。
- **切换到 Studio**　权重下载完成后，先停止工作台，再运行 `docker compose run --rm --service-ports lightdubber start --ui studio`。

<a id="native"></a>

## 在 Linux 上直接安装

以下命令以 Ubuntu 为例。启动脚本使用系统 Python，推理环境使用 Python 3.11。已有的系统工具可以跳过，确保终端能找到 `uv`。

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip git curl unzip ffmpeg sox libsndfile1 libgl1 libglib2.0-0 build-essential
python3 -m venv .venv-bootstrap
.venv-bootstrap/bin/python -m pip install uv==0.10.8
export PATH="$PWD/.venv-bootstrap/bin:$PATH"
```

```bash
./lightdubber setup
./lightdubber check --gpu 0
./lightdubber start --gpu 0
```

- **安装**　`setup` 在 `.runtime/` 下分别安装主程序、Qwen3-TTS、vLLM 和 LightX2V，并下载包括 TBDub Student 在内的公开权重。
- **检查**　`check` 校验[模型文件](../configs/weights.json)，检查 GPU、可用端口和磁盘空间。请在启动前运行，以免服务占用待检查的端口。
- **启动**　`start` 在前台运行。正常重启时只检查文件大小，已下载的模型会继续使用。按 Ctrl+C 停止服务。

打开[本地工作台](http://127.0.0.1:18320/)，上传视频，在「翻译为」中选择英语，点击「开始翻译」。也可以保持服务运行，在另一个终端提交任务。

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

工作台一次处理一条视频。语音识别、音频分离、翻译、配音和口型同步按需加载各自的模型，每个阶段结束后释放显存。因此，工作台打开后，首个任务仍需要等待模型加载。配音超出原句时长时，还可能重新加载翻译模型来缩短台词。

低显存模式默认用 FP8 同步口型。首次运行时，CPU 会把公开的 TBDub Student 权重转换为 FP8，缓存在 `outputs/local/`，额外占用约 5.9 GiB 磁盘空间。后续任务直接使用缓存。

要对比 BF16 效果，停止服务后用以下命令重启。

```bash
./lightdubber start --gpu 0 --low-vram --lipsync-precision bf16
```

常规模式默认使用 BF16。切换口型精度不会改变语音编码器、VAE、512 × 512 的人脸区域或两步推理设置。整条流程的显存峰值可能出现在翻译阶段。

`--low-vram` 适用于全本地工作台。视频长度、说话人数和其他进程占用都会影响实际显存需求。[查看 H200 实测数据](verification.zh-CN.md#low-vram)

## 查看成片与字幕

- **输出文件**　命令行会保存成片 `dialogue.en.mp4`、原文 `.source.txt` 和译文 `.translated.txt`。有字幕时还会导出 `.srt`。网页和命令行使用独立的会话，请从提交任务的入口取回结果。
- **保留原画面**　给 `translate` 加上 `--no-sync-lips` 即可只换音轨。只需要混音 WAV 时，使用 `--output-type audio`。
- **已有配音**　运行 `./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4`。混音应包含所需的音乐和环境声，多人对白的顺序和时间应与原片接近。成片时长取视频与音频中较短的一方。
- **核对口型**　查看任务目录中的 `output/report.json`。`video_mode` 为 `audio_only` 时，成片只替换了音轨。独立 `lipsync` 任务还会记录 `speaker_binding`。已有逐句时间码可参考[混音与字幕导入](services.zh-CN.md#soundtrack)。
- **检查画面**　口型模型处理 512 × 512 的人脸区域，合成时贴回原片，按原分辨率和 25 fps 导出。建议检查近景的嘴唇、下巴和贴回区域边缘。画外音、人脸遮挡或说话人不明确时，画面可能保持原样。

<a id="studio"></a>

## 用本地编辑器校对台词

工作台和 Studio 分开保存任务。需要逐句校对时，首次上传就使用 Studio。原生安装的用户可先停止工作台，再运行以下命令。

```bash
./lightdubber start --ui studio --gpu 0
```

打开 [Studio](http://127.0.0.1:18320/studio)，在「输入视频」上传并保存原片，在「翻译台词」选择语言。运行到「编辑译文」后修改台词，再运行到配音节点试听。确认后运行输出节点生成成片。

如果选错了说话人，打开「绑定人物与台词」重新指定人物或标记画外音。详见[校对与局部重跑](studio.md#人工修改与局部重跑)。

<a id="api"></a>

## 按句调用外部翻译和语音服务

使用 Seed Audio 翻配或云端 TBDub 时，请按[任务 API 指南](dubbing-api.zh-CN.md)配置 LightX2V 密钥。下面的 `--backend api` 用于让本地工作台逐句调用外部翻译和语音服务。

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
- **原生安装**　先检查启动终端，再查看 `outputs/local/latest/` 下的 `translation.log`、`tbdub-18441.log` 和 `web.log`。API 模式将 `local` 换成 `api`，Studio 模式换成 `studio`。

<a id="downloads"></a>

| 问题 | 处理方法 |
| --- | --- |
| 下载中断或限流 | 重新运行 `./lightdubber setup --models-only`。如遇 Hugging Face 鉴权或限流，请用有读取权限的账号登录。已完成的文件会复用，未完成的大文件可能重新下载，请预留额外空间。 |
| 目标机不能直接下载模型 | 在联网机器完成 `./lightdubber setup` 后，按原目录复制 `models/` 里[清单](../configs/weights.json)列出的文件。目标机用 `./lightdubber setup --packages-only` 安装依赖，再运行 `./lightdubber check`。Docker 直接挂载准备好的目录。 |
| 文件校验失败 | 将报错文件移出模型目录后重新下载，保留其他已通过校验的文件。 |
| 端口被占用 | 默认端口为 `PORT=18320`、`TRANSLATION_PORT=18440`、`TBDUB_PORT=18441`、`TBDUB_METRIC_PORT=18442`。更换端口后，检查与启动命令都要使用新值。 |
| GPU 显存不足 | 检查其他进程占用，停止原服务，用 [`--low-vram`](#low-vram) 重新启动全本地工作台。 |
| 上传返回 507 | 检查实际任务目录所在的磁盘。`DUB_RUN_ROOT` 可指向另一块有足够空间的盘。 |
| 翻译或配音时报 `JSONDecodeError: Extra data` | 检查 `speech/translation_error_*.json`。舞台演讲示例中，模型为一段合并的发言返回了三个数组。[拆分发言后重试](services.zh-CN.md#separate)可解决该示例的问题。 |
| 任务中断 | 检查 `outputs/local/data/jobs/<id>/pipeline.log` 和同一任务的 `output/logs/`。反馈问题时请提供版本、显卡、出错阶段及脱敏日志，勿公开密钥、回执或未经授权的视频。 |

<a id="operations"></a>

[运行记录](verification.zh-CN.md) · [多卡与进阶配置](services.zh-CN.md) · [原片和译片](demos/README.zh-CN.md)
