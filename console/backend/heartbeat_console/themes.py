"""``/api/themes``: theme files (``heartbeat-theme`` v1): list, save, import, export and generate.

The file format and every check on it are in ``theme_format.py``.

Saved themes live in ``<Console config folder>/themes/<id>.json``: ``HEARTBEAT_CONSOLE_THEMES_DIR``, else
``themes/`` next to the lanes file (by default ``~/.config/heartbeat-console/themes``). The file name is the
theme's id, never anything else the caller says.
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from .theme_format import (
    DEVICE_NAMES, FORMAT, GLOWING, MAX_BYTES, MAX_ID, MODES, STATUS, SURFACES, TOKENS, VERSION, Mode, Theme,
    ThemeError, Tokens, _colour, _exact_keys, _linear, _name, _pairs, _rgb, contrast, load_json, parse_theme,
    valid_id, validate_theme,
)
# Not used here: other code reads these as ``themes.<name>``.
from .theme_format import FIXED_STATUS, _alpha, _over, contrast_failures  # noqa: F401

MAX_SAVED = 100
# The built-in themes' ids (frontend/src/themes).
RESERVED_IDS = frozenset({
    "halo", "classic", "grid-encom", "grid-dillinger", "grid-ares", "neon-rain",
    "titan-cockpit", "code-rain", "chrome-pirate",
})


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

    # The glow is the accent, unless the card's fixed red would be lost in it: then the glow is dimmed.
    def red_shows(glow: str) -> bool:
        tokens["glow"] = glow
        return all(
            contrast(ink, behind) >= needed
            for label, ink_token, _, ink, behind, needed in _pairs(tokens, mode)
            if ink_token == "attention" and label.endswith(GLOWING)
        )

    if not red_shows(tokens["accent"]):
        tokens["glow"] = _solve(_oklch(tokens["accent"])[0], accent_chroma, accent_hue, 1.0 - end, red_shows)
    stronger = _oklch(tokens["accent"])[0] + (0.07 if dark else -0.07)
    tokens["accent-strong"] = _solve(min(1.0, max(0.0, stronger)), accent_chroma, accent_hue, end, readable("accent-strong"))

    text_chroma = min(ground_chroma, 0.03 if dark else 0.06)
    starts = (0.96, 0.8, 0.73, 0.68) if dark else (0.22, 0.38, 0.43, 0.48)
    for token, level, minimum in zip(("fg", "fg-2", "fg-3", "fg-4"), starts, (7.0, 4.5, 4.5, 4.5)):
        tokens[token] = _solve(level, text_chroma, ground_hue, end, readable(token, minimum))

    line = tokens["accent"] if dark else tokens["fg"]
    tokens["line"] = line + "21"
    tokens["line-strong"] = line + "3d"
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
            theme = parse_theme(handle.read(MAX_BYTES + 1), saved=True)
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
