# 本地服务与任务管理

[单卡安装](installation.zh-CN.md) · [English](services.md)

已运行 `./lightdubber start` 的用户可直接[用已有配音同步口型](#soundtrack)。需要拆分部署时，跳到[独立启动服务](#standalone-services)。

除 Docker 示例外，以下命令都在原生安装的仓库根目录运行。按实际环境调整显卡编号、路径和端口。

<a id="soundtrack"></a>

## 用已有配音同步口型

准备带原声的视频和包含新对白、配乐、环境声的 `mix.wav`，对齐两者的起点。下面两条命令任选一条。也可以使用[云端口型 API](dubbing-api.zh-CN.md#mix)。

```bash
./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4
./lightdubber lipsync input.mp4 --audio mix.wav --subtitles cues.jsonl --output outputs/timed.mp4
```

- **查看结果**　打开成片同名的 `.lipsync.json`。`rendered` 列出同步了口型的区间，`audio_only` 列出只换音轨的区间和原因。如果全片都未同步口型，命令会返回失败，并保留视频和报告。

- **没有字幕**　LightDubber 根据原声和配音的发言时间，在每个镜头中识别说话人。抢话、画外音或配音错位时，部分片段可能只替换音轨。[查看漫剧和访谈示例](demos/README.zh-CN.md#soundtrack)
- **有字幕**　可以用 SRT 或 JSONL 指定每句台词的起止时间。多人对话、频繁切镜的片段建议提供时间码。

### 导入逐句时间码

将译文保存为 UTF-8 编码的 `cues.jsonl`，每行一句。`start` 和 `end` 表示这句话在混音中的起止时间，单位为秒。下面是示例中的两句台词。

```json
{"start": 4.01, "end": 5.55, "text": "I should have ordered another slice."}
{"start": 7.04, "end": 7.74, "text": "Have mine."}
```

按时间顺序排列字幕，每句只对应一次发言。两个人的对白写在同一条字幕里时，请在换人处拆开。混音和视频的时长应尽量一致，差距过大会导致导入失败。

保持本地模型服务运行，等其他任务完成后再执行命令。该命令会绕过网页队列，直接在指定显卡上启动工作进程。请选用空闲或已预留的显卡，并为进程留出额外显存。已有 PCM WAV 时可跳过第一行。

```bash
ffmpeg -i mix.m4a -vn -ar 48000 -ac 2 -c:a pcm_s16le mix.wav
.runtime/main/bin/python main.py \
  --config outputs/local/latest/config.json --gpu 0 \
  --source input.mp4 --target-language en \
  --soundtrack mix.wav --subtitles cues.jsonl \
  --output outputs/approved-mix
```

程序会重新识别原片中的说话人，直接使用导入的混音。成片保存在 `outputs/approved-mix/final.mp4`。

- **整片结果**　查看 `report.json` 的 `video_mode`。`audio_only` 表示只替换音轨，`partially_lip_edited` 表示部分片段同步了口型。
- **逐段结果**　在 `render/render_manifest.json` 中查看 `action` 为 `tbdub` 且 `status` 为 `complete` 的区间。回看这些片段，核对说话人和嘴部动作。

### 在 Docker 中运行漫剧配音示例

按[安装指南](installation.zh-CN.md#local)启动工作台。等容器状态变为 `healthy`，并确认没有任务在运行。下方命令从[英语译片](demos/cake.mix.en.mp4)提取混音，再用[中文原片](../examples/dialogue.mp4)和[8 句台词的时间码](../examples/dialogue.en.jsonl)同步口型。全程无需调用配音 API。

```bash
docker compose cp examples/dialogue.mp4 lightdubber:/app/outputs/dialogue.mp4
docker compose cp examples/dialogue.en.jsonl lightdubber:/app/outputs/dialogue.en.jsonl
docker compose cp docs/demos/cake.mix.en.mp4 lightdubber:/app/outputs/cake.mix.en.mp4
docker compose exec -T lightdubber ffmpeg -nostdin -v error \
  -i outputs/cake.mix.en.mp4 -vn -ar 48000 -ac 2 -c:a pcm_s16le outputs/mix.wav
docker compose exec -T -e HF_HUB_OFFLINE=1 -e OMP_NUM_THREADS=6 -e OPENBLAS_NUM_THREADS=2 \
  lightdubber /opt/lightdubber/main/bin/python main.py \
  --config outputs/local/latest/config.json --gpu 0 \
  --source outputs/dialogue.mp4 --target-language en \
  --soundtrack outputs/mix.wav --subtitles outputs/dialogue.en.jsonl \
  --output outputs/timed-demo
```

打开 `outputs/timed-demo/final.mp4`，在 **00:20** 查看两人接话时的口型。本次共生成 8 个口型区间，完整覆盖 5 句、部分覆盖 3 句。再次运行时，请更换 WAV 文件名和输出目录。

<a id="separate"></a>

## 翻译报错时，如何关闭连续发言合并

舞台演讲示例中，模型把一段发言中的三个短句分别放进了三个数组。解析器只接受一个数组，用相同参数重试仍然失败。

如果日志显示同样的问题，保留原任务，换一个输出目录，用 `main.py` 为本次任务关闭发言合并。运行前按上面的混音示例预留显卡和显存。

```bash
.runtime/main/bin/python main.py --config outputs/local/latest/config.json --gpu 0 \
  --source input.mp4 --target-language en --no-merge-speaker-turns \
  --output outputs/separate-turns
```

## 断线后继续获取任务结果

单个视频可用 `./lightdubber translate` 提交。批量处理时，建议在提交每个任务时保存回执。

```bash
mkdir -p outputs
.runtime/main/bin/python scripts/dub_video.py \
  --api http://127.0.0.1:18320 --source examples/dialogue.mp4 \
  --target-language en --output outputs/dialogue.en.mp4 \
  --request-id sample-en-01 --receipt outputs/sample-en-01.json
```

断线后，连接同一个服务并重新运行原命令。**回执包含会话凭据，请保存在私有目录。** 每个新任务都要使用新的编号和回执。

- **仅换音轨**　加 `--no-sync-lips` 保留原画面。只导出 WAV 时再加 `--output-type audio`。
- **已有混音**　将 `--target-language en` 换成 `--output-mode lipsync --target-audio mix.wav`。

## 为不同阶段分配显卡

先运行 `./lightdubber setup` 完成安装，再用 `scripts/serve.sh` 分别管理各个进程。在每个终端中设置以下路径。

```bash
export MODEL_DIR="$PWD/models" DUB_RUN_ROOT="$PWD/outputs"
export DUB_PYTHON="$PWD/.runtime/main/bin/python" TTS_PYTHON="$PWD/.runtime/tts/bin/python"
export LIGHTX2V_PATH="$PWD/.runtime/LightX2V" TBDUB_PYTHON="$PWD/.runtime/tbdub/bin/python"
export TRANSLATION_BACKEND=vllm VLLM_BIN="$PWD/.runtime/vllm/bin/vllm"
export STARTUP_TIMEOUT=1800 HF_HUB_OFFLINE=1
```

先关闭单卡服务。下例用 0 号卡翻译，1 号卡同步口型，2 号卡分析视频并配音。

```bash
TRANSLATION_GPU=0 TBDUB_GPUS=1 DUB_GPUS=2 DUB_JOBS_PER_GPU=1 bash scripts/serve.sh local
```

- **并发任务**　用 `DUB_GPUS=2,3` 增加处理视频的显卡。`DUB_JOBS_PER_GPU` 设置每张卡的任务数上限，旧脚本默认 4，新单卡入口默认 1。等待其他阶段的任务也会占用名额。提高并发前先测整机显存峰值。
- **口型服务副本**　`TBDUB_GPUS=1,4` 启动两个独立副本，每个占用一对端口，从 18441/18442 开始递增。将一个模型拆到多张卡上需要另行配置。
- **分阶段加载模型**　全本地部署使用 [`./lightdubber start --low-vram`](installation.zh-CN.md#low-vram)。统一入口和 Docker 也接受 `DUB_LOW_VRAM=1`。旧版 `scripts/serve.sh` 单独设置该变量时，翻译服务仍会常驻显存。
- **超长台词改译**　低显存模式下，若可用内存至少有 32 GiB（含容器内存限制），本地配音期间可将 vLLM 权重暂存到主机内存。可用内存不足或设置 `DUB_REUSE_TRANSLATOR=0` 时，需要改译再加载模型。
- **共用一张卡**　`DUB_LOW_VRAM` 协调人声分离与口型同步的显存占用。独立进程使用同一张卡时，`DUB_VRAM_LOCK` 要指向同一个锁文件。序列并行不适用此设置。
- **专用 FP8 权重**　`scripts/serve_gpu.py` 使用[独立的 FP8 配置](../configs/tbdub_fp8_l40s.json)和专用权重，可能需要申请访问权限，并另装兼容的注意力内核。请与单卡示例的公开 Student 权重分目录存放。

<a id="standalone-services"></a>

## 独立启动翻译、口型和工作台服务

已有服务可跳过对应步骤。以下示例要求各进程能通过本机端口互访，并用相同的绝对路径读取任务文件。

### 1. 翻译服务

```bash
GPU_ID=0 PORT=18440 MODEL_PATH="$MODEL_DIR/Qwen3.5-9B" MODEL_NAME=qwen35-dubbing \
  bash scripts/serve_translation.sh
```

### 2. 口型服务

```bash
GPU_ID=1 PORT=18441 METRIC_PORT=18442 MODEL_PATH="$MODEL_DIR/tbdub" \
  PYTHON_BIN="$TBDUB_PYTHON" CONFIG_PATH="$PWD/configs/tbdub_server.json" \
  bash scripts/serve_lipsync.sh
```

### 3. 工作台

确认模型列表包含 `qwen35-dubbing`，口型服务健康检查通过后再启动工作台。配置只需生成一次，`configure.py` 默认保留已有文件。

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18440/v1/models
curl --noproxy '*' -fsS http://127.0.0.1:18441/health
mkdir -p outputs/attached
"$DUB_PYTHON" scripts/configure.py --models "$MODEL_DIR" --python "$DUB_PYTHON" \
  --translation-backend vllm --translation-url http://127.0.0.1:18440/v1 \
  --translation-model qwen35-dubbing --tts-backend qwen3tts --tts-python "$TTS_PYTHON" \
  --output outputs/attached/config.json
DUB_GPUS=2 DUB_JOBS_PER_GPU=1 bash scripts/serve.sh local --config outputs/attached/config.json
```

- **试译视频**　打开[工作台](http://127.0.0.1:18320/)，[试译一段漫剧并校对配音](workbench.zh-CN.md)。
- **连接已有服务**　用 `--config` 指定配置。按 Ctrl+C 只会关闭当前进程启动的服务。
- **使用 LightLLM**　单独运行 `bash scripts/install.sh --translation lightllm`，设置 `LIGHTLLM_PYTHON` 和 `TRANSLATION_BACKEND=lightllm`，并在配置文件中选择同一后端。

## 接入其他翻译服务

指定 `LLM_BASE_URL` 和 `LLM_MODEL_ID`，将 `LIGHTDUBBER_LLM_API_KEY` 和 `LIGHTX2V_API_KEY` 设为环境变量。**配置文件只写变量名。** 下例复用上面的口型服务，调用外部 API 可能产生费用。

```bash
"$DUB_PYTHON" scripts/configure.py --models "$MODEL_DIR" --python "$DUB_PYTHON" \
  --translation-backend openai_compatible --translation-url "$LLM_BASE_URL" \
  --translation-model "$LLM_MODEL_ID" --translation-api-key-env LIGHTDUBBER_LLM_API_KEY \
  --tts-backend lightx2v --tts-api-key-env LIGHTX2V_API_KEY --output config.local.json
DUB_GPUS=2 bash scripts/serve.sh api --config config.local.json
```

预设音色的兼容接口用 `--tts-backend openai_compatible`，还需指定 `--tts-url`、`--tts-model`、`--tts-voice` 和 `--tts-api-key-env`。运行 `"$DUB_PYTHON" scripts/configure.py --help` 查看选项。

<a id="operations"></a>

## 任务队列、日志与访问控制

- **任务队列**　翻译和校对任务共用同一后端的队列。全本地使用 `outputs/local/data`，API 后端使用 `outputs/api/data`。用 `DUB_DATA_DIR` 指定其他目录。多个实例同时运行时，队列目录必须分开。实际配置和运行记录见 `outputs/<模式>/latest/`。
- **任务日志**　普通翻译任务先查 `data/worker_slot<编号>.log`、`data/model_scheduler.log` 和 `data/jobs/<任务号>/pipeline.log`。校对任务可查 `data/workflows/<工作流号>/runs/<运行号>/worker.log`。
- **批处理与耗时**　工作台的模型共享显卡。配音时，生成预算接近的句子会分到同一批。取消任务后，当前批次可能仍会执行完。`timings.json` 中的 `translation` 是各次请求耗时之和，`translation_wall` 是并发批次的实际耗时。
- **字幕时间**　字幕与最终配音对齐。无法逐字对齐时保留文本分段，原声的逐字时间不能直接用于译音。
- **访问权限**　个人使用建议通过 SSH 转发。旧脚本的 `--public` 可通过 cloudflared 公开网页。持有链接的人能提交任务，消耗你的算力和 API 额度。启用前请配置访问控制。

[安装与排错](installation.zh-CN.md#logs) · [校对台词](workbench.zh-CN.md#review) · [测试范围](verification.zh-CN.md)

<a id="code"></a>

## 代码索引

| 功能 | 相关文件 |
| --- | --- |
| 安装、启动、检查权重 | [lightdubber](../lightdubber)、[scripts/](../scripts/) 与 [configs/weights.json](../configs/weights.json) |
| 单任务执行与重试 | [main.py](../main.py)、[runtime/pipeline.py](../runtime/pipeline.py)、[runtime/job.py](../runtime/job.py) |
| 谁说了哪句台词 | [识别和对齐](../stages/recognition/)、[人物和镜头](../stages/speakers/) |
| 台词、声音和环境音 | [对白分离](../stages/separation/)、[翻译和配音](../stages/speech/)、[混音和合成](../stages/postprocess/) |
| 说话人选脸与画面合成 | [口型计划](../stages/lipsync/)、[导出](../stages/postprocess/run.py) |
| 节点和缓存 | [默认工作流](../workflow/templates.py)、[执行器](../workflow/engine.py)、[校对服务](../studio/) |

在仓库根目录运行以下两条测试命令。语音合成依赖独立环境，第二条命令会补跑主环境跳过的语音测试。

```bash
.runtime/main/bin/python -m unittest discover -s tests -v
.runtime/tts/bin/python -m unittest discover -s tests -p 'test_tts_graph.py' -v
```
