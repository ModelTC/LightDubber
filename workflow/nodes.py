"""Stage adapters with stable typed ports for the video-dubbing canvas."""

from runtime.config import tbdub_endpoints
from stages.postprocess.intervals import lip_report
from runtime.languages import DUBBING_LANGUAGES, SOURCE_LANGUAGES
from workflow.edits import edit_dialogue, edit_faces, edit_translations
from workflow.engine import read_json, write_json
from workflow.registry import Node, parameter, port, register

TRANSLATION_CONFIG = ("translation_url", "translation_model", "translation_backend", "translation_api_key_env", "translation_options")
SPEECH_CONFIG = ("tts_model", "tts_backend", "tts_python", "tts_url", "tts_api_key_env", "tts_voice",
                 "qwen_x_vector_only_mode", "alignment_model")
SEPARATION_CONFIG = ("sam_audio_model", "sam_audio_text_encoder")
EDIT_PARAMETERS = (parameter("edits", "json", "人工修改", []),)


def artifact(context, name, value):
    path = context.directory / name
    write_json(path, value)
    return str(path)


@register
class SourceVideo(Node):
    title, category = "输入视频", "输入"
    description = "选择已上传的原始视频。"
    outputs = (port("video", "VIDEO"),)
    parameters = (parameter("upload_id", "string", "视频", ""),)

    def execute(self, context, inputs, parameters):
        return {"video": str(context.resolve_source(parameters["upload_id"]))}


@register
class Prepare(Node):
    code_dependencies = ('stages/prepare',)
    title, category = "准备音视频", "识别"
    description = "创建统一的视频、音轨和时间轴。"
    inputs, outputs = (port("video", "VIDEO"),), (port("media", "MEDIA"),)
    parameters = (parameter("max_side", "integer", "画面最大边长（0 为原尺寸）", 0, min=0, max=4096),)

    def execute(self, context, inputs, parameters):
        context.call("video", "stages.prepare.run", video=inputs["video"], work_dir=context.directory,
                     max_side=parameters["max_side"])
        return {"media": str(context.directory / "media.json")}


@register
class Recognition(Node):
    code_dependencies = ('stages/recognition',)
    title, category = "识别对白与声音", "识别"
    description = "Qwen3 ASR、时间对齐及 Nemotron 说话人区间。"
    inputs, outputs = (port("media", "MEDIA"),), (port("recognition", "RECOGNITION"),)
    parameters = (parameter("language", "select", "原语言", "auto", options=["auto", *SOURCE_LANGUAGES]),)
    config_keys = ("asr_model", "alignment_model", "diar_model")

    def execute(self, context, inputs, parameters):
        media, c = read_json(inputs["media"]), context.config
        output = context.directory / "recognition.json"
        context.call("audio", "stages.recognition.run", audio=media["analysis_audio"], output=output,
                     language=parameters["language"], asr_model=c["asr_model"], align_model=c["alignment_model"], diar_model=c["diar_model"])
        return {"recognition": str(output)}


@register
class Faces(Node):
    code_dependencies = ('stages/speakers',)
    title, category = "检测人脸与发言", "识别"
    description = "检测人脸轨迹、说话口型并关联跨镜头身份。"
    inputs, outputs = (port("media", "MEDIA"),), (port("faces", "FACES"),)
    parameters = (parameter("confidence", "number", "检测置信度", .5, min=0, max=1),)
    config_keys = ("s3fd_model", "loconet_model", "identity_model", "grounding_model", "detection_scale")

    def execute(self, context, inputs, parameters):
        media, c = read_json(inputs["media"]), context.config
        vision, identity = context.directory / "vision.json", context.directory / "identity.json"
        context.call("vision", "stages.speakers.run", video=media["working_video"], audio=media["analysis_audio"],
                     output=vision, work_dir=context.directory / "work", s3fd_model=c["s3fd_model"], loconet_model=c["loconet_model"],
                     detection_scale=c.get("detection_scale", 1.), confidence=parameters["confidence"], grounding_model=c.get("grounding_model"))
        context.call("identity", "stages.speakers.identity", video=media["working_video"], vision=vision,
                     model_dir=c["identity_model"], output=identity)
        return {"faces": artifact(context, "faces.json", {"vision": str(vision), "identity": str(identity)})}


