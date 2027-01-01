# Troubleshooting

[Installation](installation.md) · [Workbench](workbench.md) · [简体中文](troubleshooting.zh-CN.md)

<a id="diagnostics"></a>

## Find the failing check

Before starting the service, run this in the repository root. Use the same GPU and environment variables you used for setup. The default is GPU 0.

```bash
./lightdubber check --gpu 0 --json
```

`OK` means the check passed. A `WARN` lets you continue. A `FAIL` gives a nonzero exit code. Use `--packages-only` to test the environments or `--models-only --offline` to verify just the weights. For the CPU-only workbench, add `--backend cloud`.

For a GitHub issue, include the revision, the command that failed and the JSON report. It includes the GPU model, software versions, ports and public model filenames. Remove private paths and filenames from commands before posting. Keep environment variables, full logs, receipts, import codes and API keys private.

## Setup and startup

| Symptom | What to try |
| --- | --- |
| System Python 3.8 has no `ensurepip` | Run `./lightdubber setup` in a writable checkout. It uses uv to create separate environments. If uv or SoX is missing and the machine has no internet access, [stage the tools locally](installation.md#downloads). |
| Conflicting package versions | Run one installer at a time per environment. Try `./lightdubber setup --packages-only --refresh`, then check the packages. To rebuild, point `DUB_RUNTIME` to a new directory and keep the existing `MODEL_DIR`. |
| Decord platform or SceneDetect dependency warning | Both the main and lip-sync environments decode the whole sample. The main environment also reads audio and detects cuts. Known packaging mismatches get a warning only after the relevant probes pass. A failed import or decode blocks the check. |
| Download timed out or a checksum failed | Rerun `./lightdubber setup --models-only --workers 1 --retries 5`. Keep the partial downloads and verified files. If one file keeps failing, check its path on the mirror, your access and free space. |
| Port already in use | A running service occupies its own ports. Leave other users’ processes alone. For another instance, give it a separate `DUB_RUN_ROOT` and distinct values for `PORT`, `TRANSLATION_PORT`, `TBDUB_PORT` and `TBDUB_METRIC_PORT`. The defaults are 18320, 18440, 18441 and 18442 respectively. |
| Upload fails with HTTP 507 | Download any work you want to keep, then remove old projects in **项目管理**. The default disk check reserves 20 GiB plus the upload limit. To switch drives, set `DUB_RUN_ROOT` before startup. Existing projects stay in the old directory. |
| Docker stays in `starting` | Follow the download and verification logs with `docker compose logs -f lightdubber`. Check write access to the mounted directories, the GPU number and the host port. [Docker setup](installation.md#local) |

## Dubbing and export

- **The service is ready but the first job is slow.** Low VRAM mode loads models on demand. Watch the stage, line counts and time since the last update. After three minutes without an event, the UI suggests checking the [logs](installation.md#logs). This can happen during warmup.
- **The translator returned several JSON arrays.** If one speaker turn was split across arrays, try [processing the lines separately](services.md#separate).
- **A local job stopped.** Keep the same data directory and browser session. Restart the service and look under **最近项目**. Choose **继续处理** to resume a stopped job. Changes to inputs or settings can invalidate earlier work.
- **A CLI result is missing from the workbench.** [Import it](workbench.md#import) using the original account, port and output path. With only an MP4, use **上传成片** for playback and download.
- **The dub plays but the lips don’t match.** Open [处理详情](workbench.md#report) below the video and click an interval to see which shots kept the original picture. You can download the dub even if no frames changed.
- **Model lookup returns 404.** Check the API address and confirm that the service offers the model you selected. You can [run the full pipeline locally](installation.md#native) if the model is unavailable.
- **A cloud connection dropped.** Check the existing task or resume its download. Keep the [receipt](dubbing-api.md#resume). Before choosing **重试原任务**, confirm that the task failed and check the cost.
