"""What a ``heartbeat-theme`` v1 file is, and every check on one. Standard library only, no imports from the Console.

``themes.py`` saves and serves themes with these checks. A theme store's repository can run this file on its own,
with ``parse_store_theme``.

A theme file is one JSON object::

    {"format": "heartbeat-theme", "version": 1, "id": "my-theme", "name": "My theme",
     "seeds": {"ground": "#101020", "accent": "#ff4fd8"},   # optional
     "dark": {<every token>}, "light": {<every token>}}

A theme may come from someone else, so validation is strict and the same for every door in (only a file already
in the Console's themes folder is spared the newest contrast pairs, ``_added_later``):

* at most ``MAX_BYTES``, no unknown or repeated keys, every token present in both modes;
* values are ``#rrggbb`` (translucent tokens may be ``#rrggbbaa``), so no CSS text can get in;
* the id is a short lowercase slug;
* green (``active``), amber (``unranked``) and red (``attention``) are the built-in ones. The other status
  colours (``paused``, ``running``, ``review``, ``done``, ``ready``, ``idle``, ``unknown``, ``tool``) are the
  theme's own: they must be readable, but nothing stops a theme from painting one of them green. A store theme
  (``validate_store_theme``) may change none of the eleven, and its ``attention-soft`` must be that red at any
  opacity;
* text must pass WCAG AA: the pairs of ``frontend/src/themes/themes.test.tsx``, and text on ``accent-soft``,
  ``attention-soft`` and ``glass-bg`` at the file's own alpha over every surface (the dim text of a selected
  row only over ``canvas`` and ``panel``). Those fills are checked alone; the one stack checked together is the
  chat's approval card, over ``canvas`` with and without the page's ``glow``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any, Literal

Mode = Literal["dark", "light"]
Tokens = dict[str, str]
Theme = dict[str, Any]
Rgb = tuple[float, float, float]

FORMAT = "heartbeat-theme"
VERSION = 1
MODES: tuple[Mode, ...] = ("dark", "light")
MAX_BYTES = 16 * 1024  # a complete theme is about 3 KB
MAX_ID = 40
MAX_NAME = 60
ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SOLID_RE = re.compile(r"#[0-9a-fA-F]{6}")
TRANSLUCENT_RE = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?")
# Names Windows will not use for a file.
DEVICE_NAMES = frozenset({"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))})

SURFACES = ("canvas", "panel", "elevated", "hover")
# Order is the file's order. The names are the --color-* names of index.css, then the other themed properties.
TOKENS = (
    *SURFACES, "line", "line-strong", "fg", "fg-2", "fg-3", "fg-4", "accent", "accent-strong", "accent-soft",
    "active", "unranked", "paused", "attention", "attention-soft", "running", "review", "done", "ready", "idle",
    "unknown", "tool", "tint", "well", "scrim", "on-accent", "on-attention", "glow",
    "glass-bg", "glass-edge", "shadow-color",
)
TRANSLUCENT = frozenset({"line", "line-strong", "accent-soft", "attention-soft", "glass-bg", "glass-edge", "shadow-color"})

# The halo theme's status colours, which the generator uses. Only green, amber and red (FIXED_STATUS) are the same in
# every theme and a file may not change them: a shared theme cannot repaint "needs you" (attention, red) as
# "all good". The others are not fixed (Classic has its own blues), except in a store theme.
STATUS: dict[Mode, Tokens] = {
    "dark": {
        "active": "#34d399", "unranked": "#fbbf24", "paused": "#8593a8", "attention": "#ff6b85",
        "running": "#4ed6ea", "review": "#b9a0ff", "done": "#8cb8ff", "ready": "#38bdf8", "idle": "#64748b",
        "unknown": "#6b6b76", "tool": "#ff9e45",
    },
    "light": {
        "active": "#05603f", "unranked": "#7a4a00", "paused": "#4a5670", "attention": "#980c28",
        "running": "#05606e", "review": "#6b2fb5", "done": "#2846a8", "ready": "#075985", "idle": "#56627a",
        "unknown": "#6b7280", "tool": "#8a4200",
    },
}
FIXED_STATUS = ("active", "unranked", "attention")  # green, amber, red

# The contrast pairs (themes.test.tsx). [text, fill, fill strength] over every surface.
TEXT = ("fg", "fg-2", "fg-3", "fg-4", "accent", "accent-strong", "active", "unranked", "paused", "attention",
        "running", "review", "done", "ready", "tool")
OVERLAYS = (
    ("active", "active", 0.1), ("unranked", "unranked", 0.1), ("attention", "attention", 0.15),
    ("running", "running", 0.1), ("review", "review", 0.1), ("done", "done", 0.1), ("ready", "ready", 0.1),
    ("fg-3", "unknown", 0.2), ("fg-2", "idle", 0.15), ("fg-2", "paused", 0.15), ("fg-2", "tint", 0.06),
    ("fg-3", "tint", 0.06), ("fg-2", "well", 0.4), ("fg", "well", 0.4), ("fg", "accent", 0.12),
)
# The fills whose strength the file chooses, and the text that must be readable on each at that strength.
SOFT_FILLS = (
    ("accent-soft", ("fg", "fg-2", "accent-strong")),  # the "once" approval button, your chat messages
    ("attention-soft", ("fg", "fg-2")),  # chat errors, the hovered Deny button
    ("glass-bg", ("fg", "fg-2", "fg-3", "fg-4", "accent-strong", "attention")),  # cards, chat replies and their links
)
# Dim text on accent-soft: selected rows (path, time, count) and the time on your own chat messages. They sit on
# the page or a panel, never on the hover surface, so only those two are checked.
ROW_TEXT = ("fg-3", "fg-4")
ROW_SURFACES = ("canvas", "panel")
# The chat's approval card stacks its layers (LiveBubble.tsx: glass; ApprovalCard.tsx: unranked at 10%, and the
# buttons and the command on that), so they are also checked together. The chat sits on canvas, so only there.
GLOW_STRENGTH = 0.1  # index.css: the most of --color-glow that body's gradient mixes into the canvas
GLOWING = " over the glow"
CARD_TEXT = ("fg", "fg-2", "fg-3", "fg-4", "attention")
CARD_FILLS: tuple[tuple[str, float | None], ...] = (  # each under fg; None: the file's own alpha
    ("accent-soft", None),  # "Approve once"
    ("attention-soft", None),  # the hovered Deny button
    ("well", 0.3),  # the command
)
# The Office's colours that do not come from the theme file but are drawn on it (themes.css, --office-*).
OFFICE_ROOMS = (
    "#a78bfa", "#8b9bff", "#e3a857", "#3ccfc0", "#f0906a", "#7fa6d8", "#a3d27f", "#c9a27e", "#94a3b8",
    "#e58fb5", "#6cc4e8", "#d4c25a", "#8fd0b0", "#c49ae8", "#e8a46c",
)
OFFICE: dict[Mode, dict[str, Any]] = {
    "dark": {"ceo_text": "#ecd5a8", "ceo_bg": ("#e3c58f", 0.07), "on_unranked": "#2a1d00", "on_ready": "#03131d"},
    "light": {"ceo_text": "#6b4e12", "ceo_bg": ("#926e1e", 0.1), "on_unranked": "#ffffff", "on_ready": "#ffffff"},
}


class ThemeError(Exception):
    """A refusal, with the HTTP status it becomes."""

    def __init__(self, message: str, status: int = 400, reason: str = "invalid", failures: list[str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.failures = failures


# ---------------------------------------------------------------- colour


def _rgb(value: str) -> Rgb:
    return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))


def _over(top: str, bottom: Rgb, alpha: float) -> Rgb:
    r, g, b = (t * alpha + u * (1 - alpha) for t, u in zip(_rgb(top), bottom))
    return (r, g, b)


def _alpha(value: str) -> float:
    """The opacity of ``#rrggbb`` (1) or ``#rrggbbaa``."""
    return int(value[7:9] or "ff", 16) / 255


