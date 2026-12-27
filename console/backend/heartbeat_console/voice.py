"""Talk with the Chief of Staff by voice: Whisper on this machine listens, a free voice answers.

Design: docs/specs/2026-12-26-every-door-name-voice-design.md (part 3). app.py includes ``router``.

Routes (all under /api/voice):

* ``GET /status``: whether voice can run here (``ready``, else one plain sentence in ``reason``), the
  listening model and its state (idle | loading | ready | error), the voice, notes and the limits.
* ``POST /prepare``: start loading the listening model in the background (the first time, it downloads:
  about 145 MB for ``base``); answers the status at once, so the page can say "Getting voice ready…".
* ``POST /transcribe``: the raw recording as the body (any type ffmpeg reads: webm/opus, ogg, wav, mp3);
  answers ``{text, language, duration_s, dropped}``. One transcription runs at a time, in a worker thread.
  Whisper's silence phantoms ("Thank you.") come back as ``text: ""`` with ``dropped: true``.
* ``POST /speak``: ``{"text": ...}``; answers ``audio/mpeg`` in the free Microsoft Edge voice.

Free parts only, no account and no key: faster-whisper runs on this computer, so the recording never
leaves it; edge-tts sends the reply text to Microsoft's free voice service and needs the internet. The
model and the voice come from the orchestrator profile's Hermes voice settings (``stt.local.model``,
``tts.edge.voice``), else the default Hermes config, else ``base`` and ``en-US-AriaNeural``. This module
reads those files but never writes them, and never imports Hermes' own code.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import io
import logging
import os
import platform
import re
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from .orchestrator import DEFAULT_PROFILE, default_profile_home

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "base"
DEFAULT_VOICE = "en-US-AriaNeural"


@dataclass(frozen=True)
class VoiceConfig:
    """The Hermes voice settings the Console uses: only these keys are ever read from a config file."""

    model: str = DEFAULT_MODEL  # stt.local.model
    language: str | None = None  # stt.local.language (else stt.language); None: detect it
    voice: str = DEFAULT_VOICE  # tts.edge.voice
    stt_provider: str = "local"  # stt.provider: what Hermes listens with (the Console always listens here)
    tts_provider: str = "edge"  # tts.provider: what Hermes speaks with (the Console always uses Edge)


def config_files() -> tuple[Path, Path]:
    """The orchestrator profile's config.yaml (``ORCHESTRATOR_PROFILE``, found the way the chat bridge finds it)
    and the default Hermes config.yaml it falls back to."""
    home = default_profile_home(os.environ.get("ORCHESTRATOR_PROFILE") or DEFAULT_PROFILE)
    return home / "config.yaml", home.parent.parent / "config.yaml"


def _voice_sections(path: Path) -> dict[str, Any]:
    """The ``stt`` and ``tts`` mappings of one Hermes config. The file also holds other providers' API keys:
    nothing else is kept, and nothing is logged. A missing or broken file reads as empty."""
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - missing, unreadable, not YAML, or PyYAML absent: no settings
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: data[key] for key in ("stt", "tts") if key in data}  # _lookup copes with any shape


def _lookup(sections: dict[str, Any], *keys: str) -> Any:
    node: Any = sections
    for key in keys:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def _text(value: Any) -> str | None:
    """A setting's text; None when it is unset (an empty string is a value: it means \"auto\")."""
    if isinstance(value, str):
        return value.strip()
    return None


def read_voice_config(profile_config: Path, default_config: Path) -> VoiceConfig:
    """Each setting from the profile's config, else the default config, else the free default."""
    layers = [_voice_sections(profile_config), _voice_sections(default_config)]

    def first(*paths: tuple[str, ...]) -> str | None:
        for sections in layers:
            for keys in paths:
                value = _text(_lookup(sections, *keys))
                if value is not None:
                    return value
        return None

    return VoiceConfig(
        model=first(("stt", "local", "model")) or DEFAULT_MODEL,
        language=first(("stt", "local", "language"), ("stt", "language")) or None,
        voice=first(("tts", "edge", "voice")) or DEFAULT_VOICE,
        stt_provider=(first(("stt", "provider")) or "local").lower(),
        tts_provider=(first(("tts", "provider")) or "edge").lower(),
    )


