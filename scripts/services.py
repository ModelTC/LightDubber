"""Supervise the children and logs belonging to one LightDubber launch."""
import json
import os
import re
import signal
import socket
import time
from contextlib import contextmanager
from subprocess import DEVNULL, STDOUT, Popen, TimeoutExpired
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

LOCAL_HTTP = build_opener(ProxyHandler({}))


def check_ports(ports):
    if len(ports) != len(set(ports)) or not all(0 < port < 65536 for port in ports):
        raise ValueError("Choose distinct, valid HTTP and metrics ports")
    for port in ports:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as exc:
                raise RuntimeError(f"Port {port} is unavailable: {exc.strerror}") from exc


@contextmanager
def exclusive_data(directory):
    import fcntl

    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".service.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"Another service is using {directory}") from None
        yield lock.fileno()


class Services:
    def __init__(self, directory, env, *, shared_group=False):
        self.shared_group = shared_group
        self.directory = directory
        self.env = env
        self.children = {}
        self.replicas = set()

    def start(self, name, command, *, env=None, pass_fds=(), replica=False):
        path = self.directory / f"{name}.log"
        with path.open("ab" if self.shared_group else "wb") as log:
            child = Popen(command, stdin=DEVNULL, stdout=log, stderr=STDOUT, start_new_session=not self.shared_group,
                          env={**self.env, **(env or {})}, pass_fds=pass_fds)
        self.children[name] = child
        if replica:
            self.replicas.add(name)
        if not self.shared_group:
            print(f"{name} · {path}", flush=True)

    def check(self, name):
        status = self.children[name].poll()
        if status is not None:
            raise RuntimeError(f"{name} exited ({status}); see {self.directory / (name + '.log')}")

    def ready(self, name, url, accept, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.check(name)
            try:
                with LOCAL_HTTP.open(url, timeout=2) as response:
                    if accept(json.load(response)):
                        return
            except HTTPError as exc:
                if exc.code == 503:
                    raise RuntimeError(f"{name} reported unhealthy; see {self.directory / (name + '.log')}") from exc
                raise
            except (URLError, TimeoutError, ConnectionError):
                pass   # The child has started but may still be loading its model.
            time.sleep(.3)
        raise RuntimeError(f"{name} startup timed out; see {self.directory / (name + '.log')}")

    def public_url(self):
        path = self.directory / "tunnel.log"
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            self.check("tunnel")
            match = re.search(r"https://[\w-]+\.(?:tunnl\.gg|trycloudflare\.com)", path.read_text(errors="replace"))
            if match:
                return match.group()
            time.sleep(.3)
        raise RuntimeError(f"Public URL did not arrive; see {path}")

    def wait(self):
        while True:
            for name in list(self.children):
                if self.children[name].poll() is None:
                    continue
                if name not in self.replicas or len(self.replicas) == 1:
                    self.check(name)
                print(f"{name} stopped; remaining replicas will serve requests", flush=True)
                self.replicas.remove(name)
                signal_group(self.children[name].pid, signal.SIGKILL)
                del self.children[name]
            time.sleep(.3)

    def close(self):
        if self.shared_group:
            # The scheduler owns this process group, including on abrupt shutdown.
            for child in self.children.values():
                child.terminate()
                try:
                    child.wait(timeout=30)
                except TimeoutExpired:
                    child.kill()
                    child.wait()
            return
        for child in self.children.values():
            signal_group(child.pid, signal.SIGTERM)
        # torchrun waits up to 30s before killing ranks in their own process groups.
        # Keep their supervisor alive until it has had time to reap them.
        deadline = time.monotonic() + 45
        for child in self.children.values():
            while time.monotonic() < deadline:
                child.poll()
                if not signal_group(child.pid, 0):
                    break
                time.sleep(.1)
            else:
                signal_group(child.pid, signal.SIGKILL)
            child.wait()


def signal_group(pid, sig):
    try:
        os.killpg(pid, sig)
        return True
    except ProcessLookupError:
        return False
