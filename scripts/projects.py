"""Pass one CLI job to a browser without sharing its session cookie."""

import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import shlex
import sys

from scripts.platform_api import write_json


def project_path(output, port):
    identity = f"{int(port)}:{output.resolve()}"
    name = hashlib.sha256(identity.encode()).hexdigest()
    state = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    return state / "lightdubber" / "projects" / f"{name}.json"


def remember_job(receipt, output, port):
    if not receipt.is_file():
        return
    try:
        state = json.loads(receipt.read_text())
        if state.get("job_id"):
            path = project_path(output, port)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_json(path, {k: state[k] for k in ("job_id", "cookie", "csrf")})
            print(f"To open this project in the workbench, run ./lightdubber import {shlex.quote(str(output))}", file=sys.stderr)
    except (OSError, ValueError, KeyError):
        print("Could not save the private project receipt. Check XDG_STATE_HOME.", file=sys.stderr)


def import_code(output, port):
    path = project_path(output, port)
    if not path.is_file():
        raise ValueError("No local job receipt for this output and PORT. You can upload the final video in the workbench.")
    state = json.loads(path.read_text())
    if not re.fullmatch(r"[a-f0-9]{32}", state.get("job_id", "")):
        raise ValueError("Invalid project receipt")
    conn = HTTPConnection("127.0.0.1", int(port), timeout=10)
    try:
        conn.request("POST", f"/api/jobs/{state['job_id']}/import-code",
                     headers={"Cookie": "dub_session=" + state["cookie"], "X-CSRF-Token": state["csrf"]})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Cannot transfer this project (HTTP {response.status}). Check the original service, job status and session.")
        code = json.loads(response.read(1024))["code"]
    finally:
        conn.close()
    print(f"Open http://127.0.0.1:{int(port)}/ and choose Import. Private code (one use, 10 min): {code}")
