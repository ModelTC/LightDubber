# 在自己的 GPU 上翻译第一段视频

[返回首页](../README.zh-CN.md) · [English](installation.md) · [服务配置与多卡](services.zh-CN.md)

本页适用于在本机运行模型。要把翻配和口型都交给平台，直接看[全云端命令](dubbing-api.zh-CN.md#cloud)，无需下载权重。只想上传视频可以使用 [LightX2V Studio 官网](https://x2v.light-ai.top/)。

先准备一条自己有权使用的视频。没有片源可以用仓库里的[草莓蛋糕](../examples/dialogue.mp4)。它长约 25 秒，有多人对话、反应镜头和画外音。这里把中文翻成英文，导出视频、原文和译文。

<a id="setup"></a>

## 准备机器

在 Linux x86-64 的仓库根目录操作。`ls lightdubber compose.yaml` 应该能看到两个文件。先运行 `nvidia-smi`，选一张空闲卡。两种安装方式选一种。

| 项目 | 准备什么 |
| --- | --- |
| 设备 | 单卡本地流程在 NVIDIA H200 141 GB 上测试，驱动 580.126.09。实际占用见[运行记录](verification.zh-CN.md)。其他卡的可用配置需另测。 |
| 模型 | 默认本地版清单约 61.65 GB。模型保存在 `models/`，重启时可以复用。 |
| 磁盘 | 全新安装建议预留 150 GB，含模型、依赖、下载缓存和短片中间文件。默认上传时数据盘至少还要有 21 GiB 可用空间。长视频会用更多空间。 |
| 下载 | 需要访问 Python 与 PyTorch 包源、GitHub、Hugging Face、ModelScope 及 Google 的模型和文件服务。受限网络可在另一台机器准备同一版模型，见[下载问题](#downloads)。 |

**使用范围**　只处理获得授权的影像和声音。代码、各模型和素材分别适用各自条款。[InsightFace](https://github.com/deepinsight/insightface#license) 的公开预训练权重有非商业研究限制，商业项目需先解决授权或替换相应模型。另请查阅 [SAM Audio 模型条款](https://huggingface.co/facebook/sam-audio-large-tv/blob/main/LICENSE)、[模型来源](../SOURCES.json)和[第三方许可](../licenses/)。

<a id="local"></a>

## 用 Docker 启动

需要 Docker Engine、Compose v2、BuildKit 和 NVIDIA Container Toolkit。先确认 Docker 能访问 GPU。仓库不提供预装权重的镜像。

```bash
docker compose up --build
```

首次运行会构建镜像并准备模型。默认把物理卡 0 映射到容器内的 0 号卡。要用物理卡 1、主机端口 18330，可以在启动前 `export GPU_ID=1 WEB_PORT=18330`。要把数据放到别的盘，提前设置 `MODEL_DIR` 和 `DUB_RUN_ROOT` 为主机上的绝对路径。后续 Compose 命令沿用同一个终端环境。

另开终端，在仓库根目录运行 `docker compose ps`。状态变为 `healthy` 后，打开[工作台](http://127.0.0.1:18320/)。改过主机端口就用新端口。部署在远程机器时，在本机执行 `ssh -N -L 18320:127.0.0.1:18320 user@host` 转发端口。可以在网页上传文件，也可以用下面的命令跑样片。

```bash
docker compose cp examples/dialogue.mp4 lightdubber:/app/outputs/dialogue.mp4
docker compose exec -T lightdubber ./lightdubber translate /app/outputs/dialogue.mp4 --to en
```

默认成片在主机的 `outputs/dialogue.en.mp4`。停止用 `docker compose down`，再次启动用 `docker compose up`。下载的模型与任务文件保留在主机挂载目录。需要切换到校对界面时，先关闭普通网页，再运行 `docker compose run --rm --service-ports lightdubber start --ui studio`。

<a id="native"></a>

## 直接在 Linux 安装

以 Ubuntu 为例，先安装系统工具并让 `uv` 出现在 PATH 里。已有工具可以跳过对应步骤。系统 Python 只负责启动，推理环境使用 Python 3.11。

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

`setup` 安装主程序、Qwen3-TTS、vLLM 和 LightX2V，分别放在 `.runtime/` 下。默认使用公开的 TBDub Student 权重。`check` 会重算[文件摘要](../configs/weights.json)，检查 GPU、端口和数据盘。请在启动前运行，服务启动后会占用这些端口。`start` 复用已有文件，正常重启只检查文件大小。命令默认前台运行，用 Ctrl+C 停止。

打开 [工作台](http://127.0.0.1:18320/)，上传视频，在「翻译为」选择英语，点「开始翻译」。也可以保持网页服务运行，在第二个终端提交。

```bash
./lightdubber translate examples/dialogue.mp4 --to en --output outputs/dialogue.en.mp4
```

自定义端口时，两个终端都要设置相同的 `PORT`。如果更换 `DUB_RUNTIME`，两个终端也要指向相同的安装目录。服务运行在远程 GPU 主机上时，可以从自己的电脑运行 `ssh -N -L 18320:127.0.0.1:18320 user@host`。

<a id="low-vram"></a>

## 单卡 24 GB 怎么启动

先按上面的方法完成原生安装和检查。把启动命令换成下面这条，另开终端提交同一段视频。

```bash
./lightdubber start --gpu 0 --low-vram
```

工作台一次处理一个视频。识别、分离、翻译、配音和对口型分阶段加载，上一阶段的模型会先退出。工作台能打开时，模型还没加载。配音放不进原来的时间段时，程序会重新加载翻译模型改写台词，耗时会增加。

低显存模式默认用 FP8 对口型。首次运行时，CPU 把公开的 TBDub Student 权重转换成 FP8，缓存在 `outputs/local/`，另需约 5.9 GiB 磁盘。后续启动会复用。

如需对比原始精度，停止服务后用下面的命令启动。

```bash
./lightdubber start --gpu 0 --low-vram --lipsync-precision bf16
```

常规启动默认用 BF16 对口型。两种精度共用原来的语音编码器和 VAE。两种模式都使用 512 × 512 的人脸区域，推理两步。整条流程的峰值可能出现在翻译阶段。

`--low-vram` 适用于全本地工作台。我们在 H200 上测了[显存和耗时](verification.zh-CN.md#low-vram)，尚未在 RTX 4090 上实测。长视频、多说话人和其他程序占用的显存都会影响可用余量。

## 看结果

- `dialogue.en.mp4` 是带译音的成片。`.source.txt` 和 `.translated.txt` 分别保存原文和译文。有字幕文件时，命令行还会导出 `.srt`。
- 给 `translate` 加 `--no-sync-lips` 可保留原画面并换音。只导出混音 WAV 时用 `--output-type audio`。网页与命令行各自持有任务会话，请在提交任务的入口取回结果。
- 有一条已经混好的译音，可以单独做口型。`./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4`。换成自己的混音路径，确保包括需要保留的音乐和环境声。多人对白的顺序和时间应与原片接近，输出取较短一方。
- 查看任务的 `output/report.json`。如果 `video_mode` 是 `audio_only`，说明只换了音轨。单独跑 `lipsync` 时还可以查看 `speaker_binding`。多人对白有时间轴时可以试[混音和逐句字幕](services.zh-CN.md#soundtrack)。
- 改过口型的片段用原片尺寸、25 fps 导出。人脸区域按 512 × 512 推理，贴回时读取原片像素。镜头中说话人不明确、被遮挡或在画外时，可能保留原画面。近景尤其要检查嘴唇、下巴和画面边缘。

<a id="studio"></a>

## 用本地编辑器校对台词

需要逐句校对时，第一次上传就选 Studio。普通网页与 Studio 各自保存任务。原生版先停止普通网页，再运行下面的命令。

```bash
./lightdubber start --ui studio --gpu 0
```

打开 [Studio](http://127.0.0.1:18320/studio)，在「输入视频」上传原片。运行到「编辑译文」，改词后先运行到配音节点试听，再运行输出节点。要改人物，把「绑定人物与台词」打开，检查说话人或标记画外音。见[校对和复跑](studio.md#人工修改与局部重跑)。

<a id="api"></a>

## 进阶配置 · 本地服务逐句调用外部模型

要用一个 LightX2V 密钥调用 Seed Audio 翻配或云端口型，请看[任务 API](dubbing-api.zh-CN.md)。这里的 `--backend api` 配置本地工作台的逐句翻译和语音合成。

可选。TokenHub 会收到对白和翻译上下文，LightX2V 语音服务会收到参考音频与译文。需要服务账号，可能产生费用。识别、分离、人脸分析和口型仍在本机执行，需要 GPU。请确认素材允许这样处理。

```bash
./lightdubber setup --backend api
./lightdubber check --backend api --gpu 0
export TRANSLATION_MODEL="替换为账号可用的完整模型 ID"
./lightdubber start --backend api --gpu 0
```

在终端按提示输入 `TOKENHUB_API_KEY` 与 `LIGHTX2V_API_KEY`，不要把密钥写入仓库。此模式与导入现成的 Seed Audio 译音分开使用。其他语音或翻译服务、已有的独立口型服务、FP8 及多卡配置见[服务说明](services.zh-CN.md)。

<a id="logs"></a>

## 出问题时从这里查

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18320/healthz
```

`warming` 表示模型还在加载，`ok` 表示可提交。容器看 `docker compose logs -f lightdubber`。原生版先看启动命令输出，再看 `outputs/local/latest/` 下的 `translation.log`、`tbdub-18441.log` 和 `web.log`。API 模式将 `local` 换成 `api`，Studio 换成 `studio`。

<a id="downloads"></a>

| 现象 | 怎么处理 |
| --- | --- |
| 下载中断或限流 | 重新运行 `./lightdubber setup --models-only`。遇到 Hugging Face 限流或鉴权要求时，用有读取权限的账号登录。已完成的文件可以复用。我们测试时，重启进程后未下完的大文件从头下载，需预留额外空间。 |
| 目标机不能直接下载模型 | 在联网机器完成 `./lightdubber setup` 后，按原目录复制 `models/` 里[清单](../configs/weights.json)列出的文件。目标机用 `./lightdubber setup --packages-only` 安装依赖，再运行 `./lightdubber check`。Docker 直接挂载准备好的目录。 |
| 校验失败 | 将报错的那个文件移出模型目录再重试下载。不要清空其他已校验文件。 |
| 检查端口被占用 | 默认 `PORT=18320`、`TRANSLATION_PORT=18440`、`TBDUB_PORT=18441`、`TBDUB_METRIC_PORT=18442`。检查和启动时都使用新值。 |
| GPU 显存不足 | 检查其他进程占用，停止原服务，用 [`--low-vram`](#low-vram) 重新启动全本地工作台。 |
| 上传返回 507 | 检查实际任务目录所在的磁盘。`DUB_RUN_ROOT` 可指向另一块有足够空间的盘。 |
| 翻译与配音时报 `JSONDecodeError: Extra data` | 在本地看 `speech/translation_error_*.json`。演讲样片中，一段合并的发言返回了三个数组。[拆开发言再跑](services.zh-CN.md#separate)解决了这个样例。 |
| 出片中断 | 查看 `outputs/local/data/jobs/<id>/pipeline.log` 及同一任务的 `output/logs/`。报告问题时附运行版本、显卡、报错阶段和脱敏日志，不要贴密钥、回执和未授权片源。 |

<a id="operations"></a>

[运行记录](verification.zh-CN.md) · [多卡与进阶配置](services.zh-CN.md) · [原片和译片](demos/README.zh-CN.md)
