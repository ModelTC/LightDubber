"""Execute a saved workflow in an isolated GPU process."""

import argparse
import json
import os
import traceback
from pathlib import Path

from runtime.processes import StagePool
from runtime.utils import write_json
from workflow.engine import execute


def node_snapshot(node):
    return {key: value for key, value in node.items() if key not in {"artifacts", "signatures"}}


class RunContext:
    def __init__(self, path):
        self.path = path
        self.request = json.loads(path.read_text())
        self.config_path = path.parent / "config.json"
        self.config = self.request["config"]
        write_json(self.config_path, self.config)
        self.pool = None
        self.state = {"status": "running", "nodes": {}}

    def dispatch(self, python, call, log_path, environment):
        if self.pool is None:
            self.pool = StagePool(
                self.config,
                self.config_path,
                int(os.environ["CUDA_VISIBLE_DEVICES"]),
                self.path.parent / "engines",
                warmup=False,
            )
        return self.pool.execute(python, call, log_path, environment)

    def publish(self, event):
        self.state["nodes"][event["node_id"]] = node_snapshot(event)
        write_json(self.path.parent / "progress.json", self.state)

    def source(self, upload_id):
        return Path(self.request["sources"][upload_id])

    def run(self):
        try:
            result = execute(
                self.request["graph"],
                self.config,
                Path(self.request["cache_directory"]),
                self.source,
                emit=self.publish,
                target=self.request.get("target"),
                execute_call=self.dispatch,
            )
            result["nodes"] = {key: node_snapshot(node) for key, node in result["nodes"].items()}
            write_json(self.path.parent / "result.json", result)
            if result["status"] != "succeeded":
                raise RuntimeError(result.get("error", "节点运行失败"))
        except Exception as error:
            write_json(self.path.parent / "failure.json", {"error": str(error)})
            traceback.print_exc()
            raise
        finally:
            if self.pool is not None:
                self.pool.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    RunContext(parser.parse_args().request).run()