def _linear(channel: float) -> float:
    s = channel / 255
    return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4


def contrast(a: Rgb, b: Rgb) -> float:
    """The WCAG 2 contrast ratio of two opaque colours."""
    la, lb = (0.2126 * _linear(c[0]) + 0.7152 * _linear(c[1]) + 0.0722 * _linear(c[2]) for c in (a, b))
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _pairs(tokens: Tokens, mode: Mode) -> Iterator[tuple[str, str, str, Rgb, Rgb, float]]:
    """(label, ink token, fill token, ink, ground, minimum) for everything that must be readable."""

    def colour(name: str) -> Rgb:
        return _rgb(tokens[name])

    for surface in SURFACES:
        for text in TEXT:
            yield f"{text} on {surface}", text, surface, colour(text), colour(surface), 4.5
        for text, fill, alpha in OVERLAYS:
            ground = _over(tokens[fill], colour(surface), alpha)
            yield f"{text} on {fill}/{alpha} over {surface}", text, fill, colour(text), ground, 4.5
        for fill, texts in SOFT_FILLS:
            ground = _over(tokens[fill], colour(surface), _alpha(tokens[fill]))
            for text in texts:
                yield f"{text} on {fill} over {surface}", text, fill, colour(text), ground, 4.5
    for surface in ROW_SURFACES:
        ground = _over(tokens["accent-soft"], colour(surface), _alpha(tokens["accent-soft"]))
        for text in ROW_TEXT:
            yield f"{text} on accent-soft over {surface}", text, "accent-soft", colour(text), ground, 4.5
    for where, glow in (("", 0.0), (GLOWING, GLOW_STRENGTH)):
        page = _over(tokens["glow"], colour("canvas"), glow)
        glass = _over(tokens["glass-bg"], page, _alpha(tokens["glass-bg"]))
        card = _over(tokens["unranked"], glass, 0.1)
        for text in CARD_TEXT:
            yield f"{text} on the approval card{where}", text, "unranked", colour(text), card, 4.5
        for fill, strength in CARD_FILLS:
            ground = _over(tokens[fill], card, _alpha(tokens[fill]) if strength is None else strength)
            label = fill if strength is None else f"{fill}/{strength}"
            yield f"fg on {label} on the approval card{where}", "fg", fill, colour("fg"), ground, 4.5
    for fill in ("accent", "accent-strong"):
        yield f"on-accent on {fill}", "on-accent", fill, colour("on-accent"), colour(fill), 4.5
    yield "on-attention on attention", "on-attention", "attention", colour("on-attention"), colour("attention"), 4.5
    office = OFFICE[mode]
    for room in OFFICE_ROOMS:
        ground = _over(room, colour("canvas"), 0.06)
        for text in ("fg", "fg-3"):
            yield f"{text} in an Office room", text, "canvas", colour(text), ground, 4.5
    ceo_bg, ceo_alpha = office["ceo_bg"]
    yield "Office CEO plate", "office", "canvas", _rgb(office["ceo_text"]), _over(ceo_bg, colour("canvas"), ceo_alpha), 4.5
    yield "Office blocked mark", "office", "unranked", _rgb(office["on_unranked"]), colour("unranked"), 4.5
    yield "Office done mark", "office", "ready", _rgb(office["on_ready"]), colour("ready"), 4.5
    for mark in ("idle", "unknown"):
        for surface in ("canvas", "panel"):
            yield f"{mark} dot on {surface}", mark, surface, colour(mark), colour(surface), 3.0


