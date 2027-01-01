# Install and test LightDubber with a coding agent

[Installation](installation.md) · [Troubleshooting](troubleshooting.md) · [简体中文](agent-setup.zh-CN.md)

Give an agent with terminal access the repository link and this request.

> Follow docs/agent-setup.md as an unprivileged user. Dub the full examples/dialogue.mp4 clip into English locally in low VRAM mode. Share the workbench address, video, subtitles, lip sync report and measurements. Do not use paid services.

## 1. Choose a workspace and GPU

- Use the checked-out version. Look for `lightdubber` and `examples/dialogue.mp4` in the repository root and check for local edits. Leave existing files, the system Python and other users’ processes alone.
- Run `nvidia-smi`. Use an idle GPU allocated to you. Replace `0` below with its number. If none is available, report that and leave the API disabled.
- Run `df -h .`. Allow 150 GB for a fresh install. Check each filesystem if the models, environments and outputs live on separate drives. On a shared machine, use a private output directory and unused ports. Keep the same settings in both terminals.

## 2. Install and verify

```bash
./lightdubber check --preflight --gpu 0
./lightdubber setup --gpu 0
./lightdubber check --gpu 0
```

If the host lacks uv, SoX or `ensurepip`, see [installation without sudo](installation.md#native). On a restricted network, [stage packages and models separately](installation.md#downloads). Rerun the same command after an interruption. Keep the model directory. If a check fails, save the [redacted report](troubleshooting.md#diagnostics) and resolve the error.

## 3. Start the service and dub the full clip

```bash
./lightdubber start --gpu 0 --low-vram
```

Leave the service running. Open another terminal in the same checkout. Choose a new output filename if the file already exists. Adjust the URL if you changed the port.

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18320/healthz
./lightdubber translate examples/dialogue.mp4 --to en --output outputs/dialogue.en.mp4
ffprobe -v error -show_entries stream=codec_type,duration,width,height,nb_frames -of json outputs/dialogue.en.mp4
ffmpeg -nostdin -v error -xerror -i outputs/dialogue.en.mp4 -map 0:v:0 -map 0:a:0 -f null -
```

Wait for `ok` before submitting the video. The first job warms up the models. Time the job from submission to export. If you sample GPU memory, report the GPU model, sampling interval and peak across the whole device. Note whether FP8 weights needed conversion.

## 4. Check the result and hand it over

1. Check that both streams decode fully and their lengths are close to the source. Play the video. Listen to the last exchange and the background sound. Check whose lips move when the speaker changes. If you cannot play or hear the clip, flag those checks for a reviewer.
2. Inspect the subtitles and `dialogue.en.lipsync.json` next to the video. Report fully and partially synced lines separately from intervals that kept the original image. Frame counts alone cannot tell you how well the lips match.
3. Share the local workbench URL, file paths, remaining warnings and [CLI import instructions](workbench.md#import). Use SSH forwarding on a remote machine. Keep the service private and leave secrets, import codes and receipts out of the report.
