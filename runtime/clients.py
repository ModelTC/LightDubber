"""HTTP clients for local services and configurable translation/TTS APIs."""

import io
import logging
import os
import re
import time
import wave
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import requests


logger = logging.getLogger(__name__)
API_ATTEMPTS = 3
API_RETRY_STATUSES = (429, 503)
MAX_RETRY_WAIT = 30
STUDIO_BUSY_BACKOFF = (5, 10, 20, 30)
MAX_STUDIO_BUSY_WAIT = 60
PERMANENT_API_CODES = ("invalid_clip", "model_offline", "insufficient_quota", "credit_balance_exhausted")


def api_session(api_key_env, use_environment=False):
    session = requests.Session()
    session.trust_env = use_environment
    token = os.environ.get(api_key_env) if api_key_env else None
    if token:
        session.headers["Authorization"] = f"Bearer {token}"
    return session


def diagnostic_value(value, credential):
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value):
        return None
    if credential and credential in value:
        return None
    return value


def api_error_payload(response):
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    error = payload.get("error")
    return payload, error if isinstance(error, dict) else {}


def check_api_status(response, operation, url):
    if not 400 <= response.status_code < 600:
        return

    authorization = response.request.headers.get("Authorization", "") if response.request is not None else ""
    credential = authorization.rpartition(" ")[2]
    payload, error = api_error_payload(response)

    provider = urlsplit(url).hostname or "API"
    details = [f"{operation} ({provider}) returned HTTP {response.status_code}"]
    code = diagnostic_value(error.get("code"), credential) or diagnostic_value(payload.get("code"), credential)
    if code:
        details.append(f"error_code={code}")
    request_id = next((value for raw in (response.headers.get("X-Request-ID"),
                                         response.headers.get("Request-ID"),
                                         payload.get("request_id"), error.get("request_id"))
                       if (value := diagnostic_value(raw, credential))), None)
    if request_id:
        details.append(f"request_id={request_id}")
    raise requests.HTTPError(" ".join(details), request=response.request, response=response)


def retry_delay(response, backoff):
    retry_after = response.headers.get("Retry-After")
    if not retry_after:
        return backoff
    try:
        wait = int(retry_after)
    except ValueError:
        try:
            wait = parsedate_to_datetime(retry_after).timestamp() - time.time()
        except (ValueError, OverflowError, OSError):
            return backoff
    return max(backoff, wait)


def request_api(send, url, operation, *, attempts=API_ATTEMPTS, retry_statuses=API_RETRY_STATUSES,
                studio_synthesis=False, **kwargs):
    busy_attempts = len(STUDIO_BUSY_BACKOFF) + 1
    max_attempts = max(attempts, busy_attempts) if studio_synthesis else attempts
    for attempt in range(1, max_attempts + 1):
        backoff = 2 ** (attempt - 1)
        retry_limit, max_wait = attempts, MAX_RETRY_WAIT
        try:
            response = send(url, **kwargs)
        except requests.exceptions.ConnectTimeout:
            if attempt >= retry_limit:
                raise
            failure, wait = "connection timeout", backoff
        else:
            if response.status_code not in retry_statuses:
                check_api_status(response, operation, url)
                return response
            payload, error = api_error_payload(response)
            code = error.get("code") or payload.get("code")
            studio_busy = studio_synthesis and response.status_code == 429 and code == "VOICE_PROVIDER_BUSY"
            if studio_busy:
                retry_limit, max_wait = busy_attempts, MAX_STUDIO_BUSY_WAIT
            if attempt >= retry_limit or code in PERMANENT_API_CODES:
                check_api_status(response, operation, url)
            wait = retry_delay(response, STUDIO_BUSY_BACKOFF[attempt - 1] if studio_busy else backoff)
            if wait > max_wait:
                check_api_status(response, operation, url)
            failure = f"HTTP {response.status_code}"
            if studio_busy:
                failure += " VOICE_PROVIDER_BUSY"
        logger.warning("%s (%s) retry %d/%d after %s in %.1fs", operation, urlsplit(url).hostname or "API",
                       attempt, retry_limit - 1, failure, wait)
        time.sleep(wait)


class Translator:
    def __init__(self, url, model, api_key_env="LIGHTDUBBER_LLM_API_KEY", backend="lightllm", options=None):
        self.url, self.model, self.backend = url.rstrip("/"), model, backend
        self.session = api_session(api_key_env, use_environment=backend == "openai_compatible")
        self.attempts = API_ATTEMPTS if backend == "openai_compatible" else 1
        self.options = {}
        if backend in ("lightllm", "vllm"):
            self.options.update(temperature=0, max_tokens=1024,
                                chat_template_kwargs={"enable_thinking": False})
        self.options.update(options or {})

    def health(self):
        response = request_api(self.session.get, f"{self.url}/models", "LLM model discovery",
                               attempts=self.attempts, timeout=(5, 10))
        if self.model not in {item["id"] for item in response.json()["data"]}:
            raise RuntimeError(f"Translation service does not serve {self.model}")

    def __call__(self, prompt, *,
                 system="Translate faithfully. Output only the translated spoken words, without commentary."):
        payload = {
            **self.options,
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
        }
        response = request_api(self.session.post, f"{self.url}/chat/completions", "LLM translation",
                               attempts=self.attempts, json=payload, timeout=(10, 300))
        choice = response.json()["choices"][0]
        text = choice["message"]["content"]
        if choice["finish_reason"] != "stop" or not text or not text.strip():
            raise RuntimeError(f"Translation did not finish: {choice['finish_reason']}")
        return text.strip()

    def close(self):
        self.session.close()


