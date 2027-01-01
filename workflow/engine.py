"""Validate typed DAGs and execute immutable, content-addressed node results."""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import os
import re
import subprocess
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from runtime.config import ROOT
from runtime.environment import native_environment
from runtime.execution import FunctionCall, serializable
from workflow.registry import node_type

IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class WorkflowCanceled(Exception):
    pass


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(serializable(value), ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def fingerprint(path):
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return {"sha256": digest.hexdigest(), "size": path.stat().st_size}


def cached_result(path, key):
    try:
        cached = read_json(path)
        outputs = cached["outputs"]
        if (cached["cache_key"] == key and outputs and
                all(fingerprint(file) == cached["signatures"][name] for name, file in outputs.items()) and
                all(Path(file).is_file() and Path(file).stat().st_size == size
                    for file, size in cached.get("artifacts", {}).items())):
            return cached
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def digest(value):
    return hashlib.sha256(json.dumps(serializable(value), sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def normalized_parameters(node, values):
    if not isinstance(values, dict):
        raise ValueError("Node params must be an object")
    if node.__name__ == "Compose" and "transition_seconds" in values:
        values = {key: value for key, value in values.items() if key != "transition_seconds"}
    definitions = {item["name"]: item for item in node.parameters}
    unexpected = set(values) - set(definitions)
    if unexpected:
        raise ValueError(f"Unknown parameters for {node.__name__}: {sorted(unexpected)}")
    parameters = node.defaults() | values
    for name, value in parameters.items():
        spec = definitions[name]
        kind = spec["type"]
        valid = {"string": isinstance(value, str), "number": type(value) in (int, float),
                 "integer": type(value) is int, "boolean": type(value) is bool,
                 "json": isinstance(value, (dict, list)), "select": isinstance(value, str)}[kind]
        if not valid:
            raise ValueError(f"Invalid {name}: expected {kind}")
        if kind in ("number", "integer"):
            if not math.isfinite(value) or value < spec.get("min", -math.inf) or value > spec.get("max", math.inf):
                raise ValueError(f"{name} is outside the allowed range")
        if kind == "number":
            parameters[name] = float(value)
        if "options" in spec and value not in spec["options"]:
            raise ValueError(f"Invalid {name} choice")
    json.dumps(parameters, allow_nan=False)
    return parameters


def validate_graph(graph, target=None, require_inputs=True):
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list) or not isinstance(graph.get("edges"), list):
        raise ValueError("A workflow needs nodes and edges arrays")
    nodes, incoming, outgoing = {}, {}, {}
    if len(graph["nodes"]) > 200 or (require_inputs and not graph["nodes"]):
        raise ValueError("An executable workflow must contain 1 to 200 nodes")
    for raw in graph["nodes"]:
        if not isinstance(raw, dict):
            raise ValueError("Each node must be an object")
        key = raw.get("id", "")
        if not isinstance(key, str) or not IDENTIFIER.fullmatch(key) or key in nodes:
            raise ValueError("Node IDs must be unique alphanumeric identifiers")
        cls = node_type(raw.get("type"))
        nodes[key] = {**raw, "params": normalized_parameters(cls, raw.get("params", {}))}
        incoming[key], outgoing[key] = {}, []
    edge_ids = set()
    for edge in graph["edges"]:
        if not isinstance(edge, dict):
            raise ValueError("Each edge must be an object")
        edge_id = edge.get("id", "")
        if not isinstance(edge_id, str) or not IDENTIFIER.fullmatch(edge_id) or edge_id in edge_ids:
            raise ValueError("Edge IDs must be unique alphanumeric identifiers")
        edge_ids.add(edge_id)
        source, target_id = edge.get("source"), edge.get("target")
        if source not in nodes or target_id not in nodes:
            raise ValueError("Connection references an absent node")
        source_ports = {p["name"]: p for p in node_type(nodes[source]["type"]).outputs}
        target_ports = {p["name"]: p for p in node_type(nodes[target_id]["type"]).inputs}
        out, inp = edge.get("source_port"), edge.get("target_port")
        if out not in source_ports or inp not in target_ports:
            raise ValueError("Connection references an absent port")
        if source_ports[out]["type"] != target_ports[inp]["type"]:
            raise ValueError(f"Port type mismatch: {source}.{out} → {target_id}.{inp}")
        if inp in incoming[target_id]:
            raise ValueError(f"Input {target_id}.{inp} already has a connection")
        incoming[target_id][inp] = (source, out)
        outgoing[source].append(target_id)
    indegree = {key: len({v[0] for v in ports.values()}) for key, ports in incoming.items()}
    ready = deque(key for key in nodes if indegree[key] == 0)
    order = []
    while ready:
        key = ready.popleft()
        order.append(key)
        for child in dict.fromkeys(outgoing[key]):
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if len(order) != len(nodes):
        raise ValueError("Workflow contains a cycle")
    selected = set(nodes)
    if target is not None:
        if target not in nodes:
            raise ValueError("Requested execution node does not exist")
        selected, pending = set(), [target]
        while pending:
            key = pending.pop()
            if key not in selected:
                selected.add(key)
                pending.extend(parent for parent, _ in incoming[key].values())
    for key in selected:
        for port in node_type(nodes[key]["type"]).inputs:
            if require_inputs and port["required"] and port["name"] not in incoming[key]:
                raise ValueError(f"Connect required input {key}.{port['name']}")
    return nodes, incoming, [key for key in order if key in selected]


@dataclass
class Context:
    config: dict
    directory: Path
    log: Path
    resolve_source: object
    canceled: object
    execute_call: object = None
    workflow_dir: Path = None

    def call(self, role, module, function="run_stage", **parameters):
        if self.canceled():
            raise WorkflowCanceled
        python = self.config[f"{role}_python"]
        call = FunctionCall(module, function, serializable(parameters))
        environment = native_environment(python, dict(os.environ, DUB_STAGE_LOG=str(self.log)))
        if "gpu" in self.config:
            environment["CUDA_VISIBLE_DEVICES"] = str(self.config["gpu"])
        if self.execute_call is not None:
            return self.execute_call(python, call, self.log, environment)
        with self.log.open("a") as log:
            process = subprocess.Popen([python, "-m", "runtime.execution"], cwd=ROOT,
                                       env=environment, stdin=subprocess.PIPE, stdout=log, stderr=log,
                                       text=True, start_new_session=True)
            process.stdin.write(json.dumps(call.payload()))
            process.stdin.close()
            while process.poll() is None:
                if self.canceled():
                    import signal
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                    raise WorkflowCanceled
                time.sleep(.1)
            if process.returncode:
                raise RuntimeError(f"{module} failed. See node log for details.")



def implementation_signature(cls):
    """Only code used by this node participates in its cache key."""
    dependencies = ("workflow/engine.py", "workflow/registry.py", "runtime", *cls.code_dependencies)
    files = set()
    for name in dependencies:
        path = ROOT / name
        files.update(path.rglob("*.py") if path.is_dir() else [path])
    module = inspect.getmodule(cls)
    helpers = {name: inspect.getsource(value) for name, value in vars(module).items()
               if inspect.isfunction(value) and value.__module__ == cls.__module__}
    return {"classes": [inspect.getsource(base) for base in cls.__mro__ if base is not object],
            "helpers": helpers, "schema": cls.schema(),
            "files": {str(path.relative_to(ROOT)): fingerprint(path) for path in sorted(files)}}


def execute(graph, config, output_dir, resolve_source, emit=None, target=None, canceled=None, execute_call=None, imported=None):
    nodes, incoming, order = validate_graph(graph, target)
    root = Path(output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    emit = emit or (lambda event: None)
    canceled = canceled or (lambda: False)
    implementations = {name: implementation_signature(node_type(name))
                       for name in {nodes[key]["type"] for key in order}}
    state = {"status": "running", "nodes": {}, "order": order, "started_at": time.time()}
    snapshot = root / "runs" / f"{time.time_ns()}.json"
    write_json(snapshot, {"graph": graph, "target": target, "started_at": state["started_at"]})
    inputs, current = {}, None
    try:
        for current in order:
            if canceled():
                raise WorkflowCanceled
            node = nodes[current]
            cls = node_type(node["type"])
            inputs = {name: state["nodes"][parent]["outputs"][port] for name, (parent, port) in incoming[current].items()}
            references = {name: fingerprint(path) for name, path in inputs.items()}
            node_config = {key: config.get(key) for key in cls.config_keys}
            source = resolve_source(node["params"]["upload_id"]) if node["type"] == "SourceVideo" else None
            source_signature = fingerprint(source) if source else None
            source_ids = {source_signature["sha256"]} if source_signature else {
                source_id for parent, _ in incoming[current].values()
                for source_id in state["nodes"][parent]["source_ids"]
            }
            if len(source_ids) > 1:
                raise ValueError(f"Node {current} combines different source videos; connect inputs from the same video")
            signature = {"type": node["type"], "version": cls.version, "parameters": node["params"],
                         "inputs": references, "config": node_config, "implementation": implementations[node["type"]],
                         "source": source_signature, "source_ids": sorted(source_ids)}
            key = digest(signature)
            directory = root / "cache" / current / key
            result_path = directory / "result.json"
            if cached := cached_result(result_path, key):
                state["nodes"][current] = {**cached, "status": "cached", "cache_key": key}
                emit({"node_id": current, **state["nodes"][current]})
                continue
            directory.mkdir(parents=True, exist_ok=True)
            attempt = directory / f"attempt-{time.time_ns()}"
            attempt.mkdir()
            context = Context(config, attempt, attempt / "node.log", resolve_source, canceled, execute_call, root)
            state["nodes"][current] = {"status": "running", "cache_key": key, "log": str(context.log), "outputs": {}}
            from runtime.progress import publish
            publish(current, log=context.log)
            emit({"node_id": current, **state["nodes"][current]})
            started = time.monotonic()
            outputs = serializable(imported[current] if imported is not None else
                                   cls().execute(context, inputs, node["params"]))
            if set(outputs) != {p["name"] for p in cls.outputs}:
                raise RuntimeError(f"Node {node['type']} returned different ports than its schema")
            result = {"status": "succeeded", "outputs": outputs, "signatures": {name: fingerprint(path) for name, path in outputs.items()},
                      "artifacts": {str(path): path.stat().st_size for path in attempt.rglob("*") if path.is_file()},
                      "source_ids": sorted(source_ids), "cache_key": key, "log": str(context.log),
                      "elapsed_seconds": round(time.monotonic() - started, 3)}
            write_json(result_path, result)
            state["nodes"][current] = result
            emit({"node_id": current, **result})
        state["status"] = "succeeded"
    except WorkflowCanceled:
        state["status"] = "canceled"
        if current in state["nodes"]:
            state["nodes"][current]["status"] = "canceled"
            emit({"node_id": current, **state["nodes"][current]})
    except Exception as error:
        state.update(status="failed", error=str(error), failed_node=current)
        state["nodes"][current] = {**state["nodes"].get(current, {}), "status": "failed", "error": str(error)}
        emit({"node_id": current, **state["nodes"][current]})
    state["finished_at"] = time.time()
    write_json(snapshot, {"graph": graph, "target": target, **state})
    write_json(root / "state.json", state)
    return state