def _added_later(label: str, ink: str, fill: str) -> bool:
    """The pairs added after themes were already being saved: a file in the folder is not refused for them."""
    return label.endswith(GLOWING) or (fill == "accent-soft" and ink in ROW_TEXT) or (ink, fill) == ("accent-strong", "glass-bg")


def contrast_failures(theme: Theme, *, saved: bool = False) -> list[str]:
    """Every pair of either mode below WCAG AA, as ``"dark: fg on hover: 3.10 < 4.5"``.

    ``saved``: only the pairs a file already in the folder must pass.
    """
    failures: dict[str, None] = {}  # in order, once each (the Office rooms repeat a label)
    for mode in MODES:
        for label, ink_token, fill, ink, ground, minimum in _pairs(theme[mode], mode):
            ratio = contrast(ink, ground)
            if ratio < minimum and not (saved and _added_later(label, ink_token, fill)):
                failures[f"{mode}: {label}: {ratio:.2f} < {minimum}"] = None
    return list(failures)


# ---------------------------------------------------------------- validation


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ThemeError("a key appears twice in the file")
    return dict(pairs)


def load_json(data: bytes) -> dict[str, Any]:
    """The JSON object in ``data``, refused when too large, not JSON, not an object or with repeated keys."""
    if len(data) > MAX_BYTES:
        raise ThemeError(f"larger than {MAX_BYTES // 1024} KB", 413, "too_large")
    try:
        parsed = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
    except ThemeError:
        raise
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ThemeError("not a JSON file") from exc
    if not isinstance(parsed, dict):
        raise ThemeError("not a theme file: expected a JSON object")
    return parsed