@register
class SpeakerBinding(Node):
    code_dependencies = ('stages/speakers/bind.py', 'stages/speakers/utils.py', 'stages/recognition/mixed_language.py')
    title, category = "绑定人物与台词", "识别"
    description = "融合声学、口型与人物身份，合并连续对白。"
    inputs = (port("recognition", "RECOGNITION"), port("faces", "FACES"))
    outputs = (port("plan", "PLAN"),)
    parameters = (parameter("merge_turns", "boolean", "合并连续对白", True),
                  parameter("max_gap", "number", "合并最大间隔（秒）", .8, min=0, max=5),
                  parameter("max_duration", "number", "对白最长时长（秒）", 15., min=1, max=60))

    def execute(self, context, inputs, parameters):
        from stages.recognition.mixed_language import split_dialogue_languages

        faces = read_json(inputs["faces"])
        recognition = artifact(context, "recognition.json", split_dialogue_languages(read_json(inputs["recognition"])))
        output = context.directory / "plan.json"
        context.call("video", "stages.speakers.bind", vision=faces["vision"], identity=faces["identity"],
                     audio=[recognition], output=output, mode="speaker_visual",
                     merge_speaker_turns=parameters["merge_turns"], speaker_turn_max_gap_seconds=parameters["max_gap"],
                     speaker_turn_max_seconds=parameters["max_duration"])
        return {"plan": str(output)}


@register
class FaceEdit(Node):
    code_dependencies = ('workflow/edits.py',)
    title, category, editor = "修正人脸", "人工编辑", "faces"
    description = "修改人物 ID、逐帧检测框，或补充及删除轨迹。"
    inputs, outputs = (port("plan", "PLAN"),), (port("plan", "PLAN"),)
    parameters = EDIT_PARAMETERS

    def execute(self, context, inputs, parameters):
        return {"plan": artifact(context, "plan.json", edit_faces(read_json(inputs["plan"]), parameters["edits"]))}


@register
class DialogueEdit(Node):
    code_dependencies = ('workflow/edits.py',)
    title, category, editor = "编辑对白与时间", "人工编辑", "dialogue"
    description = "修正原文、句首句尾和说话人，可增删对白。"
    inputs, outputs = (port("plan", "PLAN"),), (port("plan", "PLAN"),)
    parameters = EDIT_PARAMETERS

    def execute(self, context, inputs, parameters):
        return {"plan": artifact(context, "plan.json", edit_dialogue(read_json(inputs["plan"]), parameters["edits"]))}


@register
class Separation(Node):
    code_dependencies = ('stages/separation', 'stages/postprocess/utils.py', 'stages/recognition/model.py')
    title, category = "分离对白与背景", "音频"
    description = "分离对白与背景，自动复核背景中的原对白并局部清理；按原时间轴试听，首轮对白用于音色克隆。"
    inputs = (port("media", "MEDIA"), port("plan", "PLAN"))
    outputs = (port("audio", "AUDIO"),)
    parameters = (parameter("passes", "integer", "本节点处理轮数", 1, min=1, max=8),
                  parameter("description", "string", "提取声音描述", "speech"),
                  parameter("seed", "integer", "随机种子", 42, min=0, max=2147483647))
    config_keys = (*SEPARATION_CONFIG, "sam_audio_chunk_seconds", "sam_audio_overlap_seconds", "asr_model")

    def execute(self, context, inputs, parameters):
        media, plan, c = read_json(inputs["media"]), read_json(inputs["plan"]), context.config
        context.call("separation", "stages.separation.run", source_video=media["source_video"], output_dir=context.directory,
                     duration=plan["frames"] / plan["fps"], model_dir=c["sam_audio_model"], text_encoder_dir=c["sam_audio_text_encoder"],
                     description=parameters["description"], seed=parameters["seed"], passes=parameters["passes"],
                     chunk_seconds=c["sam_audio_chunk_seconds"], overlap_seconds=c["sam_audio_overlap_seconds"], analysis_plan=inputs["plan"], asr_model=c["asr_model"])
        return {"audio": str(context.directory / "source_audio.json")}