def config_notes(cfg: VoiceConfig) -> list[str]:
    """Plain notes for the voice status when Hermes itself is set to other (often paid) providers."""
    notes = []
    if cfg.stt_provider not in ("", "local"):
        notes.append(f"Hermes is set to listen with {cfg.stt_provider}, but the Console always listens on this computer, for free.")
    if cfg.tts_provider not in ("", "edge"):
        notes.append(f"Hermes is set to speak with {cfg.tts_provider}, but the Console always uses the free Microsoft voice.")
    return notes


def listening_supported(system: str, machine: str, release: str) -> bool:
    """Whether faster-whisper's compiled pieces have Python 3.14 wheels here: pyproject.toml's marker, in code.
    macOS needs 14 or newer (Darwin 23), where onnxruntime's Apple Silicon wheel starts."""
    if system == "linux":
        return machine in ("x86_64", "aarch64")
    if system == "darwin":
        major = release.split(".", 1)[0]
        return machine == "arm64" and major.isdigit() and int(major) >= 23
    if system == "win32":
        return machine in ("AMD64", "ARM64")
    return False


# Whisper "hears" these in silence or noise (it learned them from video subtitles). A whole transcript that is
# only these is dropped, so a quiet room never sends "Thank you." as his message.
PHANTOM_PHRASES = frozenset({
    "thank you", "thank you very much", "thank you so much", "thanks", "thanks for watching", "thank you for watching",
    "thanks for listening", "thank you for listening", "please subscribe", "subscribe to my channel", "like and subscribe",
    "bye", "bye bye", "you", "the end", "subtitles by the amara.org community", "amara.org",
})
_PHANTOM_REPEATS = re.compile(r"^(?:(?:thank you|thanks|bye|you|the end)\W*)+$")


def is_phantom(text: str) -> bool:
    cleaned = " ".join(text.lower().split()).strip(" .,!?…\"'")
    return not cleaned or cleaned in PHANTOM_PHRASES or bool(_PHANTOM_REPEATS.match(cleaned))


# --------------------------------------------------------------------------- limits and plain words

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # a recording's size (two minutes of browser audio is well under 1 MB)
MAX_SECONDS = 120  # a recording's length: one turn of talking
MAX_SPEAK_CHARS = 2000  # the page speaks a few sentences of a reply, never the whole of a long one
SPEAK_TIMEOUT_S = 30.0
SAMPLE_RATE = 16_000  # what Whisper hears
NO_SPEECH_THRESHOLD = 0.6  # a segment above this "no speech" chance and below LOGPROB_THRESHOLD is noise
LOGPROB_THRESHOLD = -1.0
MODEL_SIZES_MB = {  # the one-time download, roughly, so the page can say how big it is
    "tiny": 75, "tiny.en": 75, "base": 145, "base.en": 145, "small": 464, "small.en": 464,
    "medium": 1500, "medium.en": 1500, "large-v1": 3000, "large-v2": 3000, "large-v3": 3000, "large": 3000,
    "distil-large-v3": 1500, "large-v3-turbo": 1600, "turbo": 1600,
}

NOT_INSTALLED = "The voice add-on isn't installed yet. Restart the Console while online to add it."
UNSUPPORTED = "Talking by voice isn't available on this kind of computer yet."
NOT_READY = "Voice couldn't get ready: the listening model needs the internet once, to download."
OFFLINE = "The free voice service couldn't be reached. Check the internet connection."


class ListenerNotReady(Exception):
    """The listening model could not be loaded (most often: its first download failed)."""


class BadAudio(Exception):
    """The recording could not be decoded."""


class TooLong(Exception):
    """The recording runs past MAX_SECONDS."""


