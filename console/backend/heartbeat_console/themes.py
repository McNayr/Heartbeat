"""``/api/themes``: theme files (``heartbeat-theme`` v1): list, save, import, export and generate.

A theme file is one JSON object::

    {"format": "heartbeat-theme", "version": 1, "id": "my-theme", "name": "My theme",
     "seeds": {"ground": "#101020", "accent": "#ff4fd8"},   # optional
     "dark": {<every token>}, "light": {<every token>}}

Saved themes live in ``<Console config folder>/themes/<id>.json``: ``HEARTBEAT_CONSOLE_THEMES_DIR``, else
``themes/`` next to the lanes file (by default ``~/.config/heartbeat-console/themes``).

A theme may come from someone else, so validation is strict and the same for every door in:

* at most ``MAX_BYTES``, no unknown or repeated keys, every token present in both modes;
* values are ``#rrggbb`` (translucent tokens may be ``#rrggbbaa``), so no CSS text can get in;
* the file name is the theme's id, a short lowercase slug, never anything else the caller says;
* green (``active``), amber (``unranked``) and red (``attention``) are the built-in ones. The other status
  colours (``paused``, ``running``, ``review``, ``done``, ``ready``, ``idle``, ``unknown``, ``tool``) are the
  theme's own: they must be readable, but nothing stops a theme from painting one of them green;
* text must pass WCAG AA: the pairs of ``frontend/src/themes/themes.test.tsx``, and text on ``accent-soft``,
  ``attention-soft`` and ``glass-bg`` at the file's own alpha over every surface. Those fills are checked
  alone; the one stack checked together is the chat's approval card, over ``canvas``.
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

Mode = Literal["dark", "light"]
Tokens = dict[str, str]
Theme = dict[str, Any]
Rgb = tuple[float, float, float]

FORMAT = "heartbeat-theme"
VERSION = 1
MODES: tuple[Mode, ...] = ("dark", "light")
MAX_BYTES = 16 * 1024  # a complete theme is about 3 KB
MAX_SAVED = 100
MAX_ID = 40
MAX_NAME = 60
ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SOLID_RE = re.compile(r"#[0-9a-fA-F]{6}")
TRANSLUCENT_RE = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?")
# The built-in themes' ids (frontend/src/themes), and names Windows will not use for a file.
RESERVED_IDS = frozenset({
    "halo", "classic", "grid-encom", "grid-dillinger", "grid-ares", "neon-rain",
    "titan-cockpit", "code-rain", "chrome-pirate",
})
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
# "all good". The others are not fixed (Classic has its own blues).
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
    ("glass-bg", ("fg", "fg-2", "fg-3", "fg-4", "attention")),  # cards and chat replies
)
# The chat's approval card stacks its layers (LiveBubble.tsx: glass; ApprovalCard.tsx: unranked at 10%, and the
# buttons and the command on that), so they are also checked together. The chat sits on canvas, so only there.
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
    glass = _over(tokens["glass-bg"], colour("canvas"), _alpha(tokens["glass-bg"]))
    card = _over(tokens["unranked"], glass, 0.1)
    for text in CARD_TEXT:
        yield f"{text} on the approval card", text, "unranked", colour(text), card, 4.5
    for fill, strength in CARD_FILLS:
        ground = _over(tokens[fill], card, _alpha(tokens[fill]) if strength is None else strength)
        label = fill if strength is None else f"{fill}/{strength}"
        yield f"fg on {label} on the approval card", "fg", fill, colour("fg"), ground, 4.5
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


def contrast_failures(theme: Theme) -> list[str]:
    """Every pair of either mode below WCAG AA, as ``"dark: fg on hover: 3.10 < 4.5"``."""
    failures: dict[str, None] = {}  # in order, once each (the Office rooms repeat a label)
    for mode in MODES:
        for label, _, _, ink, ground, minimum in _pairs(theme[mode], mode):
            ratio = contrast(ink, ground)
            if ratio < minimum:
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


def validate_theme(raw: dict[str, Any]) -> Theme:
    """``raw`` as a normalised theme (known keys in file order, lowercase colours), or ``ThemeError``.

    Reserved ids are not refused here: that is about where a theme may be saved (``ThemeStore``).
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
    if failures := contrast_failures(theme):
        raise ThemeError(f"text would be hard to read: {len(failures)} pairs are below WCAG AA", 422, "contrast", failures)
    return theme


def parse_theme(data: bytes) -> Theme:
    return validate_theme(load_json(data))


# ---------------------------------------------------------------- generator


