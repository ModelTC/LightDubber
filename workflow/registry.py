"""Node classes declare their public ports and editable parameters."""

from copy import deepcopy
from importlib import import_module


NODE_CLASSES = {}


class Node:
    title = ""
    category = ""
    description = ""
    inputs = ()
    outputs = ()
    parameters = ()
    editor = None
    version = 1
    config_keys = ()
    code_dependencies = ()

    @classmethod
    def schema(cls):
        return {"type": cls.__name__, "title": cls.title, "category": cls.category,
                "description": cls.description, "inputs": list(cls.inputs),
                "outputs": list(cls.outputs), "parameters": list(cls.parameters), "editor": cls.editor}

    @classmethod
    def defaults(cls):
        return {item["name"]: deepcopy(item["default"]) for item in cls.parameters}

    def execute(self, context, inputs, parameters):
        raise NotImplementedError


def register(cls):
    if cls.__name__ in NODE_CLASSES:
        raise ValueError(f"Duplicate node type {cls.__name__}")
    NODE_CLASSES[cls.__name__] = cls
    return cls


def catalog():
    import_module("workflow.nodes")

    return [node.schema() for node in NODE_CLASSES.values()]


def node_type(name):
    import_module("workflow.nodes")

    if name not in NODE_CLASSES:
        raise ValueError(f"Unknown node type {name}")
    return NODE_CLASSES[name]


def port(name, kind, required=True):
    return {"name": name, "type": kind, "required": required}


def parameter(name, kind, label, default, **options):
    return {"name": name, "type": kind, "label": label, "default": default, **options}
