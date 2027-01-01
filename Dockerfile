# Optional BuildKit contexts for machines with an offline package mirror.
FROM scratch AS oscache
FROM scratch AS pycache

FROM python:3.11-slim-bookworm AS base
ARG DEBIAN_MIRROR
ARG PIP_INDEX_URL
RUN --mount=type=bind,from=oscache,target=/packages \
    if [ -d /packages/debian ]; then DEBIAN_MIRROR=file:/packages; export PIP_NO_INDEX=1 PIP_FIND_LINKS=/packages; fi \
 && if [ -n "$DEBIAN_MIRROR" ]; then sed -i "s|http://deb.debian.org|$DEBIAN_MIRROR|g" /etc/apt/sources.list.d/debian.sources; fi \
 && apt-get update -o APT::Update::Error-Mode=any \
 && apt-get install -y --no-install-recommends ca-certificates curl ffmpeg gcc g++ git libgl1 libglib2.0-0 libsndfile1 sox unzip \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir uv==0.10.8
WORKDIR /app
ENV DUB_RUNTIME=/opt/lightdubber MODEL_DIR=/app/models DUB_RUN_ROOT=/app/outputs \
    PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never

FROM base AS runtime
COPY requirements-*.txt ./
COPY scripts/install.sh scripts/link_ffmpeg.py ./scripts/
RUN --mount=type=bind,from=pycache,target=/packages \
    if [ -d /packages/wheels ]; then export DUB_PACKAGE_DIR=/packages UV_OFFLINE=1; fi \
 && DUB_ENV=$DUB_RUNTIME/main TTS_ENV=$DUB_RUNTIME/tts VLLM_ENV=$DUB_RUNTIME/vllm \
    TBDUB_ENV=$DUB_RUNTIME/tbdub UV_LINK_MODE=hardlink bash scripts/install.sh --translation vllm --tbdub \
 && rm -rf /root/.cache/uv
COPY . .
# A checkout created with umask 077 must also work under docker run --user.
RUN chmod -R a+rX /app && chmod a+x /app/lightdubber
# Numeric UIDs need a writable home and a username for the PyTorch compiler cache.
ENV HOST=0.0.0.0 HOME=/app/outputs/.home USER=lightdubber
EXPOSE 18320
ENTRYPOINT ["./lightdubber"]
CMD ["start", "--download"]