class SpeakFailed(Exception):
    """The free voice service gave no audio."""


# --------------------------------------------------------------------------- listening (faster-whisper)

def _faster_whisper_installed() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def _load_whisper(name: str) -> Any:
    """A faster-whisper model on the CPU (int8): the copy on disk, else a one-time download from Hugging Face."""
    from faster_whisper import WhisperModel

    try:
        return WhisperModel(name, device="cpu", compute_type="int8", local_files_only=True)
    except Exception:  # noqa: BLE001 - not downloaded yet
        return WhisperModel(name, device="cpu", compute_type="int8")


def _whisper_cached(name: str) -> bool:
    """Whether the model is already on disk (no network: local files only)."""
    if Path(name).is_dir():
        return True
    try:
        from faster_whisper.utils import download_model

        download_model(name, local_files_only=True)
        return True
    except Exception:  # noqa: BLE001
        return False


def _decode(data: bytes) -> Any:
    """The recording as 16 kHz mono samples (PyAV's ffmpeg reads webm/opus, ogg, wav, mp3...)."""
    from faster_whisper import decode_audio

    return decode_audio(io.BytesIO(data), sampling_rate=SAMPLE_RATE)


def _noise(segment: Any) -> bool:
    """A segment that is probably not speech: openai-whisper's own rule, unlikely speech AND a low score."""
    try:
        return float(segment.no_speech_prob) > NO_SPEECH_THRESHOLD and float(segment.avg_logprob) < LOGPROB_THRESHOLD
    except (AttributeError, TypeError, ValueError):
        return False


class Listener:
    """faster-whisper on this computer. The model loads once (in the background after ``prepare``) and stays in
    memory; one transcription runs at a time. Every engine call is injectable, so tests run without a model."""

    def __init__(
        self,
        *,
        load_model: Callable[[str], Any] | None = None,
        decode: Callable[[bytes], Any] | None = None,
        installed: Callable[[], bool] | None = None,
        cached: Callable[[str], bool] | None = None,
    ):
        self._load_model = load_model or _load_whisper
        self._decode = decode or _decode
        self._installed = installed or _faster_whisper_installed
        self._cached = cached or _whisper_cached
        self._state_lock = threading.Lock()  # guards the three fields below
        self._load_lock = threading.Lock()  # one model load at a time
        self._run_lock = threading.Lock()  # one transcription at a time
        self._models: dict[str, Any] = {}
        self._loading: str | None = None
        self._failed: str | None = None

    def installed(self) -> bool:
        try:
            return bool(self._installed())
        except Exception:  # noqa: BLE001
            return False

    def cached(self, name: str) -> bool:
        try:
            return bool(self._cached(name))
        except Exception:  # noqa: BLE001
            return False

    def state(self, name: str) -> tuple[str, str | None]:
        """(idle | loading | ready | error, the plain error or None) for the model ``name``."""
        with self._state_lock:
            if name in self._models:
                return "ready", None
            if self._loading == name:
                return "loading", None
            if self._failed == name:
                return "error", NOT_READY
            return "idle", None

    def prepare(self, name: str) -> None:
        """Start loading ``name`` in a background thread, unless it is loaded or loading."""
        with self._state_lock:
            if name in self._models or self._loading == name:
                return
            self._loading = name
        threading.Thread(target=self._prepare_now, args=(name,), name="voice-model-load", daemon=True).start()

    def _prepare_now(self, name: str) -> None:
        with contextlib.suppress(ListenerNotReady):
            self.model(name)

    def model(self, name: str) -> Any:
        """The loaded model (blocking: loads it now, or waits for the load in progress)."""
        with self._load_lock:
            with self._state_lock:
                if name in self._models:
                    return self._models[name]
                self._loading = name
            try:
                loaded = self._load_model(name)
            except Exception:  # noqa: BLE001 - offline on the first use, a bad model name, a broken download
                logger.warning("voice: the listening model %r could not be loaded", name, exc_info=True)
                with self._state_lock:
                    self._loading, self._failed = None, name
                raise ListenerNotReady(NOT_READY) from None
            with self._state_lock:
                self._models = {name: loaded}  # only the configured model stays in memory
                self._loading = self._failed = None
            return loaded

    def transcribe(self, audio: bytes, name: str, language: str | None) -> dict[str, Any]:
        """The words in ``audio``: blocking, so call it from a worker thread."""
        with self._run_lock:
            try:
                samples = self._decode(audio)
            except Exception:  # noqa: BLE001 - whatever ffmpeg could not read
                raise BadAudio() from None
            seconds = len(samples) / SAMPLE_RATE
            if seconds > MAX_SECONDS:
                raise TooLong()
            model = self.model(name)
            segments, info = model.transcribe(
                samples,
                language=language or None,
                beam_size=5,
                vad_filter=True,  # Silero VAD: silence never reaches the model
                vad_parameters={"min_silence_duration_ms": 500},
                condition_on_previous_text=False,  # one misheard phrase cannot seed the next
                no_speech_threshold=NO_SPEECH_THRESHOLD,
                log_prob_threshold=LOGPROB_THRESHOLD,
            )
            text = " ".join(segment.text.strip() for segment in segments if not _noise(segment)).strip()
            detected = getattr(info, "language", None)
        dropped = is_phantom(text)
        return {"text": "" if dropped else text, "language": detected, "duration_s": round(seconds, 2), "dropped": dropped}