@register
class RefineSeparation(Separation):
    code_dependencies = ('stages/separation', 'stages/postprocess/utils.py', 'stages/recognition/model.py')
    title = "继续清理背景"
    description = "继续处理上一节点的背景；累计记录每轮试听，保留原时间轴和首轮克隆参考。"
    inputs = (port("audio", "AUDIO"),)

    def execute(self, context, inputs, parameters):
        c = context.config
        context.call("separation", "stages.separation.run", "refine_stage", source_manifest=inputs["audio"],
                     output_dir=context.directory, model_dir=c["sam_audio_model"], text_encoder_dir=c["sam_audio_text_encoder"],
                     description=parameters["description"], seed=parameters["seed"], passes=parameters["passes"],
                     chunk_seconds=c["sam_audio_chunk_seconds"], overlap_seconds=c["sam_audio_overlap_seconds"])
        return {"audio": str(context.directory / "source_audio.json")}


@register
class Translation(Node):
    code_dependencies = ('workflow/speech.py', 'stages/speech', 'stages/recognition', 'stages/speakers/bind.py', 'stages/speakers/utils.py')
    title, category = "翻译台词", "翻译与配音"
    description = "结合上下文和可用时长生成译文。"
    inputs, outputs = (port("plan", "PLAN"), port("audio", "AUDIO")), (port("translation", "TRANSLATION"),)
    parameters = (parameter("target_language", "select", "目标语言", "en", options=list(DUBBING_LANGUAGES)),)
    config_keys = TRANSLATION_CONFIG

    def execute(self, context, inputs, parameters):
        context.call("speech", "workflow.speech", "translate_stage", plan=inputs["plan"], source_manifest=inputs["audio"],
                     output_dir=context.directory, config=context.config, target_language=parameters["target_language"])
        return {"translation": str(context.directory / "translation.json")}


@register
class TranslationEdit(Node):
    code_dependencies = ('workflow/edits.py',)
    title, category, editor = "编辑译文", "人工编辑", "translation"
    description = "逐句修改译文，后续配音使用保存的文字。"
    inputs, outputs = (port("translation", "TRANSLATION"),), (port("translation", "TRANSLATION"),)
    parameters = EDIT_PARAMETERS

    def execute(self, context, inputs, parameters):
        document = edit_translations(read_json(inputs["translation"]), parameters["edits"])
        return {"translation": artifact(context, "translation.json", document)}


@register
class TTS(Node):
    code_dependencies = ('workflow/speech.py', 'stages/speech', 'stages/recognition', 'stages/speakers/bind.py', 'stages/speakers/utils.py')
    title, category = "克隆音色并配音", "翻译与配音"
    description = "按时长合成配音，自动译文可重译；人工译文保持原文。"
    inputs, outputs = (port("translation", "TRANSLATION"), port("audio", "AUDIO")), (port("dialogue", "DIALOGUE"),)
    parameters = (parameter("takes", "integer", "每句最多尝试次数", 3, min=1, max=3),
                  parameter("seed", "integer", "随机种子", 42, min=0, max=2147483647))
    config_keys = (*SPEECH_CONFIG, *TRANSLATION_CONFIG)

    def execute(self, context, inputs, parameters):
        context.call("speech", "workflow.speech", "synthesize_stage", translation=inputs["translation"],
                     source_manifest=inputs["audio"], output_dir=context.directory, config=context.config,
                     workflow_dir=context.workflow_dir, seed=parameters["seed"], takes=parameters["takes"])
        return {"dialogue": str(context.directory / "dialogue.json")}


