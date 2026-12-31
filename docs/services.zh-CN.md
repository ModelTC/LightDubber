# 已有配音、任务队列和独立模型服务

[单卡安装](installation.zh-CN.md) · [English](services.md)

以下命令在原生安装的仓库根目录运行。示例使用默认目录，按需替换显卡编号、路径和端口。已经用 `./lightdubber start` 启动的服务可以直接跑前两节。

<a id="soundtrack"></a>

## 把定稿的配音贴回原片

原片保留对白，`mix.wav` 包含新对白、音乐和环境声。把两条音轨的起点对齐。下面两条命令任选一条。要在云端处理，见[独立口型 API](dubbing-api.zh-CN.md#mix)。

```bash
./lightdubber lipsync input.mp4 --audio mix.wav --output outputs/synced.mp4
./lightdubber lipsync input.mp4 --audio mix.wav --subtitles cues.jsonl --output outputs/timed.mp4
```

**检查结果。** 查看同名的 `.lipsync.json` 报告。`rendered` 记录已合成的区间，`audio_only` 标出只换声音的区间和原因。没有任何口型区间时，命令保留成片与报告并返回失败。

**没有字幕时**，LightDubber 对照原声和配音的发言时间，逐个镜头找说话人。抢话、画外音或配音错位时，可能只换声音。要指定时间，可传入 SRT 或逐句 JSONL。 [看短剧和访谈的无字幕口型对照](demos/README.zh-CN.md#soundtrack)

**一条视频、混音和逐句台词。** 多人短剧如果已经有配音稿，优先用这条路径。把目标语言台词保存为 UTF-8 的 `cues.jsonl`，一行一个对象。下面节选了两句。`start`、`end` 是这句话在混音里的起止秒数。

```json
{"start": 4.01, "end": 5.55, "text": "I should have ordered another slice."}
{"start": 7.04, "end": 7.74, "text": "Have mine."}
```

让本地模型服务保持运行，等其他任务完成后再执行。此命令直接使用模型，不经过网页排队。把显卡编号改成空闲的工作卡或已为本任务预留的卡，预留额外显存。已有 PCM WAV 就跳过第一行。

```bash
ffmpeg -i mix.m4a -vn -ar 48000 -ac 2 -c:a pcm_s16le mix.wav
.runtime/main/bin/python main.py \
  --config outputs/local/latest/config.json --gpu 0 \
  --source input.mp4 --target-language en \
  --soundtrack mix.wav --subtitles cues.jsonl \
  --output outputs/approved-mix
```

成片在 `outputs/approved-mix/final.mp4`。程序会重新分析原片中的说话人，直接使用提供的译音。每条字幕要按时间顺序排列，只覆盖一条原始发言。单条字幕若跨过两人的发言，先按换人时间拆开。整条混音和视频长度尽量相同，差距过大会报错。

先看 `report.json` 的 `video_mode`，再看 `render/render_manifest.json` 中 `action` 为 `tbdub` 且 `status` 为 `complete` 的区间。`audio_only` 只换声音，`partially_lip_edited` 只改了一部分口型。最后逐镜核对说话人和嘴部动作。程序不会替你判断表演是否自然。

### 在容器里复跑《草莓蛋糕》

先按[安装指南](installation.zh-CN.md#local)启动工作台，等到容器状态为 `healthy` 且没有任务在运行。下面从[英文样片](demos/cake.mix.en.mp4)只提取音轨，再用[中文原片](../examples/dialogue.mp4)和[8 句时间轴](../examples/dialogue.en.jsonl)生成口型。无需调用配音 API。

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

检查 `outputs/timed-demo/final.mp4`，尤其是 00:20 附近的换人。我们这次跑了 8 个口型区间，5 句完整、3 句部分覆盖。复跑时用新的 WAV 文件名和输出目录。

<a id="separate"></a>

## 连续发言返回多个数组时

舞台演讲样片中，一段发言需要三个短句，模型返回了三个独立数组。解析器只接收一个数组。同样参数重试仍会报错。若日志符合这个情况，保留原任务，在新目录用 `main.py` 关闭此任务的发言合并。选卡和并发注意事项同上面的混音示例。

```bash
.runtime/main/bin/python main.py --config outputs/local/latest/config.json --gpu 0 \
  --source input.mp4 --target-language en --no-merge-speaker-turns \
  --output outputs/separate-turns
```

## 让断线的客户端接着取结果

普通上传用 `./lightdubber translate`。批量脚本可以在提交时保存回执。

```bash
mkdir -p outputs
.runtime/main/bin/python scripts/dub_video.py \
  --api http://127.0.0.1:18320 --source examples/dialogue.mp4 \
  --target-language en --output outputs/dialogue.en.mp4 \
  --request-id sample-en-01 --receipt outputs/sample-en-01.json
```

断线后在同一个服务上重跑相同命令。每个新任务用新的编号和回执。回执含会话凭据，请只存放在私有目录。加 `--no-sync-lips` 可保留原画面并换音。单独导出 WAV 时再加 `--output-type audio`。自带音轨时，把 `--target-language en` 换成 `--output-mode lipsync --target-audio mix.wav`。

## 将模型分配到不同显卡

先运行单卡安装里的 `./lightdubber setup`。下文使用 `scripts/serve.sh` 来分别控制各个进程。每个终端先设好路径。

```bash
export MODEL_DIR="$PWD/models" DUB_RUN_ROOT="$PWD/outputs"
export DUB_PYTHON="$PWD/.runtime/main/bin/python" TTS_PYTHON="$PWD/.runtime/tts/bin/python"
export LIGHTX2V_PATH="$PWD/.runtime/LightX2V" TBDUB_PYTHON="$PWD/.runtime/tbdub/bin/python"
export TRANSLATION_BACKEND=vllm VLLM_BIN="$PWD/.runtime/vllm/bin/vllm"
export STARTUP_TIMEOUT=1800 HF_HUB_OFFLINE=1
```

下例用 0 号卡翻译、1 号卡跑口型、2 号卡做分析和配音。选择这种启动方式前先关闭单卡服务。

```bash
TRANSLATION_GPU=0 TBDUB_GPUS=1 DUB_GPUS=2 DUB_JOBS_PER_GPU=1 bash scripts/serve.sh local
```

- 增加视频工作卡用 `DUB_GPUS=2,3`。普通网页每卡的任务槽位由 `DUB_JOBS_PER_GPU` 控制，旧脚本默认 4，新单卡入口默认 1。槽位包含等待其他阶段的任务。按整机峰值调整并发。
- 增加独立口型副本用 `TBDUB_GPUS=1,4`。每个副本占用一对端口，默认从 18441/18442 开始递增。多卡拆分一个模型需要另外配置。
- 全本地工作台需要分阶段加载所有模型时，用 [`./lightdubber start --low-vram`](installation.zh-CN.md#low-vram)。单独设置 `DUB_LOW_VRAM=1` 仍会常驻翻译服务。
- 单卡共享时可通过 `DUB_LOW_VRAM` 控制分离和口型阶段的显存协调。独立进程要共享同一卡的 `DUB_VRAM_LOCK` 文件。序列并行不适用这项设置。
- `scripts/serve_gpu.py` 使用另一套 [FP8 配置](../configs/tbdub_fp8_l40s.json)与专用权重。该权重包可能需要授权，需另行准备兼容的注意力内核。本文的单卡演示使用公开 Student 权重。不要混用两套模型目录。

## 分别启动三个服务

已有独立服务时可以跳过对应命令。下面假设服务能通过本机端口互访，并以相同的绝对路径读取任务文件。

**翻译**

```bash
GPU_ID=0 PORT=18440 MODEL_PATH="$MODEL_DIR/Qwen3.5-9B" MODEL_NAME=qwen35-dubbing \
  bash scripts/serve_translation.sh
```

**口型**

```bash
GPU_ID=1 PORT=18441 METRIC_PORT=18442 MODEL_PATH="$MODEL_DIR/tbdub" \
  PYTHON_BIN="$TBDUB_PYTHON" CONFIG_PATH="$PWD/configs/tbdub_server.json" \
  bash scripts/serve_lipsync.sh
```

**工作台**

确认模型列表里有 `qwen35-dubbing`，口型服务健康后再启动。`configure.py` 默认保护已有文件，配置只需生成一次。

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

运行校对界面时将上面最后一行的 `local` 换成 `studio`，旧脚本默认端口为 18321。`--config` 连接现有模型服务，Ctrl+C 只关闭本进程启动的服务。需要 LightLLM 的用户可单独运行 `bash scripts/install.sh --translation lightllm`，设置 `LIGHTLLM_PYTHON` 和 `TRANSLATION_BACKEND=lightllm`，配置文件也要指定同一后端。

## 接入其他翻译服务

准备好 `LLM_BASE_URL` 和 `LLM_MODEL_ID`，通过环境变量提供 `LIGHTDUBBER_LLM_API_KEY` 和 `LIGHTX2V_API_KEY`。生成的文件只填写密钥变量名。下例沿用上方单独启动的口型服务。实际调用可能产生费用。

```bash
"$DUB_PYTHON" scripts/configure.py --models "$MODEL_DIR" --python "$DUB_PYTHON" \
  --translation-backend openai_compatible --translation-url "$LLM_BASE_URL" \
  --translation-model "$LLM_MODEL_ID" --translation-api-key-env LIGHTDUBBER_LLM_API_KEY \
  --tts-backend lightx2v --tts-api-key-env LIGHTX2V_API_KEY --output config.local.json
DUB_GPUS=2 bash scripts/serve.sh api --config config.local.json
```

预设音色的兼容接口用 `--tts-backend openai_compatible`，还需指定 `--tts-url`、`--tts-model`、`--tts-voice` 和 `--tts-api-key-env`。运行 `"$DUB_PYTHON" scripts/configure.py --help` 查看选项。

<a id="operations"></a>

## 服务数据与日志

- `outputs/local/data`、`outputs/api/data` 和 `outputs/studio/data` 各自管理任务。`DUB_DATA_DIR` 可以单独指定目录。不要让两个实例共用同一份队列。模型与日志目录在 `outputs/<模式>/latest/` 下的配置和运行记录中可查。
- 普通任务先查 `data/worker_slot<编号>.log`、`data/model_scheduler.log` 和 `data/jobs/<任务号>/pipeline.log`。Studio 先看节点日志，再查 `studio/data/workflows/<工作流号>/runs/<运行号>/worker.log`。
- 普通网页在模型之间共享工作卡。配音按生成预算相近的句子分批。取消时当前批次可能先跑完。`timings.json` 中 `translation` 是各次请求耗时之和，`translation_wall` 是并发批次的实际经过时间。
- 字幕对齐以最终配音为准。无法对齐时保留文本分段，不能用原声的逐字时间代替译音的时间。
- 只给自己用时建议 SSH 转发。旧脚本的 `--public` 可通过 cloudflared 暴露网页，拿到链接的人可以提交任务并消耗运营方的资源和 API 额度。启用前先做好访问控制。

[安装与排错](installation.zh-CN.md#logs) · [校对工作流](studio.md) · [测试范围](verification.zh-CN.md)

<a id="code"></a>

## 从哪里读代码

| 想改什么 | 看这里 |
| --- | --- |
| 安装、启动、检查权重 | [lightdubber](../lightdubber)、[scripts/](../scripts/) 与 [configs/weights.json](../configs/weights.json) |
| 单任务执行与重试 | [main.py](../main.py)、[runtime/pipeline.py](../runtime/pipeline.py)、[runtime/job.py](../runtime/job.py) |
| 谁说了哪句台词 | [识别和对齐](../stages/recognition/)、[人物和镜头](../stages/speakers/) |
| 台词、声音和环境音 | [对白分离](../stages/separation/)、[翻译和配音](../stages/speech/)、[混音和合成](../stages/postprocess/) |
| 选脸和贴回 | [口型计划](../stages/lipsync/)、[导出](../stages/postprocess/run.py) |
| 节点和缓存 | [默认工作流](../workflow/templates.py)、[执行器](../workflow/engine.py)、[Studio](../studio/) |

在仓库根目录运行。语音合成有单独的依赖，第二条命令会跑主环境跳过的语音测试。

```bash
.runtime/main/bin/python -m unittest discover -s tests -v
.runtime/tts/bin/python -m unittest discover -s tests -p 'test_tts_graph.py' -v
```