class SpeechSynthesizer:
    """OpenAI-compatible audio/speech endpoint with a configured preset voice."""

    def __init__(self, url, model, voice, api_key_env="LIGHTDUBBER_TTS_API_KEY"):
        self.url, self.model, self.voice = url.rstrip("/"), model, voice
        self.session = api_session(api_key_env, use_environment=True)

    def __call__(self, text):
        body = {"model": self.model, "input": text, "voice": self.voice, "response_format": "wav"}
        response = request_api(self.session.post, f"{self.url}/audio/speech", "TTS synthesis",
                               json=body, timeout=(10, 300))
        return response.content

    def close(self):
        self.session.close()


def studio_clone_clip(audio):
    """Return an upload-ready PCM WAV and its duration on the Studio clip policy."""
    with wave.open(io.BytesIO(audio), "rb") as reference:
        rate, frames = reference.getframerate(), reference.getnframes()
        minimum_frames = 5 * rate
        if frames >= minimum_frames:
            return audio, frames / rate

        # A speaker may only have a few seconds of clean dialogue in the video.
        # Preserve that reference with trailing silence for the Studio clip minimum.
        padded = io.BytesIO()
        with wave.open(padded, "wb") as output:
            output.setparams(reference.getparams())
            output.writeframes(reference.readframes(frames))
            output.writeframes(bytes((minimum_frames - frames) * reference.getnchannels() * reference.getsampwidth()))
        return padded.getvalue(), minimum_frames / rate


class LightX2VSpeechSynthesizer:
    """LightX2V Studio voice cloning and WAV synthesis with Fish Audio S2 Pro."""

    def __init__(self, url, api_key_env, *, task_scoped=False):
        self.url = url.rstrip("/")
        self.session = api_session(None if task_scoped else api_key_env, use_environment=True)
        if not task_scoped and not self.session.headers.get("Authorization"):
            self.session.close()
            raise ValueError(f"Set {api_key_env} to a LightX2V Studio API key")

    def clone(self, filename, audio, text, language, *, idempotency_key):
        audio, duration = studio_clone_clip(audio)
        data = {"language": language, "start_sec": "0", "end_sec": str(duration)}
        if text:
            data.update(reference_mode="manual", text=text)
        # Only a connection timeout or explicit rate limit can safely resubmit the clone.
        response = request_api(
            self.session.post, f"{self.url}/api/v1/voice/clone", "LightX2V Studio Fish S2 Pro voice clone",
            retry_statuses=(429,), headers={"Idempotency-Key": idempotency_key},
            data=data, files={"file": (filename, audio, "audio/wav")}, timeout=(10, 240),
        )
        result = response.json()
        speaker_id = result.get("speaker_id")
        if not isinstance(speaker_id, str) or not speaker_id.strip():
            raise ValueError("LightX2V voice clone response did not include a speaker_id")
        if result.get("provider") not in (None, "fish_s2"):
            raise ValueError("LightX2V did not create the requested Fish Audio S2 Pro voice")
        return speaker_id

    def dub(self, grant, reference, reference_text, text, language):
        with reference.open("rb") as audio:
            response = request_api(
                self.session.post, f"{self.url}/internal/dubbing/speech",
                "Studio task-scoped Fish synthesis", studio_synthesis=True,
                headers={"X-Studio-Dub-Grant": grant},
                files={"file": (reference.name, audio.read(), "audio/wav")},
                data={"text": text, "reference_text": reference_text, "language": language},
                allow_redirects=False, timeout=(10, 180))
        return response.content

    def __call__(self, text, speaker_id, language):
        body = {"speaker_id": speaker_id, "text": text, "speed": 1.0, "language": language}
        response = request_api(self.session.post, f"{self.url}/api/v1/voice/clone/tts",
                               "LightX2V Studio Fish S2 Pro speech synthesis", studio_synthesis=True,
                               json=body, timeout=(10, 180))
        return response.content

    def close(self):
        self.session.close()


class LipSync:
    def __init__(self, url, timeout=1800):
        self.url, self.timeout = url.rstrip("/"), timeout
        self.session = requests.Session()
        self.session.trust_env = False

    def health(self):
        response = self.session.get(f"{self.url}/health", timeout=(5, 10))
        response.raise_for_status()

    def is_idle(self):
        response = self.session.get(f"{self.url}/v1/tasks/queue/status", timeout=(1, 2))
        response.raise_for_status()
        queue = response.json()
        return queue["active_count"] == 0 and queue["is_processing"] is False

    def submit(self, payload):
        # POST is deliberately not retried: its task may already be queued.
        response = self.session.post(f"{self.url}/v1/tasks/video/", json=payload, timeout=(10, 30))
        response.raise_for_status()
        return response.json()

    def status(self, task_id):
        response = self.session.get(f"{self.url}/v1/tasks/{task_id}/status", timeout=(10, 30))
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def wait(self, task_id):
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            state = self.status(task_id)
            if state is None:
                raise RuntimeError(f"TBDub worker {self.url} lost task {task_id}")
            if state["status"] == "completed":
                return state
            if state["status"] in ("failed", "cancelled", "canceled", "stopped"):
                raise RuntimeError(f"TBDub task {task_id}: {state}")
            time.sleep(2)
        raise TimeoutError(f"TBDub task {task_id} is still pending; inspect it before resubmitting")

    def close(self):
        self.session.close()
