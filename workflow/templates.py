"""Default wiring is ordinary graph data, shared by API and regression runs."""

from workflow.registry import node_type


def default_graph(upload_id="", target_language="en"):
    layout = [
        ("source", "SourceVideo", 40, 40, {"upload_id": upload_id}),
        ("prepare", "Prepare", 40, 300, {}),
        ("recognition", "Recognition", 350, 40, {}),
        ("faces", "Faces", 350, 300, {}),
        ("binding", "SpeakerBinding", 350, 560, {}),
        ("face_edit", "FaceEdit", 660, 40, {}),
        ("dialogue_edit", "DialogueEdit", 660, 300, {}),
        ("separation", "Separation", 660, 560, {}),
        ("translation", "Translation", 970, 40, {"target_language": target_language}),
        ("translation_edit", "TranslationEdit", 970, 300, {}),
        ("tts", "TTS", 970, 560, {}),
        ("mix", "AudioMix", 1280, 40, {}),
        ("lip_plan", "LipSyncPlan", 1280, 300, {}),
        ("tbdub", "TBDub", 1280, 560, {}),
        ("compose", "Compose", 1280, 820, {}),
    ]
    nodes = [{"id": key, "type": kind, "position": {"x": x, "y": y},
              "params": node_type(kind).defaults() | params} for key, kind, x, y, params in layout]
    links = [
        ("source", "video", "prepare", "video"),
        ("prepare", "media", "recognition", "media"),
        ("prepare", "media", "faces", "media"),
        ("recognition", "recognition", "binding", "recognition"),
        ("faces", "faces", "binding", "faces"),
        ("binding", "plan", "face_edit", "plan"),
        ("face_edit", "plan", "dialogue_edit", "plan"),
        ("prepare", "media", "separation", "media"),
        ("dialogue_edit", "plan", "separation", "plan"),
        ("dialogue_edit", "plan", "translation", "plan"),
        ("separation", "audio", "translation", "audio"),
        ("translation", "translation", "translation_edit", "translation"),
        ("translation_edit", "translation", "tts", "translation"),
        ("separation", "audio", "tts", "audio"),
        ("separation", "audio", "mix", "audio"),
        ("tts", "dialogue", "mix", "dialogue"),
        ("dialogue_edit", "plan", "lip_plan", "plan"),
        ("tts", "dialogue", "lip_plan", "dialogue"),
        ("mix", "mix", "lip_plan", "mix"),
        ("lip_plan", "plan", "tbdub", "plan"),
        ("lip_plan", "plan", "compose", "plan"),
        ("tbdub", "render", "compose", "render"),
    ]
    return {"nodes": nodes, "edges": [{"id": f"edge_{i}", "source": a, "source_port": out,
                                        "target": b, "target_port": inp}
                                       for i, (a, out, b, inp) in enumerate(links)]}