# --------------------------------------------------------------------------- speaking (edge-tts)

def _edge_tts_installed() -> bool:
    return importlib.util.find_spec("edge_tts") is not None


async def _edge_tts(text: str, voice_name: str) -> bytes:
    """MP3 from Microsoft's free Edge voice service (no account, no key; the text goes to Microsoft)."""
    import edge_tts

    audio = bytearray()
    async for chunk in edge_tts.Communicate(text, voice_name).stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            audio += chunk["data"]
    return bytes(audio)


class Speaker:
    """The free Edge voice. ``synthesize`` is injectable, so tests never reach the network."""

    def __init__(self, *, synthesize: Callable[[str, str], Awaitable[bytes]] | None = None, installed: Callable[[], bool] | None = None):
        self._synthesize = synthesize or _edge_tts
        self._installed = installed or _edge_tts_installed

    def installed(self) -> bool:
        try:
            return bool(self._installed())
        except Exception:  # noqa: BLE001
            return False

    async def speak(self, text: str, voice_name: str) -> bytes:
        try:
            audio = await self._synthesize(text, voice_name)
        except (asyncio.CancelledError, TimeoutError):
            raise
        except Exception:  # noqa: BLE001 - offline, the service refused, a voice it does not know
            logger.warning("voice: the free voice service failed", exc_info=True)
            raise SpeakFailed(OFFLINE) from None
        if not audio:
            raise SpeakFailed(OFFLINE)
        return audio


# --------------------------------------------------------------------------- routes

_LISTENER = Listener()
_SPEAKER = Speaker()


def get_config() -> VoiceConfig:
    """Dependency: the voice settings, read fresh (a sync dependency, so FastAPI reads the files in a thread)."""
    return read_voice_config(*config_files())


def get_listener() -> Listener:
    return _LISTENER


def get_speaker() -> Speaker:
    return _SPEAKER


def _refusal(status: int, message: str, reason: str) -> JSONResponse:
    return JSONResponse({"error": message, "reason": reason}, status_code=status)


def _missing_reason() -> str:
    """Why listening is missing: this kind of computer has no wheels for it, or it is just not installed yet."""
    return NOT_INSTALLED if listening_supported(sys.platform, platform.machine(), platform.release()) else UNSUPPORTED