@register
class AudioMix(Node):
    code_dependencies = ('stages/postprocess/audio.py', 'stages/postprocess/utils.py')
    title, category = "对白与背景混音", "合成"
    description = "保留背景，将译音放回原始视频时间轴。"
    inputs, outputs = (port("audio", "AUDIO"), port("dialogue", "DIALOGUE")), (port("mix", "MIX"),)

    def execute(self, context, inputs, parameters):
        dialogue = read_json(inputs["dialogue"])
        context.call("audio", "stages.postprocess.audio", source_manifest=inputs["audio"], dialogue=inputs["dialogue"],
                     duration=dialogue["duration"], output_dir=context.directory)
        return {"mix": str(context.directory / "audio_mix.json")}


@register
class LipSyncPlan(Node):
    code_dependencies = ('stages/lipsync', 'stages/speech/timing.py')
    title, category = "准备口型区域", "口型"
    description = "根据修正后的人物轨迹和配音生成脸部编辑区域。"
    inputs = (port("plan", "PLAN"), port("dialogue", "DIALOGUE"), port("mix", "MIX"))
    outputs = (port("plan", "RENDER_PLAN"),)
    parameters = (parameter("context_seconds", "number", "上下文时长（秒）", .7, min=0, max=5),
                  parameter("edit_context_seconds", "number", "编辑延展（秒）", .6, min=0, max=5))
    config_keys = ("landmarker_model",)

    def execute(self, context, inputs, parameters):
        if parameters["edit_context_seconds"] > parameters["context_seconds"]:
            raise ValueError("Edit context must not exceed model context")
        context.call("audio", "stages.lipsync.plan", plan=inputs["plan"], dialogue=inputs["dialogue"],
                     audio_manifest=inputs["mix"], output_dir=context.directory, **parameters)
        native = context.directory / "native_plan.json"
        context.call("video", "stages.lipsync.crop", plan=context.directory / "render_plan.json", output=native,
                     landmarker=context.config["landmarker_model"])
        return {"plan": str(native)}


@register
class TBDub(Node):
    code_dependencies = ('stages/lipsync',)
    title, category = "TBDub · LightX2V", "口型"
    description = "将每段需编辑的口型分给空闲的 LightX2V 实例。"
    inputs, outputs = (port("plan", "RENDER_PLAN"),), (port("render", "RENDER"),)
    config_keys = ("tbdub_url", "tbdub_urls")

    def execute(self, context, inputs, parameters):
        context.call("video", "stages.lipsync.run", plan=inputs["plan"], output_dir=context.directory,
                     server_url=tbdub_endpoints(context.config),
                     cache=context.workflow_dir / "lip_segments" if context.workflow_dir else None)
        return {"render": str(context.directory / "render_manifest.json")}


@register
class Compose(Node):
    code_dependencies = ('stages/postprocess', 'stages/lipsync/timeline.py')
    title, category = "输出翻译视频", "合成"
    description = "贴回口型画面并封装最终声音，可生成原片对比。"
    inputs = (port("plan", "RENDER_PLAN"), port("render", "RENDER"))
    outputs = (port("video", "VIDEO"), port("report", "REPORT"))
    parameters = (parameter("comparison", "boolean", "生成并排对比", True),)

    def execute(self, context, inputs, parameters):
        video = context.directory / "final.mp4"
        comparison = context.directory / "comparison.mp4" if parameters["comparison"] else None
        context.call("video", "stages.postprocess.run", plan=inputs["plan"], manifest=inputs["render"], output=video,
                     comparison=comparison)
        path = video.with_suffix(".json")
        result, plan = read_json(path), read_json(inputs["plan"])
        lines = read_json(plan["dialogue"])["utterances"]
        cues = [r for r in lines if r.get("status") == "translated"]
        result["lipsync_report"] = lip_report(result, plan, cues)
        if "lines" in result["lipsync_report"]:
            result["lipsync_report"]["lines"]["translated"] = len(cues)
        write_json(path, result)
        return {"video": str(video), "report": str(path)}
