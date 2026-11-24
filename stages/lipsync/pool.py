"""Lease a free LightX2V instance across LightDubber processes on the same Linux host."""

import errno
import hashlib
import socket
import time
from concurrent.futures import CancelledError
from contextlib import ExitStack, closing, contextmanager
from itertools import count
from threading import Event
from urllib.parse import urlsplit

import requests

from runtime.clients import LipSync


def lease_address(url):
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.query or parts.fragment:
        raise ValueError("TBDub requires an HTTP(S) service base URL")
    host = parts.hostname
    if host in {"localhost", "::1"}:
        host = "127.0.0.1"
    port = parts.port or (443 if parts.scheme == "https" else 80)
    identity = f"{parts.scheme}://[{host}]:{port}{parts.path}"
    return b"\0lightdubber-tbdub-" + hashlib.sha256(identity.encode()).hexdigest().encode()


class TBDubPool:
    def __init__(self, server_urls, *, wait_timeout=1800, poll_interval=0.5):
        urls = (server_urls,) if isinstance(server_urls, str) else server_urls
        self.workers = {}
        for value in urls:
            url = value.strip().rstrip("/")
            self.workers.setdefault(lease_address(url), url)
        if not self.workers:
            raise ValueError("Configure at least one TBDub worker")
        self.urls = tuple(self.workers.values())
        self.wait_timeout = wait_timeout
        self.poll_interval = poll_interval
        self._start = count()

    @contextmanager
    def acquire(self, stop_event=None):
        stop = stop_event if stop_event is not None else Event()
        deadline = time.monotonic() + self.wait_timeout
        workers = list(self.workers.items())
        start = next(self._start) % len(workers)
        workers = workers[start:] + workers[:start]
        with ExitStack() as stack:
            clients = [(address, stack.enter_context(closing(LipSync(url)))) for address, url in workers]
            while not stop.is_set():
                unavailable = []
                for address, client in clients:
                    if stop.is_set():
                        raise CancelledError()
                    # An abstract Unix socket atomically reserves an endpoint across threads
                    # and processes. Linux releases the name even when the process is killed.
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as lease:
                        try:
                            lease.bind(address)
                        except OSError as error:
                            if error.errno == errno.EADDRINUSE:
                                continue
                            raise
                        try:
                            idle = client.is_idle()
                        except (requests.RequestException, KeyError, TypeError, ValueError) as error:
                            endpoint = urlsplit(client.url).netloc.rsplit("@", 1)[-1]
                            unavailable.append((endpoint, error))
                            continue
                        if idle:
                            if stop.is_set():
                                raise CancelledError()
                            yield client.url
                            return
                if len(unavailable) == len(clients):
                    endpoints = ", ".join(host for host, _ in unavailable)
                    raise RuntimeError(f"No TBDub worker returned a valid queue status: {endpoints}") from unavailable[-1][1]
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Timed out waiting for a free TBDub worker")
                stop.wait(min(self.poll_interval, remaining))
        raise CancelledError()
