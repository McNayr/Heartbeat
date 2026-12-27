"""/api/voice: talk with the Chief of Staff (design part 3). Every engine here is a fake: no model, no network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from heartbeat_console import voice

PROFILE = "front-desk"  # a made-up orchestrator profile name


def write_config(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --------------------------------------------------------------------------- the voice settings


def test_the_profile_config_names_the_model_language_and_voice(tmp_path: Path):
    profile = write_config(tmp_path / "profile.yaml", """
stt:
  provider: local
  local:
    model: small
    language: en
tts:
  provider: edge
  edge:
    voice: en-GB-SoniaNeural
""")
    cfg = voice.read_voice_config(profile, tmp_path / "missing.yaml")
    assert (cfg.model, cfg.language, cfg.voice) == ("small", "en", "en-GB-SoniaNeural")


def test_each_setting_falls_back_to_the_default_config_then_to_the_free_defaults(tmp_path: Path):
    profile = write_config(tmp_path / "profile.yaml", "stt:\n  local:\n    model: tiny\n")
    default = write_config(tmp_path / "default.yaml", "stt:\n  local:\n    model: medium\n    language: de\n")
    cfg = voice.read_voice_config(profile, default)
    assert cfg.model == "tiny"  # the profile wins
    assert cfg.language == "de"  # the profile has none: the default config's
    assert cfg.voice == "en-US-AriaNeural"  # neither has one: the free default
    bare = voice.read_voice_config(tmp_path / "none.yaml", tmp_path / "none-either.yaml")
    assert (bare.model, bare.language, bare.voice) == ("base", None, "en-US-AriaNeural")


def test_an_empty_language_means_auto(tmp_path: Path):
    profile = write_config(tmp_path / "profile.yaml", "stt:\n  local:\n    model: base\n    language: ''\n")
    default = write_config(tmp_path / "default.yaml", "stt:\n  local:\n    language: fr\n")
    assert voice.read_voice_config(profile, default).language is None


@pytest.mark.parametrize(
    "text",
    [
        "stt: [not, a, mapping]\n",
        ": : :\n  - broken",
        "just a string\n",
        "stt:\n  local: 7\ntts:\n  edge: null\n",
        "",  # an empty file
        "- stt\n- tts\n",  # a list that names the sections
        "a note about stt and tts\n",  # text that names them
    ],
)
def test_a_broken_config_reads_as_the_defaults(tmp_path: Path, text: str):
    profile = write_config(tmp_path / "profile.yaml", text)
    cfg = voice.read_voice_config(profile, tmp_path / "missing.yaml")
    assert (cfg.model, cfg.language, cfg.voice) == ("base", None, "en-US-AriaNeural")


def test_the_settings_come_from_the_orchestrator_profile_under_hermes_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "hermes-home"
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setenv("ORCHESTRATOR_PROFILE", PROFILE)
    assert voice.config_files() == (root / "profiles" / PROFILE / "config.yaml", root / "config.yaml")
    # HERMES_HOME may already point at the profile's own home
    monkeypatch.setenv("HERMES_HOME", str(root / "profiles" / PROFILE))
    assert voice.config_files() == (root / "profiles" / PROFILE / "config.yaml", root / "config.yaml")
    monkeypatch.delenv("ORCHESTRATOR_PROFILE")
    monkeypatch.setenv("HERMES_HOME", str(root))
    assert voice.config_files()[0] == root / "profiles" / "orchestrator" / "config.yaml"


def test_other_providers_in_hermes_get_a_plain_note_and_the_free_parts_still_run():
    assert voice.config_notes(voice.VoiceConfig()) == []
    notes = voice.config_notes(voice.VoiceConfig(stt_provider="groq", tts_provider="elevenlabs"))
    assert notes == [
        "Hermes is set to listen with groq, but the Console always listens on this computer, for free.",
        "Hermes is set to speak with elevenlabs, but the Console always uses the free Microsoft voice.",
    ]


@pytest.mark.parametrize(
    ("system", "machine", "release", "supported"),
    [
        ("linux", "x86_64", "6.8.0", True),
        ("linux", "aarch64", "6.8.0", True),
        ("linux", "armv7l", "6.1.0", False),
        ("darwin", "arm64", "23.4.0", True),  # macOS 14
        ("darwin", "arm64", "24.1.0", True),
        ("darwin", "arm64", "22.6.0", False),  # macOS 13: no listening wheels for Python 3.14
        ("darwin", "x86_64", "23.4.0", False),  # an Intel Mac
        ("win32", "AMD64", "11", True),
        ("win32", "ARM64", "11", True),
        ("win32", "x86", "10", False),
        ("freebsd14", "amd64", "14.1", False),
    ],
)
def test_listening_is_offered_where_its_wheels_exist(system: str, machine: str, release: str, supported: bool):
    assert voice.listening_supported(system, machine, release) is supported


# --------------------------------------------------------------------------- Whisper's silence phantoms


@pytest.mark.parametrize("text", ["", "   ", "Thank you.", "thank you", "Thanks for watching!", "Thank you for watching.", "you", "You.",
                                  "Bye.", "Thank you. Thank you. Thank you.", "Thanks, bye!", "Subtitles by the Amara.org community",
                                  "Please subscribe.", "The end."])
def test_silence_phantoms_are_dropped(text: str):
    assert voice.is_phantom(text) is True


@pytest.mark.parametrize("text", ["Thank you for the update on the budget.", "What should I do first?", "Okay.", "Yes.", "You can send it now.",
                                  "Bye for now, see you tomorrow at nine."])
def test_real_words_are_kept(text: str):
    assert voice.is_phantom(text) is False
