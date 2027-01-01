# 安装和试译常见问题

[安装指南](installation.zh-CN.md) · [工作台](workbench.zh-CN.md) · [English](troubleshooting.md)

<a id="diagnostics"></a>

## 先看哪一步出错

在启动服务前，进入仓库目录，用安装时的 GPU 编号和环境变量运行检查。默认使用 GPU 0。

```bash
./lightdubber check --gpu 0 --json
```

`OK` 表示通过，`WARN` 可以继续，`FAIL` 会让命令以非零状态退出。只检查依赖用 `--packages-only`，只核对模型用 `--models-only --offline`。仅安装了云端工作台时用 `--backend cloud`。

提交 Issue 时，附上版本、复现命令和上面的 JSON。报告会保留 GPU 型号、软件版本、端口和公开模型文件名。贴出前请检查命令参数，删去私人文件名和路径。不要附上环境变量、完整日志、任务回执、导入码或密钥。

## 安装和启动

| 现象 | 怎么处理 |
| --- | --- |
| 系统 Python 3.8 没有 `ensurepip` | 在可写目录运行 `./lightdubber setup`。脚本用 uv 建独立环境。缺少 uv 或 SoX 且无法联网时，准备[离线工具包](installation.zh-CN.md#downloads)。 |
| 软件包冲突 | 停止向同一环境并行安装。先运行 `./lightdubber setup --packages-only --refresh`，再单独检查依赖。需要重建时让 `DUB_RUNTIME` 指向新目录，可以复用原 `MODEL_DIR`。 |
| Decord 平台或 SceneDetect 依赖警告 | 主程序和口型环境都会读完整视频，主程序还会读取音频并检测镜头。只有对应测试通过，且冲突仅涉及已知的包元数据时，才会显示这类警告。解码或导入失败请按 `FAIL` 处理。 |
| 模型下载超时或校验失败 | 重跑 `./lightdubber setup --models-only --workers 1 --retries 5`。保留 `.part` 和已校验文件。反复失败时根据文件名检查镜像目录、访问权限和可用空间。 |
| 端口占用 | 启动后的服务会占用自己的端口。请勿结束其他人的进程。要另开实例，请分别设置 `PORT`、`TRANSLATION_PORT`、`TBDUB_PORT` 和 `TBDUB_METRIC_PORT`，并为每个实例设置独立的 `DUB_RUN_ROOT`。默认端口依次为 18320、18440、18441 和 18442。 |
| 上传提示空间不足或 HTTP 507 | 先在「项目管理」中下载并清理不再需要的项目。默认检查会为任务留出 20 GiB，并计入上传上限。要换盘，请在启动前设置 `DUB_RUN_ROOT`。旧项目仍保存在原目录。 |
| Docker 长时间处于 `starting` | 运行 `docker compose logs -f lightdubber` 看模型下载和校验进度。检查挂载目录能否写入、GPU 编号和主机端口。[启动步骤](installation.zh-CN.md#local) |

## 翻译和导出

- **服务就绪后，第一条视频仍要等**　低显存模式按需加载模型。观察阶段、已完成的句数和上次更新。连续 3 分钟没有进度事件会提示查看日志，模型预热也可能触发此提示。[日志位置](installation.zh-CN.md#logs)
- **翻译返回多个 JSON 数组**　先核对报错。若同一段发言被拆成多个数组，按[分开处理发言](services.zh-CN.md#separate)试一次。
- **本地任务中断**　保留原目录和浏览器会话，重启同一服务，查看「最近项目」。已停止的任务可以点「继续处理」。能复用的步骤会保留，输入或设置改变后，相关步骤需要重跑。
- **没有看到命令行成片**　用生成时的账号、服务端口和输出路径[导入项目](workbench.zh-CN.md#import)。只剩 MP4 时，可以「上传成片」供播放和下载。
- **有声音但没对上口型**　展开成片下方的[处理详情](workbench.zh-CN.md#report)，点击时间段查看哪些镜头保留了原画面。即使整段都保留了原画面，也可以下载配音版。
- **查询模型时返回 404**　先核对 API 地址，再确认该服务是否已开放所选模型。无需重装本地环境。服务暂不可用时，可以[全程在本地运行](installation.zh-CN.md#native)。
- **云端断线**　先继续查询原任务或继续下载。保留[原回执](dubbing-api.zh-CN.md#resume)。只有确认任务失败、核对费用后再点「重试原任务」。
