"""Typed stage orchestration shared by command-line and resident workers."""

import math
import os
import shutil
import subprocess
from pathlib import Path

from stages.postprocess.subtitles import write_subtitles
from stages.postprocess.intervals import lip_report
from runtime.config import load_config, tbdub_endpoints
from runtime.execution import FunctionCall, serializable
from runtime.job import Job
from runtime.languages import target_languages, SOURCE_LANGUAGES
from runtime.paths import JobPaths
from runtime.utils import read_json, write_json
from stages.lipsync import STANDALONE_VISUAL_WINDOW_POLICY, VISUAL_WINDOW_POLICY
from stages.postprocess import COMPOSITION_POLICY
from stages.recognition.model import ASR_POLICY
from stages.recognition.boundaries import SOURCE_TIMING_POLICY
from stages.recognition.mixed_language import foreign_dialogue_languages
from stages.speakers.bind import VISUAL_BINDING_POLICY, speaker_turn_merge_policy


def configure(args, resident):
    config = load_config(args.config)
    for key in ("gpu", "source_language", "target_language", "merge_speaker_turns"):
        value = getattr(args, key, None)
        if value is not None:
            config[key] = value
    mode = getattr(args, "output_mode", None) or config.get("output_mode", "dubbing")
    if mode not in ("dubbing", "lipsync"):
        raise ValueError(f"Unknown output mode {mode!r}")
    if getattr(args, "sync_lips", True) is False:
        if mode == "lipsync":
            raise ValueError("Standalone lipsync requires lip synchronization")
        config["sync_lips"] = False
    config["output_mode"] = mode
    if getattr(args, "output_type", "video") == "audio":
        if mode != "dubbing" or config.get("sync_lips", True):
            raise ValueError("Audio delivery requires dubbing without lip sync")
        config["output_type"] = "audio"
    if getattr(args, "input_subtitles", None):
        config["input_subtitles"] = args.input_subtitles
    if getattr(args, "reviewed", False):
        config["reviewed"] = True
    if (mode == "lipsync") != bool(getattr(args, "target_audio", None)):
        raise ValueError("Supply --target-audio only for --output-mode lipsync")
    if getattr(args, "dubbing_input", None) and not config.get("dubbing_adapter"):
        raise ValueError("Missing configured dubbing adapter")
    audio, subtitles = getattr(args, "soundtrack", None), getattr(args, "subtitles", None)
    if audio or subtitles:
        if mode != "dubbing" or not (audio and subtitles) or getattr(args, "dialogue", None):
            raise ValueError("Supply a mixed soundtrack and timed subtitles together for dubbing")
    if mode == "dubbing" and config.get("target_language") not in target_languages(config["tts_backend"]):
        raise ValueError("Specify a supported target language")
    source = config["source_language"]
    if source not in ("auto", *SOURCE_LANGUAGES):
        raise ValueError(f"Unsupported source language {source!r}")
    if mode == "dubbing" and source == config["target_language"]:
        raise ValueError("Source and target languages must differ")
    config["duration_mode"] = "fixed"
    if (context_seconds := getattr(args, "context_seconds", None)) is not None:
        if not math.isfinite(context_seconds) or context_seconds < 0:
            raise ValueError("context_seconds must be a finite nonnegative number")
        config["context_seconds"] = context_seconds
        config["edit_context_seconds"] = min(config["edit_context_seconds"], context_seconds)
    if not 0 <= config["edit_context_seconds"] <= config["context_seconds"]:
        raise ValueError("Require 0 <= edit context <= model context")
    if config.get("merge_speaker_turns", False):
        config["speaker_turn_merge_policy"] = speaker_turn_merge_policy(
            config.get("speaker_turn_max_gap_seconds", .8), config.get("speaker_turn_max_seconds", 15.))
    if resident:
        config["execution_mode"] = "resident_gpu_v1"
    mouth_policy = STANDALONE_VISUAL_WINDOW_POLICY if mode == "lipsync" else VISUAL_WINDOW_POLICY
    config.update(composition_policy=COMPOSITION_POLICY, mouth_planning_policy=mouth_policy,
                  visual_binding_policy=VISUAL_BINDING_POLICY, asr_recognition_policy=ASR_POLICY,
                  source_timing_policy=SOURCE_TIMING_POLICY)
    return config


