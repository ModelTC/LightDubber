"""Run a saved workflow through the shared GPU scheduler."""

import argparse
import json
import os
import traceback
from pathlib import Path

from runtime.scheduler import StageClient
from runtime.utils import write_json
from stages.recognition.mixed_language import foreign_dialogue_languages
from workflow.engine import execute, validate_graph


def node_snapshot(node):
    return {key: value for key, value in node.items() if key not in {"artifacts", "signatures"}}


class RunContext:
    def __init__(self, path):
        self.path = path
        self.request = json.loads(path.read_text())
        self.config = self.request["config"]
        self.pool = StageClient(os.environ["DUB_STAGE_SOCKET"])
        _, _, order = validate_graph(self.request["graph"], self.request.get("target"))
        self.state = {"status": "running", "nodes": {}, "order": order}

    def publish(self, event):
        self.state["nodes"][event["node_id"]] = node_snapshot(event)
        write_json(self.path.parent / "progress.json", self.state)

    def source(self, upload_id):
        return Path(self.request["sources"][upload_id])

    def execute_to(self, target):
        return execute(
            self.request["graph"], self.config, Path(self.request["cache_directory"]),
            self.source, emit=self.publish, target=target, execute_call=self.pool.execute,
        )

    def translate(self):
        target = self.request.get("target")
        if not self.request.get("check_language"):
            return self.execute_to(target)
        params = {node["id"]: node.get("params", {}) for node in self.request["graph"]["nodes"]}
        if (not {"recognition", "translation", "translation_edit"} <= params.keys()
                or params["recognition"].get("language", "auto") != "auto" or params["translation_edit"].get("edits")):
            return self.execute_to(target)
        result = self.execute_to("recognition")
        if result["status"] != "succeeded":
            return result
        path = result["nodes"]["recognition"]["outputs"]["recognition"]
        audio = json.loads(Path(path).read_text())
        if (audio.get("segments") and audio.get("language") == params["translation"].get("target_language")
                and not foreign_dialogue_languages(audio)):
            result["translation_skipped"] = True
            return result
        return self.execute_to(target)

    def run(self):
        try:
            result = self.translate()
            result["nodes"] = {key: node_snapshot(node) for key, node in result["nodes"].items()}
            write_json(self.path.parent / "result.json", result)
            if result["status"] != "succeeded":
                raise RuntimeError(result.get("error", "节点运行失败"))
        except Exception as error:
            write_json(self.path.parent / "failure.json", {"error": str(error)})
            traceback.print_exc()
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    RunContext(parser.parse_args().request).run()
