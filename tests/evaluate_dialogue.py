"""Run the dialogue fixtures against a local translator and print both drafts for comparison."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

from runtime.clients import create_translator
from stages.speech.review import review_translations
from stages.speech.scene import analyze_scene
from stages.speech.translation import timed_translation_prompt, translation_system_prompt


def fixture_lines(case):
    time = 0
    rows = []
    for i, (speaker, duration, text) in enumerate(case["turns"]):
        rows.append(dict(id=f"u{i}", start=time, end=time + duration, window_start=time,
                         window_end=time + duration + .12, tts_duration=duration,
                         status="pending", speaker_id=speaker, text=text))
        time += duration + .12
    return rows


def evaluate(case, port, model):
    config = SimpleNamespace(source_language=case.get("from", "zh"), target_language=case.get("to", "en"),
                             translation_url=f"http://127.0.0.1:{port}/v1", translation_backend="vllm",
                             translation_model=model, translation_options={}, translation_api_key_env="")
    rows = case.get("records") or fixture_lines(case)

    def translate(row):
        prompt = timed_translation_prompt(row, rows, config.source_language, config.target_language, scene)
        translator = create_translator(config)
        try:
            return translator(prompt, system=translation_system_prompt(config.target_language, row))
        finally:
            translator.close()

    with tempfile.TemporaryDirectory() as directory, redirect_stdout(sys.stderr):
        scene = analyze_scene(rows, config, directory)
        draft = case.get("draft")
        if draft is None:
            with ThreadPoolExecutor(max_workers=4) as pool:
                draft = list(pool.map(translate, rows))
        for row, line in zip(rows, draft, strict=True):
            row["target_text"] = line
        reviewed, summary = review_translations(rows, case.get("plan", {}), config, directory, scene)
    return {"scene": case["scene"], "check": case["check"], "source": [row["text"] for row in rows],
            "draft": draft, "reviewed": [row["target_text"] for row in reviewed], "issues": summary["source_issues"],
            "notes": scene}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", default="qwen35-dubbing")
    args = parser.parse_args()
    cases = json.loads(Path(__file__).with_name("fixtures").joinpath("dialogue_quality.json").read_text())
    for case in cases:
        print(json.dumps(evaluate(case, args.port, args.model), ensure_ascii=False), flush=True)