def other_source_languages(audio_path, audio_result, target_language):
    windows_path = JobPaths.asr_windows(audio_path)
    if not windows_path.is_file():
        return set()
    windows = read_json(windows_path)
    fingerprint = audio_result.get("audio_sha256")
    if not fingerprint or windows.get("audio_sha256") != fingerprint:
        return set()
    return {row["language"] for row in windows.get("asr_segments", [])
            if row.get("language") in SOURCE_LANGUAGES and row["language"] != target_language}


class Pipeline:
    def __init__(self, args, execute=None):
        self.args = args
        self.config = configure(args, execute is not None)
        self.job = Job(args, self.config, execute)
        self.inputs, self.paths = self.job.inputs, self.job.paths
        self.state = self.job.state
        self.soundtrack = getattr(args, "soundtrack", None)
        self.audio_only = self.config.get("output_type") == "audio"
        self.export_audio = self.audio_only or getattr(args, "export_audio", False)
        self.merge_policy = self.config.get("speaker_turn_merge_policy") if self.config.get("merge_speaker_turns") else None
        self.state["stage_order"] = [] if self.inputs.analysis_plan else [
            "prepare", "audio_nemotron3", "vision", "identity", "fusion"]
        if not self.inputs.source_audio_manifest:
            self.state["stage_order"].append("source_separation")
        if not self.inputs.dialogue:
            self.state["stage_order"] += ["source_timing", "speech"]
        if not self.soundtrack:
            self.state["stage_order"].append("audio_mix")
        if self.config.get("sync_lips", True):
            self.state["stage_order"] += ["target", "rois", "render"]
        if self.audio_only:
            skip = {"vision", "identity"}
            if self.soundtrack:
                skip.update({"source_separation", "source_timing"})
            self.state["stage_order"] = [s for s in self.state["stage_order"] if s not in skip]
        else:
            self.state["stage_order"].append("compose")
        self.state["stage_order"].append("report")
        if self.config["output_mode"] == "lipsync":
            self.state["stage_order"] = ["prepare", "vision", "speaker_diarization", "speaker_vision",
                                         "identity", "target", "rois", "render", "compose", "report"]
        self.save_state()

    def save_state(self):
        write_json(self.paths.state, self.state)

    def stage(self, name, role, module, expected, *, gpu=False, **parameters):
        if getattr(self.args, "keep_final_only", False) and (self.paths.root.parent / ".cancel").exists():
            raise RuntimeError("Dubbing job canceled")
        call = FunctionCall(module, "run_stage", serializable(parameters))
        self.job.stage(name, self.config[f"{role}_python"], call, expected, gpu=gpu)

    def preserve_same_language(self, audio_path):
        audio = read_json(audio_path)
        language = audio.get("language")
        if self.config.get("reviewed") or self.config["source_language"] != "auto" or language != self.config["target_language"]:
            return False
        if foreign_dialogue_languages(audio):
            return False
        final = self.paths.original_copy(getattr(self.args, "source_filename", None) or self.inputs.source.name)
        temporary = final.with_suffix(final.suffix + ".tmp")
        temporary.unlink(missing_ok=True)
        if self.export_audio:
            mix = self.paths.root / "mixed.wav"
            subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(self.inputs.source),
                            "-map", "0:a:0", "-vn", "-ar", "48000", "-ac", "2", str(mix)], check=True)
        if self.audio_only:
            final = mix
        elif getattr(self.args, "keep_final_only", False):
            try:
                os.link(self.inputs.source, temporary)
            except OSError:
                shutil.copyfile(self.inputs.source, temporary)
        else:
            shutil.copyfile(self.inputs.source, temporary)
        if not self.audio_only:
            temporary.replace(final)
        transcript = "".join(f"{segment['text']}\n" for segment in audio["segments"])
        subtitle_track = write_subtitles(self.paths.root / "translated.srt", ((s.get("start"), s.get("end"), s["text"]) for s in audio["segments"]))
        for name in ("source.txt", "translated.txt"):
            (self.paths.root / name).write_text(transcript, encoding="utf-8")
        write_json(self.paths.report, {
            "status": "complete", "subtitle_track": subtitle_track, "automatic": True, "source_language": language,
            "source_languages": [language], "target_language": language, "video_mode": "preserve_original", "delivery_policy": "original_unchanged",
            "translation_skipped": "auto_detected_same_as_target",
            "lipsync_report": {"rendered": [], "audio_only": [], "reason": "same_language"},
            "other_detected_languages": sorted(other_source_languages(audio_path, audio, language)),
            "translated": 0, "preserved_original": 0, "lip_edited": 0, "partial_lip_edited": 0, "audio_only": 0,
        })
        if "report" not in self.state["completed"]:
            self.state["completed"].append("report")
        self.state["stage_order"] = list(self.state["completed"])
        self.state.update(status="complete", stage="report", result_mode="passthrough_original",
                          detected_source_language=language, detected_source_languages=[language])
        self.state["final_audio" if self.audio_only else "final_video"] = str(final)
        self.state.pop("error", None)
        self.state.pop("stage_log", None)
        self.save_state()
        print(final)
        return True

    def analyze(self):
        c, p = self.config, self.paths
        if self.inputs.analysis_plan:
            plan = read_json(self.inputs.analysis_plan)
            media = read_json(p.cached_media(plan))
            if Path(media["source_video"]).resolve() != self.inputs.source:
                raise ValueError("Cached analysis belongs to another original video")
            if plan["models"]["audio"]["asr"].get("recognition_policy") != ASR_POLICY:
                raise ValueError("Cached analysis predates full-audio ASR; rebuild the analysis plan")
            if plan.get("diagnostics", {}).get("visual_binding_policy") != VISUAL_BINDING_POLICY:
                raise ValueError("Cached analysis uses an older visual binding policy; rebuild the analysis plan")
            return None if self.preserve_same_language(plan["selected_audio_result"]) else plan
        self.stage("prepare", "video", "stages.prepare.run", p.media,
                   video=self.inputs.source, work_dir=p.work, max_side=c["max_side"], audio_only=self.audio_only)
        self.stage("audio_nemotron3", "audio", "stages.recognition.run", p.recognition, gpu=True,
                   audio=p.source_audio, output=p.recognition, asr_model=c["asr_model"],
                   align_model=c["alignment_model"], diar_model=c["diar_model"], language=c["source_language"])
        if self.preserve_same_language(p.recognition):
            return None
        if self.audio_only:
            from stages.prepare.run import track_duration
            media = read_json(p.media)["source"]
            video = next(v for v in media["streams"] if v["codec_type"] == "video")
            frames = max(1, round(25 * track_duration(media, video)))
            write_json(p.vision, dict(video_path=str(self.inputs.source), fps=25, frames=frames,
                                     width=video["width"], height=video["height"], tracks=[], models={},
                                     shots=[dict(id=0, start_frame=0, end_frame=frames)]))
            write_json(p.identity, dict(tracks=[], track_to_person={}, models={}))
        else:
            self.stage("vision", "vision", "stages.speakers.run", p.vision, gpu=True,
                       video=p.working_video, audio=p.source_audio, output=p.vision, work_dir=p.vision_work,
                       s3fd_model=c["s3fd_model"], loconet_model=c["loconet_model"],
                       detection_scale=c.get("detection_scale", 1.), confidence=c.get("detection_confidence", .5),
                       grounding_model=c.get("grounding_model"))
            frames = p.vision_work / "frames"
            if getattr(self.args, "keep_final_only", False) and frames.is_dir():
                shutil.rmtree(frames)
            self.stage("identity", "identity", "stages.speakers.identity", p.identity,
                       video=p.working_video, vision=p.vision, model_dir=c["identity_model"], output=p.identity)
        self.stage("fusion", "video", "stages.speakers.bind", p.plan,
                   vision=p.vision, identity=p.identity, audio=[p.recognition], output=p.plan, mode="speaker_visual",
                   merge_speaker_turns=bool(self.merge_policy),
                   preserve_target_language=c["target_language"] if c["source_language"] == "auto" and not c.get("reviewed") else None,
                   speaker_turn_max_gap_seconds=self.merge_policy["max_gap_seconds"] if self.merge_policy else .8,
                   speaker_turn_max_seconds=self.merge_policy["max_duration_seconds"] if self.merge_policy else 15.)
        return read_json(p.plan)

    def validate_analysis(self, plan):
        selected_audio = read_json(plan["selected_audio_result"])
        language = selected_audio["language"]
        if language not in SOURCE_LANGUAGES:
            raise ValueError(f"Detected source language {language!r} is unsupported")
        requested = self.config["source_language"]
        if requested != "auto" and requested != language:
            raise ValueError("Cached analysis source language differs from this request")
        spoken = [row for row in plan["utterances"] if row.get("human_speech", True)]
        target = self.config["target_language"]
        if not self.config.get("reviewed") and language == target and not any(
            row.get("requires_translation", True) and (row.get("source_language") or language) != target
            for row in spoken
        ):
            raise ValueError("Cached analysis has no differing-language dialogue")
        source_languages = sorted({row.get("source_language") or language for row in spoken})
        self.state.update(detected_source_language=language, detected_source_languages=source_languages)
        self.save_state()
        actual = plan.get("diagnostics", {}).get("speaker_turn_merging")
        policy = {key: actual.get(key) for key in speaker_turn_merge_policy()} if actual else None
        if policy != self.merge_policy:
            raise ValueError("Analysis uses a different speaker-turn merge policy; build a new plan and dialogue")
        return language

    def separate(self, source_plan, duration):
        c, p = self.config, self.paths
        manifest = self.inputs.source_audio_manifest or p.source_audio_manifest
        if not self.inputs.source_audio_manifest:
            self.stage("source_separation", "separation", "stages.separation.run", manifest, gpu=True,
                       source_video=self.inputs.source, duration=duration, analysis_plan=source_plan,
                       output_dir=p.audio, model_dir=c["sam_audio_model"], text_encoder_dir=c["sam_audio_text_encoder"],
                       description=c["sam_audio_description"], chunk_seconds=c["sam_audio_chunk_seconds"],
                       overlap_seconds=c["sam_audio_overlap_seconds"], asr_model=c["asr_model"])
        separated = read_json(manifest)
        if Path(separated["source_video"]).resolve() != self.inputs.source or abs(separated["duration"] - duration) > 1 / 48000:
            raise ValueError("Source speech/background cache belongs to another video timeline")
        origin = "external" if self.inputs.source_audio_manifest else "sam-large-tv"
        self.state.update(selected_separation_backend=separated["metadata"].get("separation_backend", origin),
                          selected_source_audio_manifest=str(manifest),
                          selected_separation_model=separated["metadata"]["separation_model"])
        self.save_state()
        return manifest, separated

    def speak(self, source_plan, separated, language):
        c, p = self.config, self.paths
        dialogue = self.inputs.dialogue or p.dialogue
        if self.soundtrack:
            self.stage("speech", "audio", "stages.speech.soundtrack", dialogue,
                       audio=self.soundtrack, subtitles=self.args.subtitles, audio_only=self.audio_only,
                       plan=source_plan, output_dir=p.root, source_language=language,
                       target_language=c["target_language"])
        elif not self.inputs.dialogue:
            backend_keys = ("translation_url", "translation_model", "translation_backend", "translation_api_key_env",
                            "translation_options",
                            "tts_backend", "tts_model", "tts_python", "tts_url", "tts_api_key_env", "tts_voice",
                            "qwen_x_vector_only_mode", "alignment_model")
            self.stage("speech", "speech", "stages.speech.run", dialogue, gpu=c["tts_backend"] == "qwen3tts",
                       dubbing_adapter=c.get("dubbing_adapter", ""),
                       plan=source_plan, speech_source=separated["source_speech_path"], output_dir=p.speech,
                       source_language=language, target_language=c["target_language"],
                       **{key: c[key] for key in backend_keys if key in c})
        self.state["selected_dialogue_path"] = str(dialogue)
        self.save_state()
        rows = read_json(dialogue)["utterances"]
        incomplete = [row["id"] for row in rows if row.get("human_speech")
                      and row.get("requires_translation", True) and row["status"] != "translated"]
        if incomplete and not self.soundtrack:
            raise RuntimeError(f"Dialogue translation incomplete; refusing an untranslated soundtrack: {incomplete}")
        return dialogue, rows

    def render(self, source_plan, manifest, dialogue, rows, duration):
        c, p = self.config, self.paths
        if not self.soundtrack:
            self.stage("audio_mix", "audio", "stages.postprocess.audio", p.audio_mix,
                       source_manifest=manifest, dialogue=dialogue, duration=duration, output_dir=p.audio)
            required = {row["id"] for row in rows if row.get("human_speech") and row.get("requires_translation", True)}
            accepted = set(read_json(p.audio_mix)["metadata"]["accepted_replacement_ids"])
            if required - accepted:
                raise RuntimeError(f"Mix did not replace every dialogue: {sorted(required - accepted)}")
        if (p.root.parent / "translate-only").exists():
            self.state.update(status="translated")
            self.save_state()
            return
        self.finish(source_plan, dialogue)

    def finish(self, source_plan, dialogue):
        c, p = self.config, self.paths
        if self.audio_only:
            return
        if not c.get("sync_lips", True):
            source = read_json(source_plan)
            timeline = {key: source[key] for key in ("source_video", "fps", "frames")}
            timeline.update(target_audio_path=read_json(p.audio_mix)["mixed_audio_path"], jobs=[])
            write_json(p.native_plan, timeline)
            p.render_manifest.parent.mkdir(parents=True, exist_ok=True)
            write_json(p.render_manifest, {**timeline, "status": "complete"})
            return
        self.stage("target", "audio", "stages.lipsync.plan", p.render_plan,
                   plan=source_plan, dialogue=dialogue, audio_manifest=p.audio_mix, output_dir=p.root,
                   context_seconds=c["context_seconds"], edit_context_seconds=c["edit_context_seconds"])
        self.render_faces()

    def render_faces(self):
        c, p = self.config, self.paths
        self.stage("rois", "video", "stages.lipsync.crop", p.native_plan,
                   plan=p.render_plan, landmarker=c["landmarker_model"], output=p.native_plan)
        self.stage("render", "video", "stages.lipsync.run", p.render_manifest,
                   plan=p.native_plan, output_dir=p.render, server_url=tbdub_endpoints(c))

    def compose(self):
        c, p = self.config, self.paths
        self.stage("compose", "video", "stages.postprocess.run", p.compose,
                   plan=p.native_plan, manifest=p.render_manifest, output=p.final, original_video=self.inputs.source, output_mode=c["output_mode"],
                   comparison=p.comparison if c["comparison"] and not getattr(self.args, "keep_final_only", False) else None)
        if c["output_mode"] == "lipsync":
            plan = read_json(p.native_plan)
            jobs = plan["jobs"]
            binding = plan.get("speaker_binding")
            partial = bool(jobs and binding and (binding["unmatched_target_speakers"] or binding["skipped_speech_frames"]))
            write_json(p.report, {"status": "complete", "lip_edited": len(jobs),
                                  "audio_only": int(not jobs), "partial_lip_edited": int(partial),
                                  "speaker_binding": binding,
                                  "video_mode": ("partially_lip_edited" if partial else
                                                 "lip_edited" if jobs else "audio_only")})
            if "report" not in self.state["completed"]:
                self.state["completed"].append("report")
            self.state["stage"] = "report"
            return
        self.stage("report", "video", "stages.postprocess.report", p.report, run_dir=p.root)

    def lipsync(self):
        c, p = self.config, self.paths
        target = Path(self.args.target_audio).resolve()
        self.stage("prepare", "video", "stages.prepare.run", p.media,
                   video=self.inputs.source, work_dir=p.work, max_side=c["max_side"], video_only=True,
                   target_audio=target, include_source_audio=True, timed=bool(c.get("input_subtitles")))
        vision_options = dict(video=p.working_video, work_dir=p.vision_work, s3fd_model=c["s3fd_model"],
                              detection_scale=c.get("detection_scale", 1.),
                              confidence=c.get("detection_confidence", .5))
        self.stage("vision", "vision", "stages.speakers.run", p.vision, gpu=True,
                   output=p.vision, **vision_options)
        vision = read_json(p.vision)
        source_audio = read_json(p.media)["analysis_audio"]
        scored_vision, identity, diarization = p.vision, None, None
        if len(vision["tracks"]) > 1 and source_audio:
            diarization = p.root / "speaker_diarization.json"
            self.stage("speaker_diarization", "audio", "stages.recognition.diarization", diarization, gpu=True,
                       source_audio=source_audio, target_audio=target, duration=vision["frames"] / vision["fps"],
                       diar_model=c["diar_model"], output=diarization)
            turns = read_json(diarization)
            if turns["source"] and (turns["target"] or c.get("input_subtitles")):
                scored_vision = p.root / "speaker_vision.json"
                self.stage("speaker_vision", "vision", "stages.speakers.run", scored_vision, gpu=True,
                           audio=source_audio, loconet_model=c["loconet_model"], output=scored_vision, **vision_options)
        if len(vision["tracks"]) > 1:
            identity = p.identity
            self.stage("identity", "identity", "stages.speakers.identity", identity,
                       video=p.working_video, vision=scored_vision, model_dir=c["identity_model"], output=identity)
        skipped = set()
        if scored_vision == p.vision:
            skipped.add("speaker_vision")
        if diarization is None:
            skipped.add("speaker_diarization")
        if identity is None:
            skipped.add("identity")
        if skipped:
            self.state["stage_order"] = [stage for stage in self.state["stage_order"] if stage not in skipped]
            self.save_state()
        self.stage("target", "video", "stages.lipsync.standalone", p.render_plan,
                   vision=scored_vision, audio=target, output=p.render_plan,
                   landmarker=c["landmarker_model"], identity=identity, diarization=diarization,
                   cues=c.get("input_subtitles"))
        self.render_faces()

    def dub(self):
        plan = self.analyze()
        if plan is None:
            return False
        language = self.validate_analysis(plan)
        source_plan = self.inputs.analysis_plan or self.paths.plan
        duration = plan["frames"] / plan["fps"]
        if self.config.get("output_type") == "audio" and self.soundtrack:
            manifest = separated = None
        else:
            manifest, separated = self.separate(source_plan, duration)
        if separated and not self.inputs.dialogue:
            self.stage("source_timing", "audio", "stages.recognition.boundaries", self.paths.timed_plan, gpu=True,
                       plan=source_plan, speech_source=separated["source_speech_path"],
                       source_mix=separated["source_mix_path"], asr_model=self.config["asr_model"],
                       align_model=self.config["alignment_model"], source_language=language, output=self.paths.timed_plan)
            source_plan = self.paths.timed_plan
        dialogue, rows = self.speak(source_plan, separated, language)
        self.render(source_plan, manifest, dialogue, rows, duration)
        return self.state["status"] != "translated"

    def run(self):
        try:
            if self.config["output_mode"] == "lipsync":
                self.lipsync()
            elif (self.paths.root.parent / "finish-only").exists():
                self.finish(self.paths.timed_plan, self.paths.dialogue)
            elif not self.dub():
                return
            if self.export_audio:
                shutil.copyfile(read_json(self.paths.audio_mix)["mixed_audio_path"], self.paths.root / "mixed.wav")
            if self.audio_only:
                self.stage("report", "video", "stages.postprocess.report", self.paths.report, run_dir=self.paths.root)
            else:
                self.compose()
                if self.config.get("sync_lips", True):
                    report = read_json(self.paths.report)
                    track = report.get("subtitle_track", {}).get("segments", [])
                    report["lipsync_report"] = lip_report(read_json(self.paths.compose), read_json(self.paths.native_plan), track)
                    write_json(self.paths.report, report)
        except BaseException as error:
            self.state.update(status="failed", error=str(error))
            self.save_state()
            raise
        self.state.pop("error", None)
        result = self.paths.root / "mixed.wav" if self.audio_only else self.paths.final
        self.state["final_audio" if self.audio_only else "final_video"] = str(result)
        self.state["status"] = "complete"
        self.save_state()
        print(result)


def run(args, execute=None):
    return Pipeline(args, execute).run()
