"""Route translation and lip sync independently, keeping the original video."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from scripts.platform_api import Client, DownloadInterrupted, write_json
from scripts.weights import sha256
from stages.postprocess.subtitles import read_subtitles, write_jsonl


EXTENSIONS = {
    "video": ".mp4", "audio": ".wav", "lipsync_report": ".lipsync.json",
    "subtitles.srt": ".srt", "subtitles.jsonl": ".jsonl",
    "subtitles_source.srt": ".source.srt", "subtitles_source.jsonl": ".source.jsonl",
}


def output_file(path, suffix):
    if suffix == ".lipsync.json" and path.stem.endswith(".lipsync"):
        suffix = ".json"
    return path.with_suffix(suffix)


def subtitle_file(path):
    read_subtitles(path)
    return {"format": path.suffix.lower()[1:], "data": path.read_text(encoding="utf-8-sig")}


def platform_request(dub, lipsync, target, output_type, include=()):
    if dub == "local":
        return dict(task="s2v", model_cls="TBDub", stage="single_stage", include=["lipsync_report"])
    model = "SeedAudioDub" if dub == "seed" else "LightDubber"
    audio = output_type == "audio" or lipsync == "local"
    include = list(include or ())
    if lipsync == "local":
        include = [key for key in include if key != "lipsync_report"]
        include.append("subtitles.jsonl")
    if lipsync == "api":
        include.append("lipsync_report")
    params = dict(task="dub", model_cls=model, stage="single_stage", target_language=target,
                  output_type="audio" if audio else "video", sync_lips=lipsync == "api")
    if include:
        params["include"] = list(dict.fromkeys(include))
    return params


def cloud_request(args):
    if args.command == "lipsync" or args.dub == "local":
        return platform_request("local", "api", None, "video")
    params = platform_request(args.dub, args.lipsync, args.to, args.output_type, args.include)
    config = json.loads(args.dubbing_config.read_text(encoding="utf-8")) if args.dubbing_config else {}
    if not isinstance(config, dict):
        raise ValueError("Dubbing configuration must be an object")
    if args.custom_subtitle:
        if "custom_subtitle" in config or "glossaries" in config or args.custom_subtitle.suffix.lower() != ".srt":
            raise ValueError("Supply one reviewed SRT without a glossary")
        config["custom_subtitle"] = subtitle_file(args.custom_subtitle)
    if config:
        params["dubbing_config"] = config
    return params


def local(args, python, port, *, audio=None, subtitles=None, audio_only=False, resume=False):
    if not os.access(python, os.X_OK):
        raise ValueError("Run ./lightdubber setup first.")
    output = args.output.with_suffix(".wav") if audio_only else args.output
    command = [python, Path(__file__).with_name("dub_video.py"), "--api", f"http://127.0.0.1:{port}",
               "--source", args.video, "--output", output]
    if audio:
        command.extend(["--output-mode", "lipsync", "--target-audio", audio])
    else:
        command.extend(["--target-language", args.to])
        if audio_only:
            command.extend(["--output-type", "audio"])
        if audio_only or args.lipsync == "off":
            command.append("--no-sync-lips")
    with tempfile.TemporaryDirectory() as folder:
        if subtitles:
            cues = Path(folder) / "cues.jsonl"
            write_jsonl(cues, read_subtitles(subtitles))
            command.extend(["--input-subtitles", cues])
        receipt = Path(folder) / "job.json"
        key = os.urandom(16).hex()
        if resume:
            identity = [port, str(output.resolve()), sha256(args.video), sha256(audio) if audio else args.to,
                        sha256(subtitles) if subtitles else None]
            key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
            cache = Path(os.getenv("XDG_STATE_HOME", Path.home() / ".local/state"))
            receipt = cache / "lightdubber" / f"{key}.json"
        command.extend(["--request-id", key, "--receipt", receipt])
        env = {k: v for k, v in os.environ.items() if k != "LIGHTX2V_API_KEY"}
        from scripts.projects import remember_job
        try:
            subprocess.run(command, env=env, check=True)
        except subprocess.CalledProcessError as error:
            # dub_video prints the server's error. Do not echo the entire child command.
            raise RuntimeError(f"Local job failed (exit {error.returncode}).") from None
        finally:
            if not resume:
                remember_job(receipt, output, port)
        result = json.loads(receipt.read_text())["result"]
        if result.get("translation_skipped"):
            print("Source language matches the target. Skipping lip sync.")
            return False
        if audio_only:
            rows = result["subtitle_track"]["segments"]
            write_jsonl(output.with_suffix(".jsonl"), rows)
        elif args.lipsync != "off":
            report = result["lipsync_report"]
            write_json(output_file(output, ".lipsync.json"), report)
            check_report(report)
        return True


def check_report(report):
    count = len(report["rendered"])
    print(f"Lip sync: {count} rendered intervals, {len(report['audio_only'])} audio only.")
    if not count:
        raise RuntimeError("No lip movement was rendered. Check the saved report.")


def download(client, task, params, output, receipt, *, on_file=None):
    state = json.loads(receipt.read_text())
    files = state.setdefault("files", {})
    slots = task["outputs"]
    primary = params.get("output_type", "video")
    keys = dict.fromkeys([primary, *params.get("include", [])])
    for index, key in enumerate(keys, 1):
        group, _, fmt = key.partition(".")
        file = slots.get(group)
        if fmt:
            file = next((f for f in file or () if f["format"] == fmt), None)
        if not file:
            raise RuntimeError("Missing task output: " + key)
        target = output_file(output, EXTENSIONS[key])
        if not (files.get(key) and target.is_file() and sha256(target) == files[key]):
            if on_file:
                on_file(key, index, len(keys))
            print(f"Downloading {target.name} ({index}/{len(keys)})", flush=True)
            client.download(file, target, task_id=state["task_id"])
            files[key] = sha256(target)
            write_json(receipt, state)
        print(target)
    if task.get("extra_info", {}).get("output_info", {}).get("translation_skipped"):
        print("Source language matches the target. Skipping lip sync.")
        return False
    return True


def run_cloud(client, params, media, output, receipt, *, on_download=None, on_file=None, **options):
    task = client.run(params, media, receipt, **options)
    if on_download:
        on_download()
    try:
        return download(client, task, params, output, receipt, on_file=on_file)
    except DownloadInterrupted:
        print("Refreshing download links for the same task.", flush=True)
        task = client.call("task/query", task_id=task["task_id"])
        return download(client, task, params, output, receipt, on_file=on_file)


def run(args, python, port):
    if args.command == "cancel":
        return Client(args.api_url).cancel(args.receipt)
    translate = args.command == "translate"
    from_local = translate and args.dub == "local"
    audio = getattr(args, "audio", None)
    subs = getattr(args, "subtitles", None)
    if (from_local or not translate) and args.lipsync != "api":
        if args.quote:
            print("No platform task. Costs depend on your workbench configuration.")
            return
        local(args, python, port, audio=audio, subtitles=subs, audio_only=translate and args.output_type == "audio")
        return

    client = Client(args.api_url)
    params = cloud_request(args)
    receipt = args.receipt or args.output.with_suffix(".task.json")
    if subs:
        params["input_subtitles"] = subtitle_file(subs)
    if args.quote:
        client.quote(params, args.video, audio)
        return
    if args.retry_failed and (not args.yes or not receipt.is_file()):
        raise ValueError("--retry-failed requires an existing receipt and --yes")
    if from_local and receipt.is_file():
        audio = args.output.with_suffix(".wav")
        params["input_subtitles"] = subtitle_file(args.output.with_suffix(".jsonl"))
    if translate and (from_local and not audio or args.lipsync == "local") and not os.access(python, os.X_OK):
        raise ValueError("Run ./lightdubber setup for the local step first.")
    if from_local and not audio:
        if not args.yes:
            client.quote(params, args.video)
            raise ValueError("Rerun with --yes to upload the original video, mixed WAV and captions")
        if not local(args, python, port, audio_only=True, resume=True):
            return
        audio = args.output.with_suffix(".wav")
        params["input_subtitles"] = subtitle_file(args.output.with_suffix(".jsonl"))
    media = {"input_video": args.video}
    if audio:
        media["input_audio"] = audio
    translated = run_cloud(client, params, media, args.output, receipt, yes=args.yes,
                           retry_failed=args.retry_failed, local_target=args.to if from_local else None)
    if translated and "lipsync_report" in params.get("include", ()):
        check_report(json.loads(output_file(args.output, ".lipsync.json").read_text()))
    if translated and args.lipsync == "local":
        local(args, python, port, audio=args.output.with_suffix(".wav"),
              subtitles=args.output.with_suffix(".jsonl"), resume=True)
