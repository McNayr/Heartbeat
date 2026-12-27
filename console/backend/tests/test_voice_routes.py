"""/api/voice routes with fake engines: status, prepare, transcribe and speak. No model, no network."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from heartbeat_console import voice

SECOND = 16_000  # samples: the decoder hands Whisper 16 kHz mono audio


class Segment:
    def __init__(self, text: str, no_speech_prob: float = 0.02, avg_logprob: float = -0.25):
        self.text, self.no_speech_prob, self.avg_logprob = text, no_speech_prob, avg_logprob


class Info:
    language = "en"


class FakeModel:
    """Stands in for a faster-whisper model: records each call, answers the given segments."""

    def __init__(self, *segments: Segment, delay: float = 0.0):
        self.segments = list(segments) or [Segment(" What should I work on first?")]
        self.delay = delay
        self.calls: list[tuple[int, dict]] = []
        self.active = 0
        self.most_at_once = 0
        self.on_event_loop: list[bool] = []
        self._count = threading.Lock()

    def transcribe(self, audio, **kwargs):
        try:
            asyncio.get_running_loop()
            self.on_event_loop.append(True)
        except RuntimeError:
            self.on_event_loop.append(False)
        with self._count:
            self.active += 1
            self.most_at_once = max(self.most_at_once, self.active)
        time.sleep(self.delay)
        with self._count:
            self.active -= 1
        self.calls.append((len(audio), kwargs))
        return iter(self.segments), Info()


def listener_with(model: FakeModel | None = None, *, load=None, decode=None, installed: bool = True, cached: bool = True) -> voice.Listener:
    model = model or FakeModel()
    return voice.Listener(
        load_model=load or (lambda name: model),
        decode=decode or (lambda data: [0.0] * (3 * SECOND)),
        installed=lambda: installed,
        cached=lambda name: cached,
    )


class FakeSynth:
    """Stands in for edge-tts: records (text, voice), answers MP3 bytes or raises."""

    def __init__(self, audio: bytes = b"ID3\x04fake-mp3-bytes", *, raises: BaseException | None = None, delay: float = 0.0):
        self.audio, self.raises, self.delay = audio, raises, delay
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, text: str, voice_name: str) -> bytes:
        self.calls.append((text, voice_name))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.raises is not None:
            raise self.raises
        return self.audio


def speaker_with(synth: FakeSynth | None = None, *, installed: bool = True) -> voice.Speaker:
    return voice.Speaker(synthesize=synth or FakeSynth(), installed=lambda: installed)


def client_with(listener: voice.Listener | None = None, speaker: voice.Speaker | None = None, config: voice.VoiceConfig | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(voice.router)
    listener = listener or listener_with()
    speaker = speaker or speaker_with()
    app.dependency_overrides[voice.get_listener] = lambda: listener
    app.dependency_overrides[voice.get_speaker] = lambda: speaker
    if config is not None:
        app.dependency_overrides[voice.get_config] = lambda: config
    return TestClient(app)


@pytest.fixture(autouse=True)
def _a_supported_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voice, "listening_supported", lambda *_: True)


def wait_for_state(client: TestClient, state: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    body: dict = {}
    while time.monotonic() < deadline:
        body = client.get("/api/voice/status").json()
        if body["listen"]["state"] == state:
            return body
        time.sleep(0.02)
    raise AssertionError(f"listen state never became {state!r}: {body}")


# --------------------------------------------------------------------------- status


def test_status_says_ready_and_names_the_model_and_the_voice():
    body = client_with(config=voice.VoiceConfig()).get("/api/voice/status").json()
    assert body["ready"] is True
    assert body["reason"] is None
    assert body["listen"] == {"installed": True, "engine": "faster-whisper", "model": "base", "language": None, "state": "idle",
                              "downloaded": True, "download_mb": 145, "error": None}
    assert body["speak"] == {"installed": True, "engine": "edge-tts", "voice": "en-US-AriaNeural", "needs_internet": True}
    assert body["notes"] == []
    assert body["limits"] == {"max_upload_bytes": voice.MAX_UPLOAD_BYTES, "max_seconds": voice.MAX_SECONDS, "max_speak_chars": voice.MAX_SPEAK_CHARS}


def test_status_tells_a_first_use_download_and_an_unknown_models_size():
    body = client_with(listener_with(cached=False), config=voice.VoiceConfig(model="distil-whatever")).get("/api/voice/status").json()
    assert body["listen"]["downloaded"] is False
    assert body["listen"]["download_mb"] is None
    assert client_with(listener_with(cached=False), config=voice.VoiceConfig(model="small")).get("/api/voice/status").json()["listen"]["download_mb"] == 464


def test_status_says_in_one_sentence_when_the_add_on_is_not_installed():
    for client in (client_with(listener_with(installed=False)), client_with(speaker=speaker_with(installed=False))):
        body = client.get("/api/voice/status").json()
        assert body["ready"] is False
        assert body["reason"] == "The voice add-on isn't installed yet. Restart the Console while online to add it."


def test_status_says_when_this_kind_of_computer_cannot_listen(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(voice, "listening_supported", lambda *_: False)
    body = client_with(listener_with(installed=False)).get("/api/voice/status").json()
    assert body["ready"] is False
    assert body["reason"] == "Talking by voice isn't available on this kind of computer yet."


def test_status_passes_on_the_notes_about_other_providers():
    body = client_with(config=voice.VoiceConfig(tts_provider="openai")).get("/api/voice/status").json()
    assert body["notes"] == ["Hermes is set to speak with openai, but the Console always uses the free Microsoft voice."]
    assert body["ready"] is True


def test_status_reads_the_orchestrator_profile_and_never_returns_its_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "hermes-home"
    (root / "profiles" / "front-desk").mkdir(parents=True)
    (root / "profiles" / "front-desk" / "config.yaml").write_text(
        "model:\n  api_key: sk-test-not-a-real-key-123\nstt:\n  provider: local\n  local:\n    model: tiny\n"
        "  openai:\n    api_key: sk-test-also-fake-456\ntts:\n  provider: edge\n  edge:\n    voice: en-AU-NatashaNeural\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setenv("ORCHESTRATOR_PROFILE", "front-desk")
    res = client_with().get("/api/voice/status")  # no config override: the real reader
    assert res.json()["listen"]["model"] == "tiny"
    assert res.json()["speak"]["voice"] == "en-AU-NatashaNeural"
    assert "sk-test" not in res.text


# --------------------------------------------------------------------------- prepare (getting voice ready)


def test_prepare_loads_the_model_in_the_background_and_status_follows_it():
    gate = threading.Event()
    loads: list[str] = []

    def slow_load(name: str) -> FakeModel:
        loads.append(name)
        gate.wait(5)
        return FakeModel()

    client = client_with(listener_with(load=slow_load, cached=False), config=voice.VoiceConfig(model="tiny"))
    first = client.post("/api/voice/prepare")
    assert first.status_code == 200
    assert first.json()["listen"]["state"] == "loading"
    assert client.post("/api/voice/prepare").json()["listen"]["state"] == "loading"  # a second click starts nothing new
    gate.set()
    assert wait_for_state(client, "ready")["listen"]["error"] is None
    assert loads == ["tiny"]


def test_a_model_that_cannot_load_says_why_and_prepare_tries_again():
    attempts: list[str] = []

    def failing_load(name: str):
        attempts.append(name)
        raise OSError("connection refused while fetching the model")

    client = client_with(listener_with(load=failing_load, cached=False))
    client.post("/api/voice/prepare")
    body = wait_for_state(client, "error")
    assert body["listen"]["error"] == "Voice couldn't get ready: the listening model needs the internet once, to download."
    assert "connection refused" not in json.dumps(body)
    client.post("/api/voice/prepare")
    wait_for_state(client, "error")
    assert len(attempts) == 2


def test_prepare_without_the_add_on_only_reports():
    res = client_with(listener_with(installed=False)).post("/api/voice/prepare")
    assert res.status_code == 200
    assert res.json()["listen"]["state"] == "idle"
    assert res.json()["ready"] is False


# --------------------------------------------------------------------------- transcribe


def test_transcribe_answers_the_words_the_model_heard():
    model = FakeModel(Segment(" Plan the week."), Segment(" Then check the inbox. "))
    client = client_with(listener_with(model), config=voice.VoiceConfig(language="en"))
    res = client.post("/api/voice/transcribe", content=b"\x1aE\xdf\xa3webm-audio", headers={"content-type": "audio/webm"})
    assert res.status_code == 200
    assert res.json() == {"text": "Plan the week. Then check the inbox.", "language": "en", "duration_s": 3.0, "dropped": False}
    (samples, kwargs), = model.calls
    assert samples == 3 * SECOND
    assert kwargs["language"] == "en"
    assert kwargs["vad_filter"] is True
    assert kwargs["condition_on_previous_text"] is False


def test_transcribe_lets_whisper_detect_the_language_when_none_is_set():
    model = FakeModel()
    client_with(listener_with(model), config=voice.VoiceConfig(language=None)).post("/api/voice/transcribe", content=b"audio")
    assert model.calls[0][1]["language"] is None


def test_a_silence_phantom_comes_back_empty():
    client = client_with(listener_with(FakeModel(Segment(" Thank you."))))
    assert client.post("/api/voice/transcribe", content=b"audio").json() == {"text": "", "language": "en", "duration_s": 3.0, "dropped": True}


def test_segments_that_are_probably_noise_are_left_out():
    model = FakeModel(Segment(" Book the dentist."), Segment(" Subscribe now", no_speech_prob=0.9, avg_logprob=-1.4),
                      Segment(" quietly said", no_speech_prob=0.9, avg_logprob=-0.4))
    assert client_with(listener_with(model)).post("/api/voice/transcribe", content=b"audio").json()["text"] == "Book the dentist. quietly said"


def test_an_empty_recording_is_refused():
    res = client_with().post("/api/voice/transcribe", content=b"")
    assert res.status_code == 400
    assert res.json() == {"error": "There was no recording to read.", "reason": "empty"}


def test_a_recording_that_cannot_be_read_is_refused():
    def bad_decode(data: bytes):
        raise ValueError("Invalid data found when processing input")

    res = client_with(listener_with(decode=bad_decode)).post("/api/voice/transcribe", content=b"not audio")
    assert res.status_code == 400
    assert res.json() == {"error": "That recording couldn't be read.", "reason": "bad_audio"}


def test_a_recording_over_the_time_limit_is_refused_before_the_model_runs():
    model = FakeModel()
    long_decode = lambda data: [0.0] * int((voice.MAX_SECONDS + 1) * SECOND)  # noqa: E731
    res = client_with(listener_with(model, decode=long_decode)).post("/api/voice/transcribe", content=b"audio")
    assert res.status_code == 413
    assert res.json()["reason"] == "too_long"
    assert res.json()["error"] == "That was too long to hear in one go. Keep each turn under 2 minutes."
    assert model.calls == []


def test_a_recording_of_exactly_the_time_limit_is_heard():
    exact = lambda data: [0.0] * (voice.MAX_SECONDS * SECOND)  # noqa: E731
    res = client_with(listener_with(decode=exact)).post("/api/voice/transcribe", content=b"audio")
    assert res.status_code == 200
    assert res.json()["duration_s"] == voice.MAX_SECONDS


def test_an_upload_over_the_size_limit_is_refused(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(voice, "MAX_UPLOAD_BYTES", 1000)
    model = FakeModel()
    client = client_with(listener_with(model))
    res = client.post("/api/voice/transcribe", content=b"x" * 1001)
    assert res.status_code == 413
    assert res.json() == {"error": "That recording is too big.", "reason": "too_big"}

    def chunks():  # no Content-Length: the size is counted while reading
        for _ in range(4):
            yield b"y" * 400

    res = client.post("/api/voice/transcribe", content=chunks())
    assert res.status_code == 413
    assert model.calls == []
    assert client.post("/api/voice/transcribe", content=b"x" * 1000).status_code == 200


def test_transcribe_without_the_add_on_is_503():
    res = client_with(listener_with(installed=False)).post("/api/voice/transcribe", content=b"audio")
    assert res.status_code == 503
    assert res.json() == {"error": "The voice add-on isn't installed yet. Restart the Console while online to add it.", "reason": "not_installed"}


def test_transcribe_when_the_model_cannot_load_is_503():
    def failing_load(name: str):
        raise RuntimeError("no such model")

    res = client_with(listener_with(load=failing_load)).post("/api/voice/transcribe", content=b"audio")
    assert res.status_code == 503
    assert res.json() == {"error": "Voice couldn't get ready: the listening model needs the internet once, to download.", "reason": "not_ready"}


def test_transcription_runs_off_the_event_loop():
    model = FakeModel()
    client_with(listener_with(model)).post("/api/voice/transcribe", content=b"audio")
    assert model.on_event_loop == [False]


def test_one_transcription_runs_at_a_time():
    model = FakeModel(delay=0.15)
    listener = listener_with(model)
    threads = [threading.Thread(target=listener.transcribe, args=(b"audio", "base", None)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(model.calls) == 3
    assert model.most_at_once == 1


def test_the_model_loads_once_and_is_reused():
    loads: list[str] = []

    def load(name: str) -> FakeModel:
        loads.append(name)
        return FakeModel()

    client = client_with(listener_with(load=load), config=voice.VoiceConfig(model="tiny"))
    for _ in range(3):
        client.post("/api/voice/transcribe", content=b"audio")
    assert loads == ["tiny"]
    assert client.get("/api/voice/status").json()["listen"]["state"] == "ready"


# --------------------------------------------------------------------------- speak


def test_speak_answers_mp3_in_the_configured_voice():
    synth = FakeSynth(b"ID3\x04spoken")
    res = client_with(speaker=speaker_with(synth), config=voice.VoiceConfig(voice="en-GB-RyanNeural")).post(
        "/api/voice/speak", json={"text": "  Your week is clear.\n\nThe rest is on screen.  "})
    assert res.status_code == 200
    assert res.headers["content-type"] == "audio/mpeg"
    assert res.headers["cache-control"] == "no-store"
    assert res.content == b"ID3\x04spoken"
    assert synth.calls == [("Your week is clear. The rest is on screen.", "en-GB-RyanNeural")]


def test_speak_refuses_nothing_to_say():
    synth = FakeSynth()
    for body in ({"text": "   "}, {}):
        res = client_with(speaker=speaker_with(synth)).post("/api/voice/speak", json=body)
        assert res.status_code == 400
        assert res.json() == {"error": "There's nothing to say.", "reason": "empty"}
    assert synth.calls == []


def test_speak_refuses_text_over_the_limit():
    synth = FakeSynth()
    res = client_with(speaker=speaker_with(synth)).post("/api/voice/speak", json={"text": "a" * (voice.MAX_SPEAK_CHARS + 1)})
    assert res.status_code == 413
    assert res.json()["reason"] == "too_long"
    assert synth.calls == []
    assert client_with(speaker=speaker_with(synth)).post("/api/voice/speak", json={"text": "a" * voice.MAX_SPEAK_CHARS}).status_code == 200


def test_speak_without_the_add_on_is_503():
    res = client_with(speaker=speaker_with(installed=False)).post("/api/voice/speak", json={"text": "Hello."})
    assert res.status_code == 503
    assert res.json()["reason"] == "not_installed"


def test_speak_says_plainly_when_the_voice_service_cannot_be_reached():
    res = client_with(speaker=speaker_with(FakeSynth(raises=OSError("Cannot connect to host speech.platform.bing.com:443")))).post(
        "/api/voice/speak", json={"text": "Hello."})
    assert res.status_code == 502
    assert res.json() == {"error": "The free voice service couldn't be reached. Check the internet connection.", "reason": "offline"}


def test_speak_with_no_audio_back_is_502():
    res = client_with(speaker=speaker_with(FakeSynth(b""))).post("/api/voice/speak", json={"text": "Hello."})
    assert res.status_code == 502
    assert res.json()["reason"] == "offline"


def test_speak_gives_up_after_the_time_limit(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(voice, "SPEAK_TIMEOUT_S", 0.05)
    res = client_with(speaker=speaker_with(FakeSynth(delay=1.0))).post("/api/voice/speak", json={"text": "Hello."})
    assert res.status_code == 504
    assert res.json() == {"error": "The free voice service took too long to answer.", "reason": "timeout"}
