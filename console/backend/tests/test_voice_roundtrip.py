"""A real round trip (design part 3, "Done when"): edge-tts says a sentence and faster-whisper hears it back.

Nothing here is faked. It skips when the voice add-ons are missing, or when Microsoft's free voice service (or,
before the model is on disk, Hugging Face) can't be reached. The first run downloads the listening model once
(about 145 MB for ``base``; ``HEARTBEAT_VOICE_TEST_MODEL`` picks another).
"""

from __future__ import annotations

import importlib.util
import io
import os
import re
import socket
import wave

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from heartbeat_console import voice

SENTENCE = "Please book a meeting with the design team for Thursday morning."
MODEL = os.environ.get("HEARTBEAT_VOICE_TEST_MODEL", "base")

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("faster_whisper") is None or importlib.util.find_spec("edge_tts") is None,
    reason="the voice add-ons (faster-whisper, edge-tts) are not installed",
)


def reachable(host: str) -> bool:
    try:
        socket.create_connection((host, 443), timeout=3).close()
        return True
    except OSError:
        return False


def need_the_model() -> None:
    if not voice._whisper_cached(MODEL) and not reachable("huggingface.co"):
        pytest.skip(f"offline, and the {MODEL!r} listening model is not downloaded yet")


@pytest.fixture(scope="module")
def client() -> TestClient:
    app = FastAPI()
    app.include_router(voice.router)
    listener = voice.Listener()  # the real engines, in an instance of its own
    app.dependency_overrides[voice.get_listener] = lambda: listener
    app.dependency_overrides[voice.get_speaker] = lambda: voice.Speaker()
    app.dependency_overrides[voice.get_config] = lambda: voice.VoiceConfig(model=MODEL)  # language: detected, as in his settings
    return TestClient(app)


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def test_edge_tts_says_a_sentence_and_faster_whisper_hears_it_back(client: TestClient):
    if not reachable("speech.platform.bing.com"):
        pytest.skip("offline: Microsoft's free voice service can't be reached")
    need_the_model()
    spoken = client.post("/api/voice/speak", json={"text": SENTENCE})
    assert spoken.status_code == 200, spoken.text
    assert spoken.headers["content-type"] == "audio/mpeg"
    assert len(spoken.content) > 5_000
    heard = client.post("/api/voice/transcribe", content=spoken.content, headers={"content-type": "audio/mpeg"})
    assert heard.status_code == 200, heard.text
    assert words(heard.json()["text"]) == words(SENTENCE)
    assert heard.json()["language"] == "en"
    assert heard.json()["dropped"] is False


def test_silence_comes_back_as_nothing_heard(client: TestClient):
    need_the_model()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16_000)
        wav.writeframes(b"\x00\x00" * 16_000 * 2)  # two seconds of silence
    heard = client.post("/api/voice/transcribe", content=buffer.getvalue(), headers={"content-type": "audio/wav"})
    assert heard.status_code == 200, heard.text
    assert heard.json()["text"] == ""