def _oklab(value: str) -> tuple[float, float, float]:
    r, g, b = (_linear(c) for c in _rgb(value))
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (
        0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
        1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
        0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s,
    )


def _oklch(value: str) -> tuple[float, float, float]:
    """(lightness 0..1, chroma, hue in radians)."""
    lightness, a, b = _oklab(value)
    return lightness, math.hypot(a, b), math.atan2(b, a)


def _hex(lightness: float, chroma: float, hue: float) -> str:
    """The sRGB colour at this OKLCH lightness and hue, with as much of the chroma as the screen can show."""
    while True:
        a, b = chroma * math.cos(hue), chroma * math.sin(hue)
        l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
        m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
        s = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
        linear = (
            4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
        )
        if chroma <= 0 or all(-1e-4 <= c <= 1 + 1e-4 for c in linear):
            break
        chroma = max(0.0, chroma - 0.004)
    channels = []
    for c in linear:
        c = min(1.0, max(0.0, c))
        encoded = 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
        channels.append(round(encoded * 255))
    return "#{:02x}{:02x}{:02x}".format(*channels)


def _solve(lightness: float, chroma: float, hue: float, end: float, ok: Callable[[str], bool]) -> str:
    """Step the lightness from ``lightness`` towards ``end`` (1 white, 0 black) until ``ok``."""
    while True:
        colour = _hex(lightness, chroma, hue)
        if ok(colour) or lightness == end:
            return colour
        lightness = min(end, lightness + 0.01) if end > lightness else max(end, lightness - 0.01)


def _generate_mode(ground: str, accent: str, mode: Mode) -> Tokens:
    dark = mode == "dark"
    _, ground_chroma, ground_hue = _oklch(ground)
    accent_lightness, accent_chroma, accent_hue = _oklch(accent)
    tint_chroma = min(ground_chroma, 0.045 if dark else 0.018)
    levels = (0.13, 0.17, 0.205, 0.25) if dark else (0.93, 0.955, 0.978, 0.91)
    end = 1.0 if dark else 0.0

    tokens: Tokens = dict.fromkeys(TOKENS, "#000000")  # placeholders until each is set
    tokens.update({s: _hex(level, tint_chroma, ground_hue) for s, level in zip(SURFACES, levels)})
    tokens.update(STATUS[mode])
    tokens["tint"] = "#ffffff" if dark else _hex(0.2, tint_chroma, ground_hue)
    tokens["well"] = "#000000" if dark else "#ffffff"
    tokens["scrim"] = "#000000" if dark else tokens["tint"]
    tokens["on-accent"] = tokens["canvas"] if dark else "#ffffff"
    tokens["on-attention"] = "#1a0308" if dark else "#ffffff"

    def readable(token: str, minimum: float | None = None) -> Callable[[str], bool]:
        def ok(colour: str) -> bool:
            tokens[token] = colour
            return all(
                contrast(ink, behind) >= (minimum or needed) + 0.1
                for _, ink_token, fill, ink, behind, needed in _pairs(tokens, mode)
                if ink_token == token or (ink_token == "on-accent" and fill == token)
            )

        return ok

    # The accent first: one of the text overlays is drawn on it.
    start = min(0.9, max(0.72, accent_lightness)) if dark else min(0.52, max(0.35, accent_lightness))
    tokens["accent"] = _solve(start, accent_chroma, accent_hue, end, readable("accent"))
    # The soft fills before any other text: it is solved against them.
    tokens["accent-soft"] = tokens["accent"] + "1f"
    tokens["attention-soft"] = tokens["attention"] + "29"
    tokens["glass-bg"] = tokens["accent"] + "09" if dark else "#ffffff8c"
    stronger = _oklch(tokens["accent"])[0] + (0.07 if dark else -0.07)
    tokens["accent-strong"] = _solve(min(1.0, max(0.0, stronger)), accent_chroma, accent_hue, end, readable("accent-strong"))

    text_chroma = min(ground_chroma, 0.03 if dark else 0.06)
    starts = (0.96, 0.8, 0.73, 0.68) if dark else (0.22, 0.38, 0.43, 0.48)
    for token, level, minimum in zip(("fg", "fg-2", "fg-3", "fg-4"), starts, (7.0, 4.5, 4.5, 4.5)):
        tokens[token] = _solve(level, text_chroma, ground_hue, end, readable(token, minimum))

    line = tokens["accent"] if dark else tokens["fg"]
    tokens["line"] = line + "21"
    tokens["line-strong"] = line + "3d"
    tokens["glow"] = tokens["accent"]
    tokens["glass-edge"] = "#ffffff08" if dark else "#ffffffb3"
    tokens["shadow-color"] = "#000000e6" if dark else tokens["fg"] + "38"
    return tokens


