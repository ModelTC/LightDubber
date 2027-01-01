# 让 Agent 安装并试译

[安装指南](installation.zh-CN.md) · [常见问题](troubleshooting.zh-CN.md) · [English](agent-setup.md)

可以把这条指令连同仓库链接交给有终端权限的 Agent。

> 按 docs/agent-setup.zh-CN.md 用普通用户安装 LightDubber。把仓库自带的 examples/dialogue.mp4 全程在本地译成英语，开启低显存模式。完成后给我工作台地址、成片、字幕、口型报告和实测数据。不要调用收费服务。

## 1. 选目录和显卡

- 用现有的仓库版本。在仓库根目录检查 `lightdubber` 和 `examples/dialogue.mp4`，确认工作区改动。不要重置已有文件、升级系统 Python 或停止其他人的进程。
- 用 `nvidia-smi` 检查 GPU。只用分配给你的空闲显卡。下面的 `0` 需要换成它的编号。没有合适的 GPU 时，报告缺少的资源，不要自动切换到 API。
- 用 `df -h .` 检查磁盘。全新安装建议预留 150 GB。模型、环境和输出分开存放时，分别检查所在分区。共享服务器请使用独立的任务目录和端口，所有终端沿用相同配置。

## 2. 安装和自检

```bash
./lightdubber check --preflight --gpu 0
./lightdubber setup --gpu 0
./lightdubber check --gpu 0
```

缺少 uv、SoX 或 `ensurepip` 时，先按[无 sudo 安装](installation.zh-CN.md#native)处理。网络受限时，用[分步安装和离线校验](installation.zh-CN.md#downloads)。下载中断就重跑相同命令。不要删除模型目录。检查失败时，保留[脱敏报告](troubleshooting.zh-CN.md#diagnostics)并解决错误。

## 3. 启动并翻译完整样片

```bash
./lightdubber start --gpu 0 --low-vram
```

保持服务运行，在另一个终端进入同一仓库。确认输出路径空闲。已有同名文件时，请另选文件名。若改过端口，也要修改下面的地址。

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18320/healthz
./lightdubber translate examples/dialogue.mp4 --to en --output outputs/dialogue.en.mp4
ffprobe -v error -show_entries stream=codec_type,duration,width,height,nb_frames -of json outputs/dialogue.en.mp4
ffmpeg -nostdin -v error -xerror -i outputs/dialogue.en.mp4 -map 0:v:0 -map 0:a:0 -f null -
```

等服务返回 `ok` 再提交。第一次使用需要预热。记录从提交到导出的耗时。若采样显存，记录显卡型号、采样间隔和整卡峰值，区分首次转换和复用 FP8 缓存。

## 4. 验收和交接

1. 确认音视频都能完整解码，时长接近原片。播放成片，核对换人接话、最后两句的语气、说话人的嘴部变化和背景音。没有播放条件时，把听审和画面检查列为待验收。
2. 检查同目录的字幕和 `dialogue.en.lipsync.json`。分别报告完整、部分同步的句数和保留原画面的时间段。不要从帧数推断口型质量。
3. 给出本地工作台地址、结果路径、未解决的警告和[导入项目](workbench.zh-CN.md#import)步骤。默认只监听本机。远程访问用 SSH 转发，勿公开工作台、密钥、导入码或任务回执。
