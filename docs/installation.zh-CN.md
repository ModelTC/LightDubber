# 安装和启动 LightDubber

[项目首页](../README.zh-CN.md) · [English](installation.md)

| 我要做什么 | 启动模式 | 浏览器地址 |
| --- | --- | --- |
| 上传视频，用本地模型自动翻译、配音 | [本地一键网页](#local) | `http://127.0.0.1:18320/` |
| 上传视频，调用 TokenHub 翻译、LightX2V API 克隆音色和配音 | [API 一键网页](#api) | `http://127.0.0.1:18320/` |
| 查看中间结果，手动改台词、时间和人脸，再局部重跑 | [Studio 节点画布](#studio) | `http://127.0.0.1:18321/studio` |

本地和 API 模式使用同一个一键网页。Studio 指 LightDubber 的节点编辑器，可选择任一种模型配置。LightX2V API 是提供 Fish S2 Pro 克隆和语音合成的云服务。

<a id="setup"></a>

## 首次安装

在装有 CUDA GPU、FFmpeg（含 `ffprobe`）、`curl`、`unzip` 和 `uv` 的 Linux 机器上，从 LightDubber 仓库根目录执行。已经安装依赖、下载权重的机器可直接使用下面的环境变量和启动命令。

先指定模型、口型服务环境和数据盘。将示例中的 `/path/to/...` 换成实际路径。LightX2V 需安装支持 TBDub 的版本，其 Python 环境需要 `scikit-image`。TBDub 通过绝对路径读取视频裁剪和音频，LightDubber 与 LightX2V 进程都需要能访问这些路径。[LightX2V 安装说明](https://github.com/ModelTC/LightX2V)

```bash
export MODEL_DIR="$PWD/models"
export LIGHTX2V_PATH="/path/to/LightX2V"
export TBDUB_PYTHON="/path/to/lightx2v-env/bin/python"
export DUB_RUN_ROOT="$PWD/outputs"
```

按使用的模型选择一组安装命令。Studio 同样按其翻译和 TTS 所用的模型安装。若使用已有权重，`MODEL_DIR` 指向包含 `tbdub/`、`loconet/` 等目录的上一级。

**本地翻译和配音**。安装器准备主环境、LightLLM 和 Qwen3-TTS 所需的各自环境。

```bash
bash scripts/install.sh --translation lightllm
bash scripts/download_models.sh all
```

**API 翻译和配音**。本机仍运行识别、对齐、说话人和人脸分析、音频分离及口型编辑。下载这三个模型组即可。

```bash
bash scripts/install.sh --tts api
for group in core recognition sam-audio; do
  bash scripts/download_models.sh "$group"
done
```

使用现有 Python 环境时可以设置 `DUB_PYTHON`（主环境）、`LIGHTLLM_PYTHON`（本地翻译）、`TTS_PYTHON`（本地配音）。模型下载器也使用 `DUB_PYTHON`。权重下载来源见 [SOURCES.json](../SOURCES.json)。

<a id="local"></a>

## 1. 启动本地一键网页

以下示例使用 GPU 0 运行 LightLLM 上的 Qwen3.5-9B，GPU 1 运行 TBDub，GPU 2 运行视频任务。普通网页把 GPU 2 加入共享模型池，Qwen3-TTS 默认按最多四句微批调用。根据机器的空闲卡号修改分配。

```bash
TRANSLATION_GPU=0 TBDUB_GPUS=1 DUB_GPUS=2 bash scripts/serve.sh local
```

启动器生成配置、启动模型服务，等待网页 worker 预热完成后打印入口。在浏览器打开 `http://127.0.0.1:18320/`，上传视频、选择目标语言并提交。

<details>
<summary>复用已分别启动的模型服务，包括跨容器部署</summary>

示例使用共享宿主机网络或共享网络命名空间的容器。每个终端都从 LightDubber 仓库根目录执行，并按「首次安装」设置该容器中的模型路径。网页与 TBDub 容器需将中间视频和音频挂载到相同绝对路径。已有模型服务时，直接从第 3 步开始。

**第 1 步 · 翻译容器。** 设置 `MODEL_DIR`，将 `LIGHTLLM_PYTHON` 指向该容器的 LightLLM 环境。

```bash
GPU_ID=0 PORT=18440 MODEL_PATH="$MODEL_DIR/Qwen3.5-9B" MODEL_NAME=qwen35-dubbing \
  LIGHTLLM_PYTHON="${LIGHTLLM_PYTHON:-$PWD/.venv-lightllm/bin/python}" \
  bash scripts/serve_translation.sh
```

**第 2 步 · 口型容器。** 在当前终端导出 `MODEL_DIR`、`LIGHTX2V_PATH` 和 `TBDUB_PYTHON`，启动 TBDub。

```bash
GPU_ID=1 PORT=18441 METRIC_PORT=18442 MODEL_PATH="$MODEL_DIR/tbdub" \
  PYTHON_BIN="$TBDUB_PYTHON" CONFIG_PATH="$PWD/configs/tbdub_server.json" \
  bash scripts/serve_lipsync.sh
```

**第 3 步 · 网页容器。** 在第三个终端检查模型列表包含 `qwen35-dubbing`、TBDub 返回 `ok`。首次生成配置后启动一键网页。

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18440/v1/models
curl --noproxy '*' -fsS http://127.0.0.1:18441/health

mkdir -p outputs/attached
"${DUB_PYTHON:-$PWD/.venv/bin/python}" scripts/configure.py --models "$MODEL_DIR" \
  --translation-backend lightllm --translation-url http://127.0.0.1:18440/v1 \
  --translation-model qwen35-dubbing --tts-backend qwen3tts \
  --tts-python "${TTS_PYTHON:-$PWD/.venv-tts/bin/python}" --output outputs/attached/config.json
DUB_GPUS=2 bash scripts/serve.sh local --config "$PWD/outputs/attached/config.json"
```

如要只开画布，执行 `DUB_GPUS=2 bash scripts/serve.sh studio --config "$PWD/outputs/attached/config.json"`。同时打开两个网页时，分别指定空闲的任务 GPU。翻译和口型服务的日志显示在各自的终端，每个服务都可在其启动终端按 `Ctrl+C` 停止。

</details>

<a id="api"></a>

## 2. 启动 API 一键网页

```bash
export TRANSLATION_MODEL="deepseek-v4-1-flash-261017/huoshan_L/huoshan"
TBDUB_GPUS=1 DUB_GPUS=2 bash scripts/serve.sh api
```

在终端提示时分别输入 `TOKENHUB_API_KEY` 和 `LIGHTX2V_API_KEY`，输入时无回显。在非交互式部署中，通过服务进程的环境注入这两个变量。TokenHub 接收原文和翻译上下文，LightX2V API 接收说话人的参考音频和译文。说话人分析、对白分离、口型计算和混音留在本机。服务就绪后打开 `http://127.0.0.1:18320/`。

启动前须设置 `TRANSLATION_MODEL`。示例为带渠道后缀的模型 ID，请换成你的 TokenHub 账号有权使用的完整名称。下列命令会实际翻译一句话，验证密钥与模型。

```bash
bash scripts/serve.sh api --check-translation
```

独立对口型与译制共用 Worker。上传视频和完整目标音轨，成片按两者中较短的时长生成。多人素材会分析原片说话人与人脸轨迹，再按两条音轨的对白时间重合度绑定新声音。请让新配音沿用原对白的顺序和时间。只有绑定明确且选中人物可见的片段会编辑嘴型。混音中两人同时说话的片段保留原画。单人素材可以直接使用新配音。原片没有对白时，多人素材也可自动绑定第一个稳定且单独出镜的人，后续继续跟踪同一人。绑定人物离开画面时保留原画，开场人物无法区分时需要选择说话人。推理在同一镜头内连续处理，每窗最长 15 秒，成片使用目标音轨。

实际修改口型的成片统一以 25fps 交付，与 TBDub 上游的推理、写出时间轴一致，不再转回 30fps。原视频按时间重采样为 25fps，保留原分辨率；合成读取原始解码像素，只应用人脸区域的变化，避免使用低清预览作底片。工作视频使用无损 H.264，最终采用上游的 CRF 10／medium／yuv420p，只编码一次视频，再复制视频流封装音频。沿用 Lab 颜色匹配和空间边缘羽化。仅替换音频、未修改画面时仍保留原帧率，并在没有丢弃原帧时直接复制视频流。模型仍以 512×512 人脸区域推理，重绘区域不能保证与原片无损一致。

参考 / Reference: [TBDub output and paste-back](https://github.com/TaoLiveAIGC/TBDub/blob/19e18e4ba8e2a19e6716cb38110ee2de1dae9bb3/video_utils.py#L198-L250).

```bash
python scripts/dub_video.py --api http://127.0.0.1:18320 --output-mode lipsync \
  --source input.mp4 --target-audio voice.wav --output synced.mp4
```

### 换用其他 API

使用 DeepSeek、OpenAI 等兼容服务时，在配置里指定 API 基础地址、模型 ID，以及保存密钥的**环境变量名**。配音后端可用 `lightx2v` 做音色克隆，或用 `openai_compatible` 选择预设音色。用自己的配置启动网页时，应先启动配置所指向的 TBDub 口型服务。例如先在服务端环境中设置翻译服务的 `LLM_BASE_URL`、`LLM_MODEL_ID` 和私有密钥 `LIGHTDUBBER_LLM_API_KEY`，再设置配音服务的 `LIGHTX2V_API_KEY`。

```bash
.venv/bin/python scripts/configure.py --models "$MODEL_DIR" \
  --translation-backend openai_compatible --translation-url "$LLM_BASE_URL" \
  --translation-model "$LLM_MODEL_ID" --translation-api-key-env LIGHTDUBBER_LLM_API_KEY \
  --tts-backend lightx2v --tts-api-key-env LIGHTX2V_API_KEY --output config.local.json
DUB_GPUS=2 bash scripts/serve.sh api --config "$PWD/config.local.json"
```

<a id="studio"></a>

## 3. 启动 Studio 节点画布

选择一条命令。使用 API 时，先按上一节设置 `TRANSLATION_MODEL`。画布有独立的任务队列和工作流数据，每种方式的入口均为 `http://127.0.0.1:18321/studio`。

| 要使用的模型 | 启动命令 |
| --- | --- |
| 本地 LightLLM、Qwen3-TTS 和 TBDub | `TRANSLATION_GPU=0 TBDUB_GPUS=1 DUB_GPUS=2 bash scripts/serve.sh studio` |
| TokenHub、LightX2V API 和本地 TBDub | `TBDUB_GPUS=1 DUB_GPUS=2 bash scripts/serve.sh studio --backend api` |
| 复用正在运行的模型服务，例如本地一键网页启动的服务 | `DUB_GPUS=3 bash scripts/serve.sh studio --config "$DUB_RUN_ROOT/local/latest/config.json"` |

同机同时开启一键网页和画布时，使用最后一种方式，并为画布选择空闲的任务 GPU。复用 API 服务时，配置文件改为 `"$DUB_RUN_ROOT/api/latest/config.json"`，并在画布进程的环境中设置配置所引用的凭据。保持提供模型服务的进程运行。一键网页通过 `--config` 复用服务时，LightLLM/vLLM 加 Qwen3-TTS 选 `local`，云端翻译和配音选 `api`。Studio 也能复用混合配置，例如 API 翻译加本地 Qwen3-TTS。画布进入后可先选择「绑定人物与台词」并点击「运行至此」，检查人物和台词，再运行下游。[画布使用与人工校正](studio.md)

<a id="operations"></a>

### 单卡低显存模式

单卡默认开启低显存模式。例如使用外部翻译和配音服务时，先按上文配置凭据和模型路径，再执行 `python -m scripts.serve_gpu --gpu 0 --tts-backend lightx2v`。请使用支持 TBDub 分块解码和 `fp8-triton` 的 LightX2V 版本。

单卡和序列并行共用 [TBDub FP8 配置](../configs/tbdub_fp8_l40s.json)。如有自定义配置，将 `dit_quant_scheme` 和 `tbdub_projection_scheme` 都设为 `fp8-triton`，然后重启 TBDub。已有 FP8 权重可继续使用。

人声分离期间，识别模型的音频编码器和时间对齐模型暂存到内存，ASR 解码器保留在 GPU 上。分离和口型渲染错峰运行，口型解码分块保留时序状态。设置 `DUB_LOW_VRAM=0` 关闭，设为 `1` 开启。命令行的 `--low-vram` 和 `--no-low-vram` 优先。普通启动脚本在分析和 TBDub 共用同一张卡时也默认开启。

手动分开启动分析和渲染进程时，给两端设置相同的 `DUB_VRAM_LOCK` 绝对文件路径。两端须能对同一个文件加排他锁，每张卡使用不同文件。不要与多卡序列并行混用。本地 TTS 仍需单独预留显存。

## 多卡、公网与停止

- **任务并发。** 普通网页的 `DUB_GPUS=2,3` 建立两张卡的共享模型池，并开启八个视频任务槽。识别、视觉、分离、TTS 微批和目标语音对齐按 FIFO 排到空闲卡；翻译请求、口型 HTTP 等待和编码不占模型执行槽。每个模型进程串行执行，避免同一份模型被多线程同时调用。Studio 仍按工作流分配 GPU。
- **口型并发。** `TBDUB_GPUS=6,7` 开两个相同权重的 TBDub 副本。一个或多个视频的口型片段都可分配给空闲副本，生成结果按原时间线排列。默认两个副本的服务/指标端口分别为 18441/18442、18443/18444。本地翻译默认监听 18440。需要换端口时，`PORT` 指定网页端口，`TRANSLATION_PORT` 指定本地翻译端口，`TBDUB_PORT` 和 `TBDUB_METRIC_PORT` 指定第一个副本的服务和指标端口。
- **公网访问。** 在启动命令末尾加 `--public`，终端会打印本次的 HTTPS 入口。默认使用 `cloudflared`，将它放入 PATH 或设置 `CLOUDFLARED_BIN`。已有 tunnl 配置时设置 `PUBLIC_TUNNEL=tunnl`、`TUNNL_KEY` 和 `TUNNL_KNOWN_HOSTS`。临时链接可供其他人使用，API 费用记入启动服务的账号。
- **停止。** 在启动终端按 `Ctrl+C`。启动器会关闭本次启动的网页、模型服务和隧道。使用 `--config` 连接的已有模型服务由其启动进程管理。

也可在模型服务运行时，用生成的配置在空闲 GPU 上直接提交一个视频。将原片路径和目标语言替换为实际值。

```bash
.venv/bin/python main.py --config "$DUB_RUN_ROOT/local/latest/config.json" --gpu 3 \
  --source input.mp4 --target-language en --output outputs/example_en
```

<a id="logs"></a>

## 检查状态与日志

在第二个终端运行对应的健康检查。普通网页显示 `warming` 时正在加载模型。`ok` 表示所有配置的网页 worker 已就绪。Studio 的健康检查报告工作流队列 worker 状态，节点模型在执行时加载。

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18320/healthz
# Studio
curl --noproxy '*' -fsS http://127.0.0.1:18321/healthz
```

启动终端会打印本次运行目录。默认 `DUB_RUN_ROOT` 为仓库的 `outputs/`。下表使用相对于 `DUB_RUN_ROOT` 的路径，`<mode>` 为 `local`、`api` 或 `studio`。

| 要查看的内容 | 位置 |
| --- | --- |
| 启动配置和网页日志 | `<mode>/latest/config.json`、`<mode>/latest/web.log` |
| 翻译、口型和公网服务日志 | `<mode>/latest/` 下的 `translation.log`、`tbdub-<端口>.log`、`tunnel.log`，对应服务启动时生成 |
| 一键网页的任务与模型调度日志 | `<mode>/data/worker_slot<槽号>.log`、`<mode>/data/model_scheduler.log`，模型加载日志在 `resident/gpu<卡号>/` |
| 一键网页的任务进度和成片 | `<mode>/data/jobs/<job_id>/pipeline.log`、`<mode>/data/jobs/<job_id>/output/final.mp4` |
| 一键网页的分阶段日志 | `<mode>/data/jobs/<job_id>/output/logs/` 下的 `01_recognition/`、`02_separation/`、`03_translation_and_tts/` 和 `04_render/` |
| 画布的运行日志 | `studio/data/workflows/<workflow_id>/runs/<run_id>/worker.log`，节点日志也可直接在网页「日志」页查看 |

三种模式的队列与上传目录各自独立，分别为 `DUB_RUN_ROOT` 下的 `local/data/`、`api/data/` 和 `studio/data/`。切换到 API 模式后，原先排队的本地视频仍留在本地队列。要接回已有的队列，用原来的模式启动，并将 `DUB_DATA_DIR` 指向该队列的数据目录。多个实例同时运行时，各自使用独立目录。将 `DUB_RUN_ROOT` 设到空间充足的卷可容纳原片、裁剪、生成帧和成片。每种模式的命令行选项可用对应的帮助命令查看，例如 `bash scripts/serve.sh studio --help`。

## 自动译文审校与时长校正

本地模型、API 和 Studio 使用同一套校正流程：

1. 结合分离后的人声和画面中的说话活动，修正漏掉连续音节的对白边界。人物绑定、相邻对白、切镜和人工时间戳约束校正范围。
2. 按对白翻译并实测 TTS 时长，优先接受通过对齐且加速在 1.2 倍以内的候选。超时长时根据实测时长优先缩短译文，改写达到缩短预算后再配音；译文重复或缩短无效时复用已有候选。保留视频原时间线和已有最终兜底，最多尝试 3 版译文、每版 3 次配音。
3. 将整片所有分镜的原文、最终译文、说话人、时间窗和实测时长一起交给配置的翻译 LLM，统一检查重复、漏义、指代、数字和前后表达。只做一轮整片审校，不截断对白或按文件名套用修正。
4. 只为审校改过的句子重新配音，最多 3 次；没有修改的句子复用原配音。此后不再逐句改写译文。语音仍按固定时间线放置，保留人工译文和绑定关系。

整片审校使用当前配置的翻译后端，无需另配 API。若回答格式有误，最多再请求两次格式修正，每次仍包含完整原文与译文。原文和译文的句子边界能明确对应时，每次修改限定在对应句子内；原有音频分段和时间线不变。源文本本身存在疑义时，审校记录 `source_issues`，不会凭上下文擅自改写识别原文。成片仍会生成，网页和处理报告显示需要核实的条目；LLM 审校不等于对原声或生成音频做了独立识别验证。

审校记录位于任务输出的 `speech/translation_review/`：`input.json` 保存完整对照输入，`response.txt` 保存模型回答，`review.json` 列出修改前后文本、原因及原文疑点。`report.json` 包含同一份审校摘要，翻译与 TTS 耗时计入第三阶段。

本地翻译服务的上下文默认是 32768 token，包含输入和输出预算；可通过 `MODEL_MAX_LENGTH` 调整后重启翻译服务。API 服务需要支持完整对话的上下文长度。修改推理代码后，应等正在执行的任务结束，再重启常驻 worker，避免进程混用新旧模块。


### 推理调度与批处理

普通网页启动命令不变，不需要增加 HTTP worker。一个网页进程管理共享模型池，`DUB_JOBS_PER_GPU` 默认每张分析卡 4 个任务槽，`--sp-gpus` 模式下整组共 4 个。TBDub 仍由 `TBDUB_GPUS` 独立部署，所有视频共享这些口型副本。

- 本地 Qwen3-TTS 使用最多四句的原生批推理。生成预算相同的语句组成微批；不同预算分别执行，保留原有截断拒绝与重试次数。部分生成后中断时，按完整批成员重放随机序列，只写缺失文件。批采样与逐句采样的波形不保证一致；每个语音旁的 `.generation.json` 记录实际批种子、成员摘要和耗时。
- 独立译句和时长改写最多四路并发，每路独立 HTTP 会话，结果按原对白顺序保存。整片审校仍在其依赖的译文和配音完成后执行。`timings.json` 的 `translation` 是累计请求耗时，`translation_wall` 是并发批次墙钟时间，两者不可混用。
- S3FD 每批四帧，仍检测每一帧、保持原分辨率和置信度阈值。NMS 使用编译算子，保留原 top-k 和同分排序；JPEG 仍为原来的质量 95，并通过预取与 GPU 推理重叠。
- GPU 操作的阶段日志增加 `scheduler=shared_gpu`、`gpu`、`queue_seconds` 和 `execution_seconds`。排队时间与模型执行时间分别统计，不能把等待时间当作推理耗时。
- 取消任务会取消其等待中的模型调用；正在执行的一个微批允许结束，以免影响共享该模型的其他任务。关闭网页时会关闭其任务进程组和共享模型进程组。

短视频任务数不足、网络 API 等待或 CPU 编码受限时，GPU 利用率仍会下降。应结合队列等待时间、阶段执行时间和视频完成吞吐判断性能，不能只看 GPU 利用率。

## 译后字幕时间轴

复用已有 Qwen 对齐模型，在语速和句间停顿调整完成后对最终配音做词级对齐，支持的目标语种通过字幕轨交付绝对时间戳，Studio 与数字人共用按词分段逻辑。不新增 Fish 接口或模型。对齐不可用或目标语种不受对齐器支持时，结果记录 unavailable，使用不拆英文单词的文字分段，不冒用原文时间戳，也不伪造词级时间戳。
