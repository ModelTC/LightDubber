---
name: deploy-lightdubber-l40s
description: 在 Linux 的八张 NVIDIA L40S 上部署或更新 LightDubber 译制 API，使用 TokenHub 翻译、本地 Qwen3-TTS、LightX2V TBDub 和预制 FP8 权重。用于准备环境与模型、选择每卡一个 worker 或八卡一个 SP worker、自动选择空闲 API、提交和验收成片。
---

# 在八张 L40S 上部署 LightDubber

每个服务默认有 4 个任务槽，可用 `DUB_JOBS_PER_GPU` 调整。单卡默认开启低显存模式，设置 `DUB_LOW_VRAM=0` 可关闭。每个视频依次执行预处理、语音识别、说话人定位、对白分离、翻译与本地配音、口型渲染和合成。两种拓扑共用模型目录、HTTP 接口和客户端。

| 部署方式 | 默认任务槽数 | 业务端口（使用卡 0–7） | 口型渲染 |
| --- | ---: | --- | --- |
| 8 个单卡 worker | 32 | 18320–18327 | 每条视频在自己的卡上顺序处理各窗口 |
| 1 个八卡 SP worker | 4 | 18320 | 八卡协同处理同一个 TBDub 窗口，窗口之间依次传递运动状态 |

**拓扑选择。** 批量译制优先用八个单卡 worker。本机同时投递 8 条 2 秒视频，全部完成耗时 36.32 秒，SP8 为 202.74 秒。当单段口型延迟优先且八卡空闲时可选 SP8，固定 125 帧口型请求从 10.11 秒降至 8.45 秒。11.2 秒整片的单卡与 SP8 端到端耗时分别为 74.56 秒和 76.68 秒。[测试输入、计时范围与精度](../../../docs/local-precision.md#八张-l40s-上的部署对照)

业务端口按 worker 首卡编号 `g` 取 `18320 + g`，内部 TBDub 服务端口取 `18441 + 2*g`。两个 API 默认绑定 `127.0.0.1`，LightX2V 指标服务使用紧邻的下一个端口。

已有 LightX2V CUDA 12.8 环境可直接进入下一节。从裸机使用 Docker 时，可在用于存放两仓、模型与成片的宿主目录启动官方镜像。下例将八个业务端口映射到宿主机回环地址，口型和指标端口留在容器网络。在后续步骤和自动选卡的客户端终端中使用同一个容器；另开终端用 `docker exec -it lightdubber-l40s bash`。[官方镜像与环境安装](https://lightx2v-en.readthedocs.io/en/latest/getting_started/quickstart.html)

```bash
docker run -dit --name lightdubber-l40s --gpus all --ipc=host \
  -e HOST=0.0.0.0 -p 127.0.0.1:18320-18327:18320-18327 \
  -v "$PWD:/workspace" -w /workspace --entrypoint /bin/bash lightx2v/lightx2v:26011201-cu128
docker exec -it lightdubber-l40s bash
```

## 获取和更新两个仓库

新部署时，在同一个工作目录下克隆两个仓库的 `main`。LightDubber 启动口型服务时会从指定的 LightX2V 工作树直接导入代码。

```bash
git clone --branch main https://github.com/ModelTC/LightX2V.git
git clone --branch main https://github.com/ModelTC/LightDubber.git
cd LightDubber
export LIGHTX2V_PATH="$(cd ../LightX2V && pwd)"
```

已有部署时，先暂停提交端的新请求，等已提交任务全部进入终态。在运行部署命令的终端按 Ctrl+C，等启动器退出、shell 提示符返回，再从 LightDubber 根目录更新两个跟踪 `main` 的部署副本。

```bash
export LIGHTX2V_PATH="${LIGHTX2V_PATH:-$(cd ../LightX2V && pwd)}"
git -C "$LIGHTX2V_PATH" pull --ff-only origin main
git pull --ff-only origin main
git -C "$LIGHTX2V_PATH" rev-parse HEAD
git rev-parse HEAD
```

LightDubber 版本应包含 `scripts/serve_gpu.py --sp-gpus` 和 `scripts/serve_gpus.sh`，LightX2V 的 TBDub 应支持从相邻的 `hubert/` 和 `wan-vae/` 加载权重，以及按序列分片运行口型条件层。如果缺少启动器或加载时仍查找旧布局，核对上述两个提交与发布分支。

## 准备运行环境

当前部署使用 Python 3.11、PyTorch 2.8.0+cu128、SageAttention 2 和 Triton。系统 PATH 需要包含 `git`、`uv`、`ffmpeg`、`ffprobe`、`sox`、`curl`、`unzip`。Ubuntu 容器缺少 SoX 时可执行 `apt-get update && apt-get install -y sox`。

首次安装时，从 LightDubber 根目录创建三个环境并安装依赖。三个解释器可共享基座的 CUDA 算子，主程序和 Qwen3-TTS 分别安装各自兼容的 Transformers。已有可运行的 LightX2V 解释器可直接设为 `TBDUB_PYTHON` 并复用其口型依赖。

```bash
nvidia-smi --query-gpu=index,name,memory.total --format=csv
python -m venv --system-site-packages .venv .venv-tts .venv-tbdub
bash scripts/install.sh --tts local
export TBDUB_PYTHON="$PWD/.venv-tbdub/bin/python"
"$TBDUB_PYTHON" -m pip install -e "${LIGHTX2V_PATH}[tbdub]" \
  'torch==2.8.0+cu128' 'torchvision==0.23.0+cu128' 'torchaudio==2.8.0+cu128' \
  scikit-image==0.25.2 pillow-heif==1.9.0
"$TBDUB_PYTHON" -c 'import torch, triton, flashinfer; from sageattention import sageattn; print(torch.__version__, torch.cuda.device_count())'
```

单卡和序列并行共用 [TBDub 配置](../../../configs/tbdub_fp8_l40s.json)。确认 LightX2V 支持 `fp8-triton`，并将自定义配置中的 `dit_quant_scheme` 和 `tbdub_projection_scheme` 都设为 `fp8-triton`。主程序和本地 TTS 仍可通过 `SGL_KERNEL_WHEEL` 安装匹配的 SGL 内核。

## 下载模型

两种拓扑共读一份权重。可把 `MODEL_DIR` 和 `DUB_RUN_ROOT` 设到本地 NVMe 的绝对路径。默认创建上传时对运行卷的剩余空间要求为 21 GiB，需另外给八个在途视频和中间文件留足空间。模型包在 Hugging Face 发布后，运行以下命令。需要鉴权时用具有读取权限的账号登录 `hf`。

```bash
export MODEL_DIR="${MODEL_DIR:-$PWD/models}"
export DUB_FP8_DIR="${DUB_FP8_DIR:-$MODEL_DIR/fp8-hub}"
export DUB_RUN_ROOT="${DUB_RUN_ROOT:-$PWD/outputs}"
bash scripts/download_models.sh worker
```

脚本把约 17 GiB 的主包下载到 `DUB_FP8_DIR`，其中 ASR、对齐、说话人分段、SAM-Audio、Qwen3-TTS、LoCoNet、HuBERT、TBDub 和 Wan VAE 各有一个 `model.safetensors`。同目录的配置、分词器、SAM 的 `t5-base/` 和 `tbdub/face_landmarker.task` 都用于推理。脚本还会把 S3FD 和 InsightFace 下载到 `MODEL_DIR`。从已有机器迁移时，复制完整主包，以及 `talknet/sfd_face.pth`、`insightface/buffalo_l/det_10g.onnx` 和 `insightface/buffalo_l/w600k_r50.onnx`，即可直接加载。[Hugging Face 模型仓库](https://huggingface.co/lightx2v/LightDubber)

## 启动与验收

设置 TokenHub 的翻译凭据。已由环境注入密钥时可以直接执行检查命令；也支持 LightDubber 上级目录的私有 `key` 文件，格式为一行 `tokenhub <密钥>`。如需选用账号下的其他模型，通过 `TRANSLATION_MODEL` 设置完整模型 ID。检查命令会实际提交一条短句。需要断开终端后持续运行时，可在 tmux 会话中执行这一节。

```bash
if [[ -z ${TOKENHUB_API_KEY:-} && ! -r ../key ]]; then
  read -rsp 'TokenHub API key: ' TOKENHUB_API_KEY
  echo
  export TOKENHUB_API_KEY
fi
.venv/bin/python -m scripts.serve_gpu --gpu 0 --check-translation
```

**八个单卡 worker。** 在同一终端前台启动服务。单卡试运行可把 `DUB_GPUS` 改为 `0`。

```bash
export DUB_GPUS=0,1,2,3,4,5,6,7
bash scripts/serve_gpus.sh
```

**使用云端音色克隆。** 在私有服务环境中设置 `LIGHTX2V_API_KEY`，
自定义服务地址时设置 HTTPS 的 `LIGHTX2V_BASE_URL`。客户端通过 LightX2V API 为各角色创建音色，
再使用目标语言生成译音。识别、分人、对白分离和 TBDub 仍在本地运行。
此模式无需 `.venv-tts` 和本地 Qwen3-TTS 权重。

```bash
DUB_GPUS=0 bash scripts/serve_gpus.sh --tts-backend lightx2v
```

**一个八卡 SP worker。** 两种拓扑占用同一组卡。切换前暂停新提交，在另一终端检查当前队列。以下命令在服务已启动过的各卡上以只读方式统计排队与运行中的任务，全部为零后，在原启动终端按 Ctrl+C，等启动器退出。

```bash
.venv/bin/python - <<'PY'
import os, sqlite3
from pathlib import Path

root = Path(os.environ.get("DUB_RUN_ROOT", "outputs")) / "gpu-workers"
for path in sorted(root.glob("gpu*/data/queue.sqlite3")):
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        count, = db.execute("SELECT count(*) FROM jobs WHERE status IN ('queued', 'running')").fetchone()
    print(path.parent.parent.name, count)
PY
```

使用和单卡部署相同的 `DUB_RUN_ROOT`，卡 0 上已有任务记录仍可从它的端口读取。在 LightDubber 根目录运行以下命令。

```bash
export DUB_GPUS=0
.venv/bin/python -m scripts.serve_gpu --sp-gpus 0,1,2,3,4,5,6,7
```

`--sp-gpus` 的第一张卡承载业务流水线，包括识别、分离、人物定位和本地 Qwen3-TTS。TBDub 通过 torchrun 启动 8 个 rank，24 个注意力头使用 Ulysses 序列并行，PCIe 卡间采用 FP8 all-to-all。最终 VAE 解码和成片写入由主 rank 完成。此时客户端设置 `DUB_GPUS=0`，只探测一个业务端口。若显式指定 `--api http://127.0.0.1:18320`，多条请求会进入这一个服务的队列。

首次模型加载、图捕获和编译需要时间。在另一个终端进入同一环境的 LightDubber 根目录，沿用相同的 `DUB_GPUS` 与 `DUB_PORT_BASE` 设置。检查所选卡，全部返回 `ok`、所有任务槽就绪 后再提交。

```bash
.venv/bin/python - <<'PY'
import json, os
from urllib.request import ProxyHandler, build_opener

local = build_opener(ProxyHandler({}))
base = int(os.getenv("DUB_PORT_BASE", "18320"))
for gpu in map(int, os.getenv("DUB_GPUS", "0,1,2,3,4,5,6,7").split(",")):
    with local.open(f"http://127.0.0.1:{base + gpu}/healthz", timeout=5) as response:
        h = json.load(response)
    print(gpu, base + gpu, h["status"], h["ready_workers"], h["busy_workers"])
    assert h["status"] == "ok" and h["model_gpus"] == [gpu]
    assert h["total_workers"] == h["ready_workers"] == int(os.getenv("DUB_JOBS_PER_GPU", "4"))
PY
```

`healthz.model_gpus` 显示业务模型所在的首卡。SP 模式还可在首卡的 `latest/tbdub-sp.json` 中检查 `parallel.seq_p_size` 为 8，并检查同目录 TBDub 日志中各 rank 的启动状态。遇到连接拒绝或 `warming` 时，查看启动终端和 `$DUB_RUN_ROOT/gpu-workers/gpu<N>/latest/` 中的 `web.log`、`tbdub-<端口>.log`，预热完成后重试。自定义业务起始端口用 `DUB_PORT_BASE`，服务和客户端应使用相同的值。

## 自动提交视频

单个视频在服务所在主机运行客户端。新开终端后先进入 `LightDubber/`，如启动时修改了 `DUB_GPUS` 或 `DUB_PORT_BASE`，在此终端也导出相同设置。省略 `--api` 会自动选择空闲 worker；指定 `--api http://127.0.0.1:18322` 会直接投到 GPU 2 的队列。上传、提交、轮询和下载都经过同一业务端口、同一 HTTP 会话。

```bash
.venv/bin/python scripts/dub_video.py --source input.mp4 \
  --target-language en --output outputs/example/final.mp4
```

本机测试可将 `--source` 换成 `../翻译测试case/3af56437-33ba-4fb9-b24e-eee2d33f666f-output_video.mp4`，用 `--target-language ja` 生成日语配音和口型。

多视频可直接用同一客户端函数并发提交。以下示例将 `inputs/` 下的 MP4 译成英语，每个输入各用一个结果目录，最多同时处理八个。同一 Linux 网络命名空间中的自动提交会先预留一个空闲任务槽，再上传视频。全部占用时，新调用等待任务槽释放，选卡和等待任务完成共用 `--timeout` 的预算，默认 14,400 秒。如果所有端口都未就绪，先按上一节检查服务。

```bash
.venv/bin/python - <<'PY'
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from scripts.dub_video import dub_video

def translate(video):
    return dub_video(video, "en", Path("outputs/batch") / video.name / "final.mp4")

videos = sorted(Path("inputs").glob("*.mp4"))
if not videos:
    raise SystemExit("请将待译视频放入 inputs/，文件扩展名使用 .mp4")
with ThreadPoolExecutor(max_workers=8) as pool:
    for output in pool.map(translate, videos):
        print(output, flush=True)
PY
```

输入支持 11 种语言，可自动识别，也可用 `--source-language` 指定。目标语言由翻译和本地 Qwen3-TTS 共同支持，共 10 种。服务的 `GET /api/bootstrap` 提供 `source_languages` 和 `languages`（配音目标）。[语种表](../../../README.zh-CN.md#语言支持)

客户端导出译制视频、`*.source.txt` 和 `*.translated.txt`。服务端成功任务的 `gpu<N>/data/jobs/<id>/output/` 保留 `original.<ext>`、成片、`source.txt` 和 `translated.txt`。用 `ffprobe` 核对成片轨道和时长；任务状态的 `stage_seconds`、`speech_timings` 可用于核对各阶段耗时和实际 TTS 批次。[实测记录](../../../docs/local-precision.md)

```bash
ffprobe -v error -show_entries stream=codec_type,codec_name:format=duration -of json outputs/example/final.mp4
wc -l outputs/example/final.source.txt outputs/example/final.translated.txt
```