def _exact_keys(value: Any, where: str, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ThemeError(f"{where} must be an object")
    if unknown := sorted(set(value) - set(required) - set(optional)):
        # ascii(): a key from a strange file must not break the answer's encoding.
        raise ThemeError(f"{where} has unknown keys: {', '.join(ascii(k[:30]) for k in unknown[:5])}")
    if missing := [k for k in required if k not in value]:
        raise ThemeError(f"{where} is missing: {', '.join(missing[:5])}")
    return value


def _colour(value: Any, where: str, pattern: re.Pattern[str] = SOLID_RE) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        shape = "#rrggbb or #rrggbbaa" if pattern is TRANSLUCENT_RE else "#rrggbb"
        raise ThemeError(f"{where} must be a colour written {shape}")
    return value.lower()


def _name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > MAX_NAME or not value.strip().isprintable():
        raise ThemeError(f"name must be 1 to {MAX_NAME} printable characters")
    return value.strip()


def valid_id(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= MAX_ID and bool(ID_RE.fullmatch(value)) and value not in DEVICE_NAMES


def validate_theme(raw: dict[str, Any], *, saved: bool = False) -> Theme:
    """``raw`` as a normalised theme (known keys in file order, lowercase colours), or ``ThemeError``.

    ``saved`` is for a file already in the folder (``contrast_failures``). Reserved ids are not refused here: that
    is about where a theme may be saved (``themes.ThemeStore``).
    """
    _exact_keys(raw, "the theme", ("format", "version", "id", "name", *MODES), ("seeds",))
    if raw["format"] != FORMAT:
        raise ThemeError(f"format must be {FORMAT!r}")
    if type(raw["version"]) is not int or raw["version"] != VERSION:
        raise ThemeError(f"version must be {VERSION}")
    if not valid_id(raw["id"]):
        raise ThemeError(f"id must be 1 to {MAX_ID} lowercase letters, digits and single hyphens")
    theme: Theme = {"format": FORMAT, "version": VERSION, "id": raw["id"], "name": _name(raw["name"])}
    if "seeds" in raw:
        seeds = _exact_keys(raw["seeds"], "seeds", ("ground", "accent"))
        theme["seeds"] = {key: _colour(seeds[key], f"seeds.{key}") for key in ("ground", "accent")}
    for mode in MODES:
        tokens = _exact_keys(raw[mode], mode, TOKENS)
        theme[mode] = {
            token: _colour(tokens[token], f"{mode}.{token}", TRANSLUCENT_RE if token in TRANSLUCENT else SOLID_RE)
            for token in TOKENS
        }
        for token in FIXED_STATUS:
            if theme[mode][token] != STATUS[mode][token]:
                raise ThemeError(f"{mode}.{token} is a status colour and must stay {STATUS[mode][token]}")
    if failures := contrast_failures(theme, saved=saved):
        raise ThemeError(f"text would be hard to read: {len(failures)} pairs are below WCAG AA", 422, "contrast", failures)
    return theme


def parse_theme(data: bytes, *, saved: bool = False) -> Theme:
    return validate_theme(load_json(data), saved=saved)


# ---------------------------------------------------------------- the store's stricter rule


def validate_store_theme(raw: dict[str, Any]) -> Theme:
    """``validate_theme``, and all eleven status colours must be Halo's: a listed theme cannot repaint any state.

    ``attention-soft``, the fill behind chat errors, must be the ``attention`` red too; its opacity is the theme's.
    """
    theme = validate_theme(raw)
    for mode in MODES:
        for token, colour in STATUS[mode].items():
            if theme[mode][token] != colour:
                raise ThemeError(f"{mode}.{token} is a status colour and a store theme must keep {colour}")
        red = STATUS[mode]["attention"]
        if theme[mode]["attention-soft"][:7] != red:
            raise ThemeError(f"{mode}.attention-soft is the error fill and a store theme must keep it {red}")
    return theme


def parse_store_theme(data: bytes) -> Theme:
    return validate_store_theme(load_json(data))
