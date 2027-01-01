"""Install missing user tools without touching the system Python or apt database."""

import hashlib
from html.parser import HTMLParser
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen


UV_WHEELS = {
    ("Linux", "x86_64"): ("manylinux_2_17_x86_64.manylinux2014_x86_64",
                          "11dc790f732dc5fee61f0f6bd998fc2e9c200df1082245604ac091c32c23a523"),
    ("Darwin", "arm64"): ("macosx_11_0_arm64", "a253e5d2cae9e02654de31918b610dfc8f1f16a33f34046603757820bc45ee1b"),
    ("Darwin", "x86_64"): ("macosx_10_12_x86_64", "d1315c3901c5859aec2c5b4a17da4c5410d17f6890890f9f1a31f25aa0fa9ace"),
}


def uv_url(filename):
    index = os.getenv("UV_DEFAULT_INDEX")
    if not index:
        with urlopen("https://pypi.org/pypi/uv/0.10.8/json", timeout=20) as reply:
            return next(row["url"] for row in json.load(reply)["urls"] if row["filename"] == filename)

    class Index(HTMLParser):
        url = None

        def handle_starttag(self, tag, attrs):
            href = dict(attrs).get("href")
            if tag == "a" and href and urlsplit(href).path.split("/")[-1] == filename:
                self.url = urljoin(page, href)

    page = index.rstrip("/") + "/uv/"
    parser = Index()
    with urlopen(page, timeout=20) as reply:
        parser.feed(reply.read().decode())
    if not parser.url or urlsplit(parser.url).scheme not in ("http", "https"):
        sys.exit(f"Missing {filename} on UV_DEFAULT_INDEX. Install uv on PATH or set DUB_TOOLS_DIR.")
    return parser.url


def install_uv(tools, bundle):
    target = platform.system(), platform.machine()
    if target not in UV_WHEELS:
        sys.exit("Install uv for your platform and rerun setup.")
    tag, checksum = UV_WHEELS[target]
    filename = f"uv-0.10.8-py3-none-{tag}.whl"
    if bundle:
        data = (bundle / filename).read_bytes()
    else:
        print(f"Downloading {filename}", flush=True)
        with urlopen(uv_url(filename), timeout=45) as reply:
            data = reply.read(64 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != checksum:
        sys.exit("uv wheel failed SHA-256. Replace the wheel or install uv on PATH.")
    import io
    with zipfile.ZipFile(io.BytesIO(data)) as wheel, tempfile.NamedTemporaryFile(dir=tools, delete=False) as binary:
        binary.write(wheel.read("uv-0.10.8.data/scripts/uv"))
    os.chmod(binary.name, 0o755)
    os.replace(binary.name, tools / "uv")


def install_sox(tools, bundle):
    if not shutil.which("dpkg-deb"):
        sys.exit("Install SoX on PATH, or supply Debian/Ubuntu packages with DUB_TOOLS_DIR and dpkg-deb.")
    with tempfile.TemporaryDirectory(dir=tools) as temp:
        if not bundle:
            bundle = Path(temp)
            if not shutil.which("apt-get"):
                sys.exit("Install SoX on PATH or set DUB_TOOLS_DIR to an offline package directory.")
            subprocess.run(["apt-get", "download", "sox", "libsox3", "libsox-fmt-base", "libgsm1",
                            "libid3tag0", "libmad0", "libopencore-amrnb0", "libopencore-amrwb0"],
                           check=True, cwd=bundle)
        for package in sorted(bundle.glob("*.deb")):
            subprocess.run(["dpkg-deb", "-x", package, tools / "sox-root"], check=True)
    # Restrict the library path to SoX. Torch and FFmpeg load their own ABIs.
    wrapper = tools / "sox"
    wrapper.write_text('#!/bin/sh\nroot="$(dirname "$0")/sox-root/usr"\n'
                       'export LD_LIBRARY_PATH="$root/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH"\n'
                       'exec "$root/bin/sox" "$@"\n')
    wrapper.chmod(0o755)
    if subprocess.run([wrapper, "--version"]).returncode:
        wrapper.unlink()
        sys.exit("Cannot run SoX. Check the local .deb files and shared libraries, then rerun setup.")


def environment_stamp(runtime, backend):
    """Validate setup inputs and installed distributions before skipping uv."""
    digest = hashlib.sha256()
    root = Path(__file__).resolve().parents[1]
    for path in [root / "scripts" / "install.sh", root / "scripts" / "link_ffmpeg.py",
                 *sorted(root.glob("requirements-*.txt"))]:
        digest.update(path.read_bytes())
    digest.update(os.getenv("SGL_KERNEL_WHEEL", "").encode())
    names = ["main", "tbdub"] + (["tts", "vllm"] if backend == "local" else [])
    if not (runtime / "LightX2V/lightx2v").is_dir():
        return None
    for name in names:
        env = runtime / name
        if not os.access(env / "bin/python", os.X_OK):
            return None
        packages = sorted(env.glob("lib/python*/site-packages/*.dist-info/METADATA"))
        if not packages:
            return None
        for path in packages:
            digest.update(f"{path}:{path.stat().st_mtime_ns}\n".encode())
    return digest.hexdigest()


def install_packages(runtime, backend, refresh):
    stamp = runtime / f".packages-{backend}"
    if not refresh and stamp.is_file() and stamp.read_text() == environment_stamp(runtime, backend):
        print("Using existing environments. Use setup --refresh to check packages again.")
        return
    options = ["--translation", "vllm"] if backend == "local" else ["--tts", "api"]
    subprocess.run(["bash", "scripts/install.sh", "--tbdub", *options], check=True)
    if current := environment_stamp(runtime, backend):
        stamp.write_text(current)


def ensure_tools(runtime, backend, offline):
    bundle = os.getenv("DUB_TOOLS_DIR")
    for name, installer in (("uv", install_uv), ("sox", install_sox)):
        if (name == "sox" and backend != "local") or shutil.which(name):
            continue
        if offline and not bundle:
            sys.exit(f"Missing {name}. Set DUB_TOOLS_DIR to your offline tools or place {name} on PATH.")
        tools = runtime / "bin"
        tools.mkdir(parents=True, exist_ok=True)
        print(f"Installing {name} in DUB_RUNTIME/bin", flush=True)
        try:
            installer(tools, Path(bundle).expanduser() if bundle else None)
        except (OSError, subprocess.CalledProcessError, StopIteration, ValueError) as error:
            sys.exit(f"Cannot install {name} ({type(error).__name__}). Supply it on PATH or set DUB_TOOLS_DIR.")