def slug(name: str) -> str:
    """A theme id for ``name`` that no built-in uses."""
    text = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:MAX_ID].strip("-") or "theme"
    return f"{text[:MAX_ID - 6].strip('-')}-theme" if text in RESERVED_IDS | DEVICE_NAMES else text


def generate_theme(name: str, ground: str, accent: str) -> Theme:
    """A dark and a light palette from two seed colours. Raises ``ThemeError`` if one cannot be made readable."""
    name = _name(name)
    ground = _colour(ground, "ground")
    accent = _colour(accent, "accent")
    return validate_theme({
        "format": FORMAT, "version": VERSION, "id": slug(name), "name": name,
        "seeds": {"ground": ground, "accent": accent},
        **{mode: _generate_mode(ground, accent, mode) for mode in MODES},
    })


# ---------------------------------------------------------------- store


def dump_theme(theme: Theme) -> bytes:
    return (json.dumps(theme, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


class ThemeStore:
    """The saved themes in one folder. A file's name is always ``<validated id>.json``."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _path(self, theme_id: str) -> Path:
        if not valid_id(theme_id) or theme_id in RESERVED_IDS:
            raise ThemeError("no such theme", 404, "not_found")
        return self.directory / f"{theme_id}.json"

    def _read(self, path: Path) -> Theme:
        if path.is_symlink() or not path.is_file():
            raise ThemeError("not a regular file")
        with path.open("rb") as handle:
            theme = parse_theme(handle.read(MAX_BYTES + 1))
        if theme["id"] != path.stem:
            raise ThemeError("its id does not match its file name")
        return theme

    def _files(self) -> list[Path]:
        try:
            return sorted(p for p in self.directory.iterdir() if p.suffix == ".json" and not p.name.startswith("."))
        except FileNotFoundError:
            return []

    def listing(self) -> dict[str, list[Any]]:
        """``{themes, problems}``: a file that cannot be used is reported, not hidden."""
        themes: list[Theme] = []
        problems: list[dict[str, str]] = []
        try:
            files = self._files()
        except OSError as exc:
            return {"themes": [], "problems": [{"file": self.directory.name, "error": f"cannot read the folder: {exc.strerror}"}]}
        for path in files:
            try:
                if path.stem in RESERVED_IDS:
                    raise ThemeError("a built-in theme has this id")
                themes.append(self._read(path))
            except ThemeError as exc:
                problems.append({"file": path.name, "error": str(exc)})
            except OSError as exc:
                problems.append({"file": path.name, "error": f"cannot read: {exc.strerror}"})
        return {"themes": sorted(themes, key=lambda t: t["name"].casefold()), "problems": problems}

    def get(self, theme_id: str) -> Theme:
        path = self._path(theme_id)
        if not path.is_file() or path.is_symlink():
            raise ThemeError("no such theme", 404, "not_found")
        return self._read(path)

    def delete(self, theme_id: str) -> None:
        """Remove one saved theme. Whatever ``get`` refuses (a link, an invalid file) is left where it is."""
        self.get(theme_id)
        try:
            self._path(theme_id).unlink()
        except FileNotFoundError:  # another delete got there first
            raise ThemeError("no such theme", 404, "not_found") from None

    def save(self, theme: Theme, *, replace: bool = False) -> Theme:
        """Write a validated theme. Without ``replace`` an existing file is never touched."""
        if theme["id"] in RESERVED_IDS:
            raise ThemeError(f"{theme['id']!r} is a built-in theme's id", 409, "reserved")
        path = self._path(theme["id"])
        data = dump_theme(theme)
        if len(data) > MAX_BYTES:
            raise ThemeError(f"larger than {MAX_BYTES // 1024} KB", 413, "too_large")
        self.directory.mkdir(parents=True, exist_ok=True)
        taken = ThemeError(f"a theme called {theme['id']!r} is already saved", 409, "exists")
        exists = os.path.lexists(path)
        if exists and not replace:
            raise taken
        if not exists and len(self._files()) >= MAX_SAVED:
            raise ThemeError(f"{MAX_SAVED} themes are saved already", 409, "full")
        # Written beside the target and moved into place, so a reader never sees half a file.
        handle, temporary = tempfile.mkstemp(dir=self.directory, prefix=".theme-", suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            if replace:
                os.replace(temporary, path)
            else:
                # Unlike replace, link fails if another save took the name since the check above.
                try:
                    os.link(temporary, path)
                except FileExistsError:
                    raise taken from None
        finally:
            Path(temporary).unlink(missing_ok=True)
        return theme

    def save_new(self, theme: Theme) -> Theme:
        """Save without overwriting: a taken or built-in id gets ``-2``, ``-3`` and so on."""
        base = theme["id"]
        for number in range(1, MAX_SAVED + 2):
            suffix = "" if number == 1 else f"-{number}"
            theme_id = base[: MAX_ID - len(suffix)].strip("-") + suffix
            if theme_id not in RESERVED_IDS and not os.path.lexists(self.directory / f"{theme_id}.json"):
                try:
                    return self.save({**theme, "id": theme_id})
                except ThemeError as exc:
                    if exc.reason != "exists":  # taken a moment ago: try the next number
                        raise
        raise ThemeError("too many themes share this id", 409, "exists")


# ---------------------------------------------------------------- routes


def get_store(request: Request) -> ThemeStore:
    """Dependency: the Console's themes folder."""
    configured = os.environ.get("HEARTBEAT_CONSOLE_THEMES_DIR")
    if configured:
        return ThemeStore(Path(configured).expanduser())
    return ThemeStore(request.app.state.settings.lanes_file.parent / "themes")


async def _body(request: Request) -> bytes:
    """The request body, given up on as soon as it passes the size limit."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise ThemeError(f"larger than {MAX_BYTES // 1024} KB", 413, "too_large")
    return bytes(data)


def _refusal(exc: ThemeError | OSError) -> JSONResponse:
    if isinstance(exc, OSError):
        return JSONResponse({"error": f"the themes folder could not be used: {exc.strerror}", "reason": "io"}, status_code=500)
    body: dict[str, Any] = {"error": str(exc), "reason": exc.reason}
    if exc.failures:
        body["failures"] = exc.failures[:20]
    return JSONResponse(body, status_code=exc.status)


router = APIRouter()


@router.get("/api/themes")
def list_themes(store: ThemeStore = Depends(get_store)) -> dict[str, list[Any]]:
    return store.listing()


@router.post("/api/themes")
async def save_theme(request: Request, replace: bool = Query(False), store: ThemeStore = Depends(get_store)) -> JSONResponse:
    """Save a theme under its own id; 409 when taken, unless ``?replace=true``."""
    try:
        theme = parse_theme(await _body(request))
        saved = await run_in_threadpool(store.save, theme, replace=replace)
    except (ThemeError, OSError) as exc:
        return _refusal(exc)
    return JSONResponse({"theme": saved}, status_code=201)


@router.post("/api/themes/import")
async def import_theme(request: Request, store: ThemeStore = Depends(get_store)) -> JSONResponse:
    """Save an uploaded or pasted theme file. Never overwrites: a taken id is numbered."""
    try:
        theme = parse_theme(await _body(request))
        saved = await run_in_threadpool(store.save_new, theme)
    except (ThemeError, OSError) as exc:
        return _refusal(exc)
    return JSONResponse({"theme": saved, "renamed_from": theme["id"] if saved["id"] != theme["id"] else None}, status_code=201)


@router.post("/api/themes/generate")
async def generate(request: Request) -> JSONResponse:
    """``{name, ground, accent}`` -> a theme, not saved (save it with ``/api/themes/import``)."""
    try:
        seeds = _exact_keys(load_json(await _body(request)), "the request", ("name", "ground", "accent"))
        theme = await run_in_threadpool(generate_theme, seeds["name"], seeds["ground"], seeds["accent"])
    except ThemeError as exc:
        return _refusal(exc)
    return JSONResponse({"theme": theme})


@router.delete("/api/themes/{theme_id}")
def delete_theme(theme_id: str, store: ThemeStore = Depends(get_store)) -> JSONResponse:
    try:
        store.delete(theme_id)
    except (ThemeError, OSError) as exc:
        return _refusal(exc)
    return JSONResponse({"deleted": theme_id})


@router.get("/api/themes/{theme_id}/export")
def export_theme(theme_id: str, store: ThemeStore = Depends(get_store)) -> Response:
    try:
        theme = store.get(theme_id)
    except (ThemeError, OSError) as exc:
        return _refusal(exc)
    disposition = f'attachment; filename="{theme["id"]}.heartbeat-theme.json"'
    return Response(dump_theme(theme), media_type="application/json", headers={"content-disposition": disposition})