def build_status(cfg: VoiceConfig, listener: Listener, speaker: Speaker) -> dict[str, Any]:
    hears = listener.installed()
    speaks = speaker.installed()
    state, error = listener.state(cfg.model) if hears else ("idle", None)
    reason = None if hears and speaks else _missing_reason() if not hears else NOT_INSTALLED
    return {
        "ready": hears and speaks,
        "reason": reason,
        "listen": {"installed": hears, "engine": "faster-whisper", "model": cfg.model, "language": cfg.language, "state": state,
                   "downloaded": listener.cached(cfg.model) if hears else False, "download_mb": MODEL_SIZES_MB.get(cfg.model),
                   "error": error},
        "speak": {"installed": speaks, "engine": "edge-tts", "voice": cfg.voice, "needs_internet": True},
        "notes": config_notes(cfg),
        "limits": {"max_upload_bytes": MAX_UPLOAD_BYTES, "max_seconds": MAX_SECONDS, "max_speak_chars": MAX_SPEAK_CHARS},
    }


class SpeakRequest(BaseModel):
    text: str = ""


router = APIRouter(prefix="/api/voice", tags=["voice"])


@router.get("/status")
async def voice_status(cfg: VoiceConfig = Depends(get_config), listener: Listener = Depends(get_listener),
                       speaker: Speaker = Depends(get_speaker)) -> dict[str, Any]:
    return await run_in_threadpool(build_status, cfg, listener, speaker)


@router.post("/prepare")
async def voice_prepare(cfg: VoiceConfig = Depends(get_config), listener: Listener = Depends(get_listener),
                        speaker: Speaker = Depends(get_speaker)) -> dict[str, Any]:
    """Get voice ready: load the listening model in the background (downloading it the first time)."""
    if listener.installed():
        listener.prepare(cfg.model)
    return await run_in_threadpool(build_status, cfg, listener, speaker)


@router.post("/transcribe", response_model=None)
async def voice_transcribe(request: Request, cfg: VoiceConfig = Depends(get_config),
                           listener: Listener = Depends(get_listener)) -> dict[str, Any] | JSONResponse:
    """The recording (the raw body) as words. 400 empty or unreadable, 413 too big or too long, 503 not ready."""
    if not listener.installed():
        return _refusal(503, _missing_reason(), "not_installed")
    limit = MAX_UPLOAD_BYTES
    body = bytearray()
    async for chunk in request.stream():  # counted while reading: a wrong or missing Content-Length changes nothing
        body += chunk
        if len(body) > limit:
            return _refusal(413, "That recording is too big.", "too_big")
    if not body:
        return _refusal(400, "There was no recording to read.", "empty")
    try:
        return await run_in_threadpool(listener.transcribe, bytes(body), cfg.model, cfg.language)
    except BadAudio:
        return _refusal(400, "That recording couldn't be read.", "bad_audio")
    except TooLong:
        minutes = max(1, MAX_SECONDS // 60)
        return _refusal(413, f"That was too long to hear in one go. Keep each turn under {minutes} minute{'s' if minutes != 1 else ''}.", "too_long")
    except ListenerNotReady as exc:
        return _refusal(503, str(exc), "not_ready")


@router.post("/speak", response_model=None)
async def voice_speak(body: SpeakRequest, cfg: VoiceConfig = Depends(get_config), speaker: Speaker = Depends(get_speaker)) -> Response:
    """The text as MP3 in the configured Edge voice. 400 nothing to say, 413 too long, 502 offline, 504 too slow."""
    text = " ".join(body.text.split())
    if not text:
        return _refusal(400, "There's nothing to say.", "empty")
    if len(text) > MAX_SPEAK_CHARS:
        return _refusal(413, "That's too much to say in one go.", "too_long")
    if not speaker.installed():
        return _refusal(503, NOT_INSTALLED, "not_installed")
    try:
        audio = await asyncio.wait_for(speaker.speak(text, cfg.voice), SPEAK_TIMEOUT_S)
    except TimeoutError:
        return _refusal(504, "The free voice service took too long to answer.", "timeout")
    except SpeakFailed as exc:
        return _refusal(502, str(exc), "offline")
    return Response(content=audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
