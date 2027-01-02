"""The small expression language of Obsidian Bases filters and formulas (and the Dataview forms), for vault_views.

Its own tokenizer, parser and evaluator: nothing here uses ``eval``, ``exec`` or ``getattr`` on a note's names, so a
note can only do what the tables below list. Semantics follow Obsidian's Bases "syntax" and "functions" pages.

Three outcomes are kept apart, because a view must never look complete when it is not:

* ``Unsupported``: the expression asks for something not drawn here. Found at parse time where possible.
* ``Unknown``: this note's value could not be worked out (unreadable property, wrong type).
* any other value: the answer.

Limits: one ``Budget`` per request (time, values, characters) that every loop spends from, here and in vault_views.
The time is the request's own (its thread's), so views asked for together do not use up each other's; a second, longer
limit by the clock ends a view that mostly waits. Beside it only what a budget cannot stop: source length, tokens and nesting at parse time, the depth of lists, the
size of one string or list (checked before it is built), and the shape and input of a regular expression (Python's
matcher cannot be interrupted).
"""

from __future__ import annotations

import calendar
import math
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterator

MAX_SOURCE = 10_000
MAX_TOKENS = 3_000
MAX_DEPTH = 64
MAX_STRING = 20_000
MAX_LIST = 10_000
MAX_NEST = 8  # lists inside lists; a formula can double a list with each step
MAX_VALUES = 5_000_000  # per request
MAX_CHARS = 50_000_000  # per request
MAX_WAIT_SECONDS = 30.0  # by the clock, from when a view's time starts: its own and what others take meanwhile
MAX_EXPANDED = 500  # what a regular expression's fixed repeats multiply out to
MAX_CHOICES = 1_000  # its bounded repeats and alternatives multiplied together
MAX_STEPS = 50_000_000  # the worst case of one match, estimated from its shape and the text's length
MAX_DURATION = 200  # characters; each part of a duration copies what is left of it
SORT_CHARS = 200  # of a text, what its place in a sort is worked out from


class Unsupported(Exception):
    """A part that is not drawn here; the text names it."""


class Unknown(Exception):
    """This one value cannot be worked out; the text says why."""


class OverBudget(Exception):
    """The request's budget is used up; the text says which part. No row may be judged after this."""


class Budget:
    """What one request may use: time, values and characters. Also collects what the request should be told."""

    def __init__(self) -> None:
        self.values, self.chars = MAX_VALUES, MAX_CHARS
        self.seconds = self.soonest = self.own = self.latest = math.inf
        self.remarks: dict[str, None] = {}

    def start(self, seconds: float) -> None:
        """`seconds` of this thread's own time: the same thread must do the spending."""
        now = time.monotonic()
        self.seconds, self.own = seconds, time.thread_time() + seconds
        self.soonest = now + seconds  # before this the thread cannot have used them, so its time is not read
        self.latest = now + MAX_WAIT_SECONDS

    def spend(self, values: int, chars: int) -> None:
        self.values -= values
        self.chars -= chars
        now = time.monotonic()
        if now > self.soonest and time.thread_time() > self.own:
            raise OverBudget(f"Working this out took longer than {self.seconds:g} s")
        if now > self.latest:
            raise OverBudget(f"Working this out took longer than {MAX_WAIT_SECONDS:g} s, waiting included")
        if self.values < 0 or self.chars < 0:
            raise OverBudget("Working this out made more values or text than one view may")


# held per request, so that no function on the way has to pass it on
_BUDGET: ContextVar[Budget | None] = ContextVar("vault_view_budget", default=None)


@contextmanager
def budgeted() -> Iterator[Budget]:
    budget = Budget()
    held = _BUDGET.set(budget)
    try:
        yield budget
    finally:
        _BUDGET.reset(held)


def spend(values: int = 1, chars: int = 0) -> None:
    budget = _BUDGET.get()
    if budget is not None:
        budget.spend(values, chars)


def start_clock(seconds: float) -> None:
    budget = _BUDGET.get()
    if budget is not None:
        budget.start(seconds)


def remark(text: str) -> None:
    budget = _BUDGET.get()
    if budget is not None:
        budget.remarks[text] = None


# ---------------------------------------------------------------- values


@dataclass(frozen=True)
class Date:
    at: datetime  # local time, no zone
    has_time: bool = True

    def millis(self) -> float:
        try:
            return self.at.timestamp() * 1000
        except (OverflowError, OSError, ValueError) as exc:
            raise Unknown("date out of range") from exc

    def text(self) -> str:
        return self.at.strftime("%Y-%m-%d %H:%M" if self.has_time else "%Y-%m-%d")


@dataclass(frozen=True)
class Link:
    path: str | None  # vault path of the note, None when nothing has that name
    label: str
    target: str = ""


@dataclass(frozen=True)
class Regex:
    pattern: re.Pattern[str]
    every: bool  # the g flag
    unbounded: int
    choices: int
    size: int
    anchored: bool  # only tried at the start of the text


class Unreadable:
    """A property whose text could not be parsed. Using it is ``Unknown``."""

    def __init__(self, name: str) -> None:
        self.name = name

    def fail(self) -> None:
        raise Unknown(f"property {self.name!r} could not be read")


DATE_TEXT = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
NUMBER_TEXT = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


def parse_date(text: str) -> Date | None:
    text = text.strip()
    if not DATE_TEXT.match(text):
        return None
    try:
        found = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if found.tzinfo:
            found = found.astimezone().replace(tzinfo=None)
    except (ValueError, OverflowError, OSError):
        return None
    return Date(found, len(text) > 10)


_UNITS = {
    "y": "y", "year": "y", "years": "y", "M": "M", "month": "M", "months": "M", "w": "w", "week": "w", "weeks": "w",
    "d": "d", "day": "d", "days": "d", "h": "h", "hour": "h", "hours": "h", "m": "m", "minute": "m", "minutes": "m",
    "s": "s", "second": "s", "seconds": "s",
}
_DURATION_PART = re.compile(r"\s*(-?\d{1,9}(?:\.\d{1,9})?)\s*([A-Za-z]+)")
_SECONDS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}


def shift(start: Date, duration: str, sign: int) -> Date:
    """`start` moved by a duration string such as "2 days" or "1M 4h"."""
    at, rest, has_time = start.at, duration.strip(), start.has_time
    if not rest:
        raise Unknown("empty duration")
    if len(rest) > MAX_DURATION:
        raise Unknown("duration too long")
    try:
        while rest:
            match = _DURATION_PART.match(rest)
            unit = _UNITS.get(match[2]) if match else None
            if not match or not unit:
                raise Unknown(f"not a duration: {duration[:40]!r}")
            amount = float(match[1]) * sign
            if unit in ("y", "M"):
                months = at.year * 12 + at.month - 1 + int(amount) * (12 if unit == "y" else 1)
                year, month = divmod(months, 12)
                at = at.replace(year=year, month=month + 1, day=min(at.day, calendar.monthrange(year, month + 1)[1]))
            else:
                at += timedelta(seconds=amount * _SECONDS[unit])
                has_time = has_time or unit in ("h", "m", "s")
            rest = rest[match.end():].strip()
    except (OverflowError, ValueError) as exc:
        raise Unknown("date out of range") from exc
    return Date(at, has_time)


_MOMENT = re.compile(r"\[[^\]]*\]|YYYY|YY|MMMM|MMM|MM|M|DD|D|dddd|ddd|dd|d|HH|H|hh|h|mm|m|ss|s|SSS|WW|W|GGGG|A|a|[A-Za-z]|.", re.S)
_LUXON = re.compile(r"'[^']*'|yyyy|yy|MMMM|MMM|MM|M|dd|d|cccc|ccc|EEEE|EEE|HH|H|hh|h|mm|m|ss|s|a|[A-Za-z]|.", re.S)


def format_date(value: Date, pattern: str, luxon: bool = False) -> str:
    """Moment.js format strings (Bases) or Luxon ones (Dataview); an unknown letter is Unsupported."""
    at = value.at
    week = at.isocalendar()
    common = {
        "MMMM": at.strftime("%B"), "MMM": at.strftime("%b"), "MM": f"{at.month:02}", "M": str(at.month),
        "HH": f"{at.hour:02}", "H": str(at.hour), "hh": f"{(at.hour % 12) or 12:02}", "h": str((at.hour % 12) or 12),
        "mm": f"{at.minute:02}", "m": str(at.minute), "ss": f"{at.second:02}", "s": str(at.second),
        "a": "am" if at.hour < 12 else "pm",
    }
    if luxon:
        table = common | {
            "yyyy": f"{at.year:04}", "yy": f"{at.year % 100:02}", "dd": f"{at.day:02}", "d": str(at.day),
            "cccc": at.strftime("%A"), "ccc": at.strftime("%a"), "EEEE": at.strftime("%A"), "EEE": at.strftime("%a"),
            "a": "AM" if at.hour < 12 else "PM",
        }
    else:
        table = common | {
            "YYYY": f"{at.year:04}", "YY": f"{at.year % 100:02}", "DD": f"{at.day:02}", "D": str(at.day),
            "dddd": at.strftime("%A"), "ddd": at.strftime("%a"), "dd": at.strftime("%a")[:2],
            "d": str(at.isoweekday() % 7), "SSS": f"{at.microsecond // 1000:03}",
            "WW": f"{week.week:02}", "W": str(week.week), "GGGG": f"{week.year:04}", "A": "AM" if at.hour < 12 else "PM",
        }
    out = []
    for token in (_LUXON if luxon else _MOMENT).findall(pattern[:200]):
        if token in table:
            out.append(table[token])
        elif token[:1] == ("'" if luxon else "["):
            out.append(token[1:-1])
        elif token.isascii() and token.isalpha():
            raise Unsupported(f"date format token {token!r}")
        else:
            out.append(token)
    return "".join(out)


# ---------------------------------------------------------------- regular expressions


# as Python reads it: any number of ASCII digits. A shorter limit would take a long repeat for plain text
_BRACE = re.compile(r"\{([0-9]*)(,([0-9]*))?\}")
_GROUP_KINDS = (":", "=", "!", ">", "<=", "<!", "P<")  # what may follow "(?": no flags, comments or back-references


def _check_regex(source: str) -> tuple[int, int, int, bool]:
    """Refuses shapes that can take very long; returns (unbounded repeats, choices, size, one alternative at top).

    Python's matcher cannot be interrupted, so the shape has to be safe before it runs: no repeated group that holds
    a repeat or an alternative, no back-references, few unbounded repeats, and small products of both the bounded
    choices (``a{0,10}a{0,10}``, ``(a|a)(a|a)``) and the fixed repeats (``((){100}){100}``)."""
    if len(source) > 200:
        raise Unsupported("a regular expression longer than 200 characters")
    varies = [False]  # per open group: does it hold something that varies in length?
    sizes = [0]  # per open group: what it holds, with fixed repeats multiplied out
    alternatives = [1]
    last = 0  # the size of the atom just read, which is what a repeat multiplies
    closed: bool | None = None  # the group just closed, when the next character may repeat it
    unbounded, choices = 0, 1
    i, in_class = 0, False
    while i < len(source):
        char = source[i]
        if char == "\\":
            if source[i + 1:i + 2].isdigit():
                raise Unsupported("a regular expression with a back-reference")
            if not in_class:
                sizes[-1] += 1
                last = 1
            i, closed = i + 2, None
            continue
        if in_class:
            in_class = char != "]"
        elif char == "[":
            in_class, closed, last = True, None, 1
            sizes[-1] += 1
            if source[i + 1:i + 2] == "^":
                i += 1
            if source[i + 1:i + 2] == "]":  # a "]" that comes first is one of the class's characters
                i += 1
        elif char == "(":
            varies.append(False)
            sizes.append(0)
            alternatives.append(1)
            closed, last = None, 0
            if source[i + 1:i + 2] == "?":
                if not source.startswith(_GROUP_KINDS, i + 2):
                    raise Unsupported("a regular expression with inline flags, comments or a back-reference")
                i += 1
        elif char == ")":
            if len(varies) == 1:
                raise Unsupported("an unreadable regular expression")
            closed = varies.pop()
            varies[-1] = varies[-1] or closed
            last = sizes.pop() + 1  # an empty group still costs a step
            sizes[-1] += last
            choices *= alternatives.pop()
        elif char == "|":
            varies[-1], closed, last = True, None, 0
            alternatives[-1] += 1
        elif char in "*+?{":
            brace = _BRACE.match(source, i) if char == "{" else None
            if char == "{" and not (brace and (brace[1] or brace[2])):  # a plain "{"
                sizes[-1] += 1
                closed, last = None, 1
            else:
                if brace:  # "{,n}" starts at 0
                    low = int(brace[1] or 0)
                    high = low if not brace[2] else int(brace[3]) if brace[3] else None
                    i += len(brace[0]) - 1
                else:
                    low, high = int(char == "+"), 1 if char == "?" else None
                if closed and (high is None or high > 1):
                    raise Unsupported("a regular expression that repeats a repeating group")
                if low > 100 or (high or 0) > 100:
                    raise Unsupported("a regular expression with a very large repeat")
                if low != high:
                    varies[-1] = True
                    if high is None or high - low > 10:
                        unbounded += 1
                    else:
                        choices *= high - low + 1
                times = max(low if high is None else high, 1)
                sizes[-1] += last * (times - 1)
                last *= times
                if source[i + 1:i + 2] in ("?", "+"):  # lazy or possessive mark
                    i += 1
                closed = None
        else:
            sizes[-1] += 1
            closed, last = None, 1
        if sizes[-1] > MAX_EXPANDED:
            raise Unsupported("a regular expression with repeats that multiply out too far")
        if choices > MAX_CHOICES:
            raise Unsupported("a regular expression with too many repeats")
        i += 1
    choices *= alternatives[0]
    if unbounded > 3 or choices > MAX_CHOICES:
        raise Unsupported("a regular expression with too many repeats")
    return unbounded, choices, sum(sizes), alternatives[0] == 1


def make_regex(source: str, flags: str = "") -> Regex:
    unbounded, choices, size, one_branch = _check_regex(source)
    bits = 0
    for flag in flags:
        if flag not in "gimsu":
            raise Unsupported(f"regular expression flag {flag!r}")
        bits |= {"i": re.I, "m": re.M, "s": re.S}.get(flag, 0)
    try:
        compiled = re.compile(source, bits)
    except (re.error, OverflowError, RecursionError) as exc:
        raise Unsupported(f"regular expression /{source[:40]}/") from exc
    anchored = one_branch and source.startswith("^") and "m" not in flags
    return Regex(compiled, "g" in flags, unbounded, choices, size, anchored)


def _fits(regex: Regex, text: str) -> None:
    length = len(text)
    if length <= (100 if regex.unbounded > 2 else 1000):
        starts = 1 if regex.anchored else length + 1
        work = starts * max(length, 1) ** regex.unbounded * regex.choices * max(1, min(regex.size, length + 1))
        if work <= MAX_STEPS:
            spend(1, length)
            return
    raise Unknown("text too long for this regular expression")


def regex_replace(regex: Regex, text: str, replacement: str) -> str:
    _fits(regex, text)
    made = 0  # checked per match: every match can repeat a long group many times

    def expand(match: re.Match[str]) -> str:  # $1, $2 and $$ as JavaScript writes them
        def part(ref: re.Match[str]) -> str:
            if ref[1] == "$":
                return "$"
            number = int(ref[1])
            return (match[number] or "") if number <= len(match.groups()) else ref[0]

        nonlocal made
        out = re.sub(r"\$(\$|\d{1,2})", part, replacement)
        made += len(out)
        if made > MAX_STRING:
            raise Unknown("text grew too long")
        spend(1, len(out))
        return out

    return regex.pattern.sub(expand, text, count=0 if regex.every else 1)


# ---------------------------------------------------------------- parsing

_TOKEN = re.compile(
    r"""(?P<space>\s+)|(?P<number>\d+(?:\.\d+)?)|(?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')"""
    r"""|(?P<name>[^\W\d]\w*)|(?P<op>=>|==|!=|<=|>=|&&|\|\||[-+*/%<>!()\[\],.=])""",
    re.S,
)
_REGEX_LITERAL = re.compile(r"/((?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+)/([a-z]*)")


def tokenize(source: str) -> list[tuple[str, str]]:
    if len(source) > MAX_SOURCE:
        raise Unsupported("an expression this long")
    tokens: list[tuple[str, str]] = []
    at = 0
    while at < len(source):
        # a slash starts a regular expression where a value is expected, else it divides
        value_before = bool(tokens) and (tokens[-1][0] != "op" or tokens[-1][1] in (")", "]"))
        if source[at] == "/" and not value_before:
            match = _REGEX_LITERAL.match(source, at)
            if match:
                tokens.append(("regex", match[0]))
                at = match.end()
                continue
        match = _TOKEN.match(source, at)
        if not match:
            raise Unsupported(f"the character {source[at]!r} in an expression")
        if match.lastgroup != "space":
            tokens.append((match.lastgroup, match[0]))
        at = match.end()
        if len(tokens) > MAX_TOKENS:
            raise Unsupported("an expression this long")
    return tokens


_DATE_WORDS = frozenset((
    "tomorrow", "yesterday", "sow", "eow", "som", "eom", "soy", "eoy", "start-of-week", "end-of-week",
    "start-of-month", "end-of-month", "start-of-year", "end-of-year",
))


def _bare_dates(tokens: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Dataview writes date(2027-01-04) without quotes, which read as a sum is a number. A date word other than
    today and now is refused: read as a property name it is "no value"."""
    out: list[tuple[str, str]] = []
    at = 0
    while at < len(tokens):
        out.append(tokens[at])
        at += 1
        if [t[1] for t in out[-2:]] != ["date", "("] or at >= len(tokens):
            continue
        end = next((i for i in range(at, len(tokens)) if tokens[i][1] == ")"), at)
        inner = tokens[at:end]
        text = "".join(t[1] for t in inner)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            out.append(("string", f'"{text}"'))
            at = end
        elif inner and (inner[0][0] == "number" or text.lower() in _DATE_WORDS):
            raise Unsupported(f"date({text[:20]})")
    return out


def _unquote(text: str, dataview: bool = False) -> str:
    if dataview:  # Dataview keeps other backslashes, so "\d" stays a regular expression's digit
        return re.sub(r"""\\(["'\\])""", r"\1", text[1:-1])
    escapes = {"n": "\n", "t": "\t", "r": "\r"}
    return re.sub(r"\\(.)", lambda m: escapes.get(m[1], m[1]), text[1:-1], flags=re.S)


_BINARY = (("||",), ("&&",), ("==", "!="), ("<", "<=", ">", ">="), ("+", "-"), ("*", "/", "%"))


class _Parser:
    def __init__(self, source: str, dataview: bool) -> None:
        self.tokens = _bare_dates(tokenize(source)) if dataview else tokenize(source)
        self.at = 0
        self.depth = 0
        self.dataview = dataview

    def peek(self, offset: int = 0) -> tuple[str, str]:
        index = self.at + offset
        return self.tokens[index] if index < len(self.tokens) else ("end", "")

    def op(self) -> str:
        kind, text = self.peek()
        if self.dataview:
            if kind == "name" and text.lower() in ("and", "or"):
                return "&&" if text.lower() == "and" else "||"
            if text == "=":
                return "=="
        return text if kind == "op" else ""

    def take(self, expected: str) -> None:
        if self.peek() != ("op", expected):
            raise Unsupported(f"an expression missing {expected!r}")
        self.at += 1

    def expression(self, level: int = 0) -> tuple:
        if level == len(_BINARY):
            return self.unary()
        node = self.expression(level + 1)
        while self.op() in _BINARY[level]:
            op = self.op()
            self.at += 1
            node = ("bin", op, node, self.expression(level + 1))
        return node

    def nested(self) -> tuple:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Unsupported("an expression nested this deeply")
        node = self.expression()
        self.depth -= 1
        return node

    def arguments(self, close: str) -> list[tuple]:
        found: list[tuple] = []
        while self.peek() != ("op", close):
            found.append(self.nested())
            if self.peek() != ("op", close):
                self.take(",")
        self.at += 1
        return found

    def lambda_ahead(self) -> str | None:
        """Dataview's ``(x) => …``: the parameter's name."""
        if (self.peek() == ("op", "(") and self.peek(1)[0] == "name" and self.peek(2) == ("op", ")")
                and self.peek(3) == ("op", "=>")):
            return self.peek(1)[1]
        return None

    def unary(self) -> tuple:
        if self.op() in ("!", "-"):
            op = self.op()
            self.at += 1
            self.depth += 1
            if self.depth > MAX_DEPTH:
                raise Unsupported("an expression nested this deeply")
            node = ("un", op, self.unary())
            self.depth -= 1
            return node
        node = self.primary()
        while self.peek()[0] == "op" and self.peek()[1] in (".", "["):
            if self.peek()[1] == "[":
                self.at += 1
                node = ("index", node, self.nested())
                self.take("]")
                continue
            self.at += 1
            kind, name = self.peek()
            if kind != "name":
                raise Unsupported("an expression with a '.' and no name")
            self.at += 1
            if self.peek() == ("op", "("):
                self.at += 1
                node = ("method", node, name, self.arguments(")"))
            else:
                node = ("member", node, name)
        return node

    def primary(self) -> tuple:
        param = self.lambda_ahead() if self.dataview else None
        if param:
            self.at += 4
            return ("lambda", param, self.nested())
        kind, text = self.peek()
        self.at += 1
        if kind == "number":
            return ("lit", float(text) if "." in text else int(text))
        if kind == "string":
            return ("lit", _unquote(text, self.dataview))
        if kind == "regex":
            body, flags = text[1:].rsplit("/", 1)
            return ("lit", make_regex(body, flags))
        if kind == "name":
            if text in ("true", "false", "null"):
                return ("lit", {"true": True, "false": False, "null": None}[text])
            if self.peek() == ("op", "("):
                self.at += 1
                return ("call", text, self.arguments(")"))
            return ("name", text)
        if text == "(":
            node = self.nested()
            self.take(")")
            return node
        if text == "[":
            if self.dataview and self.peek() == ("op", "["):
                raise Unsupported("a [[link]] inside an expression")  # read as a list it would match nothing
            return ("list", self.arguments("]"))
        raise Unsupported("an unreadable expression")


def parse(source: str, dataview: bool = False) -> tuple:
    parser = _Parser(source, dataview)
    try:
        node = parser.expression()
    except RecursionError as exc:
        raise Unsupported("an expression nested this deeply") from exc
    if parser.at != len(parser.tokens):
        raise Unsupported(f"{parser.peek()[1]!r} in an expression")
    _check_names(node, dataview)
    return node


def _check_names(root: tuple, dataview: bool) -> None:
    """Every function and method must be one that is drawn, checked before any note is read."""
    functions = DATAVIEW_FUNCTIONS if dataview else GLOBAL_FUNCTIONS
    stack: list[Any] = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        if not isinstance(node, tuple):
            continue
        if node[0] == "call" and node[1] not in functions:
            raise Unsupported(f"the function {node[1]}()")
        if node[0] == "method" and (dataview or node[2] not in METHODS):
            raise Unsupported(f"the function .{node[2]}()")
        if node[0] != "lit":
            stack.extend(node[1:])


def references(root: tuple, namespace: str) -> set[str]:
    """The ``<namespace>.x`` names an expression uses."""
    found: set[str] = set()
    stack: list[Any] = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, tuple):
            if node[0] == "member" and node[1] == ("name", namespace):
                found.add(node[2])
            if node[0] != "lit":
                stack.extend(node[1:])
    return found


# ---------------------------------------------------------------- evaluating

GLOBAL_FUNCTIONS = frozenset(("if", "date", "today", "now", "number", "min", "max", "list", "file", "link"))
DATAVIEW_FUNCTIONS = frozenset((
    "link", "regexreplace", "length", "filter", "map", "dateformat", "date", "startswith", "endswith", "contains",
    "lower", "upper", "default", "round",
))
METHODS = frozenset((
    "isEmpty", "isTruthy", "isType", "toString", "contains", "containsAll", "containsAny", "startsWith", "endsWith",
    "lower", "title", "trim", "slice", "split", "replace", "reverse", "abs", "ceil", "floor", "round", "toFixed",
    "filter", "map", "reduce", "flat", "join", "sort", "unique", "format", "date", "time", "asLink", "asFile",
    "hasLink", "hasTag", "hasProperty", "inFolder",
))


def truthy(value: Any) -> bool:
    if isinstance(value, Unreadable):
        value.fail()
    return bool(value) if isinstance(value, (bool, int, float, str, list, dict, type(None))) else True


def as_number(value: Any) -> float | int | None:
    if isinstance(value, Unreadable):
        value.fail()
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, Date):
        return value.millis()
    if isinstance(value, str) and NUMBER_TEXT.match(value.strip()):
        return float(value) if "." in value else int(value)
    raise Unknown(f"not a number: {value[:40]!r}" if isinstance(value, str) else "not a number")


def _join(separator: str, items: list, depth: int = 0) -> str:
    """The items as text, joined; the size is checked as it grows, not after."""
    if depth >= MAX_NEST:
        raise Unknown("lists nested too deeply")
    parts: list[str] = []
    size = -len(separator)
    for item in items:
        spend()
        part = text_of(item, depth + 1)
        size += len(separator) + len(part)
        if size > MAX_STRING:
            raise Unknown("text grew too long")
        parts.append(part)
    return separator.join(parts)


def text_of(value: Any, depth: int = 0) -> str:
    if isinstance(value, Unreadable):
        value.fail()
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    if isinstance(value, Date):
        return value.text()
    if isinstance(value, Link):
        return value.label
    if isinstance(value, list):
        return _join(", ", value, depth)
    text = str(value)
    spend(1, len(text))
    return text


def _cap(value: str) -> str:
    if len(value) > MAX_STRING:
        raise Unknown("text grew too long")
    return value


def _cap_list(value: list) -> list:
    if len(value) > MAX_LIST:
        raise Unknown("list grew too long")
    return value


class Context:
    """What one row's expressions can see. The vault side (`resolve`, `file_of`) is supplied by vault_views."""

    def __init__(
        self, *, note: Any, properties: dict[str, Any], formulas: dict[str, tuple] | None = None, this: Any = None,
        resolve: Callable[[str], Link] | None = None, file_of: Callable[[Any], Any] | None = None,
        now: datetime | None = None, dataview: bool = False,
    ) -> None:
        self.note, self.properties, self.this = note, properties, this
        self.formulas = formulas or {}
        self.resolve = resolve or (lambda target: Link(None, target, target))
        self.file_of = file_of or (lambda value: None)
        self.now = now or datetime.now()
        self.dataview = dataview
        self.cache: dict[str, Any] = {}
        self.running: set[str] = set()
        self.locals: dict[str, Any] = {}

    def formula(self, name: str) -> Any:
        if name in self.cache:
            return self.cache[name]
        if name not in self.formulas:
            return None
        if name in self.running:
            raise Unsupported(f"formula {name!r} refers to itself")
        self.running.add(name)
        held, self.locals = self.locals, {}  # a formula never sees the caller's value/acc
        try:
            self.cache[name] = value = evaluate(self.formulas[name], self)
        finally:
            self.locals = held
            self.running.discard(name)
        return value


class Namespace:
    def __init__(self, kind: str) -> None:
        self.kind = kind


class This:
    def __init__(self, file: Any) -> None:
        self.file = file


def evaluate(node: tuple, ctx: Context) -> Any:
    value = _evaluate(node, ctx)
    # every loop over a note's values comes through here, so each result is paid for once
    if isinstance(value, str):
        spend(1, len(value))
    else:
        spend(1 + len(value) if isinstance(value, list) else 1)
    return value


def _evaluate(node: tuple, ctx: Context) -> Any:
    kind = node[0]
    if kind == "lit":
        return node[1]
    if kind == "name":
        return _name(node[1], ctx)
    if kind == "list":
        return [evaluate(item, ctx) for item in node[1]]
    if kind == "member":
        return _member(evaluate(node[1], ctx), node[2], ctx)
    if kind == "index":
        target, index = evaluate(node[1], ctx), evaluate(node[2], ctx)
        if isinstance(target, (list, str)):
            position = as_number(index)
            return target[int(position)] if position is not None and 0 <= position < len(target) else None
        return _member(target, text_of(index), ctx)
    if kind == "un":
        value = evaluate(node[2], ctx)
        if node[1] == "!":  # in Bases, "not" of nothing is nothing, so neither x nor !x matches
            return None if value is None and not ctx.dataview else not truthy(value)
        number = as_number(value)
        return None if number is None else -number
    if kind == "bin":
        return _binary(node[1], node[2], node[3], ctx)
    if kind == "call":
        return (_dataview_call if ctx.dataview else _call)(node[1], node[2], ctx)
    if kind == "method":
        return _method(evaluate(node[1], ctx), node[2], node[3], ctx)
    if kind == "broken":  # a formula that did not parse; it only matters when something uses it
        raise Unsupported(node[1])
    raise Unsupported("a lambda outside filter() or map()")


def prop(properties: Any, name: str, dataview: bool = False) -> Any:
    """A note's property. Bases finds it whatever its case; Dataview finds Status as status, not status as Status."""
    found = properties.get(name)
    if found is not None or name in properties:
        return found
    want = name if dataview else name.lower()
    spend(len(properties))
    # the length first: a very long key is not lowered for every name asked for
    return next((properties[k] for k in properties
                 if isinstance(k, str) and len(k) == len(want) and k.lower() == want), None)


def _name(name: str, ctx: Context) -> Any:
    if name in ctx.locals:
        return ctx.locals[name]
    if name == "file":
        return ctx.note
    if name == "formula":
        return Namespace("formula")
    if name == "note":
        return Namespace("note")
    if name == "this":
        return This(ctx.this)
    return prop(ctx.properties, name, ctx.dataview)


def _member(target: Any, name: str, ctx: Context) -> Any:
    if isinstance(target, Unreadable):
        target.fail()
    if target is None:
        return None
    if isinstance(target, Namespace):
        return ctx.formula(name) if target.kind == "formula" else prop(ctx.properties, name, ctx.dataview)
    if isinstance(target, This):
        if name == "file":
            return target.file
        raise Unsupported(f"this.{name}")
    if isinstance(target, dict):
        return target.get(name)
    if name == "length" and isinstance(target, (str, list)):
        return len(target)
    if isinstance(target, Date):
        if name in ("year", "month", "day", "hour", "minute", "second"):
            return getattr(target.at, name)  # `name` is one of the literals above
        if name == "millisecond":
            return target.at.microsecond // 1000
    if hasattr(target, "file_field"):  # a vault note; it lists its own fields
        return target.file_field(name, ctx)
    if isinstance(target, Link):
        found = ctx.file_of(target)
        if found is not None:
            return found.file_field(name, ctx)
        return None
    raise Unsupported(f".{name} on this kind of value")


def equal(a: Any, b: Any, ctx: Context | None = None, depth: int = 0) -> bool:
    spend(1, len(a) if isinstance(a, str) else 0)
    for value in (a, b):
        if isinstance(value, Unreadable):
            value.fail()
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, Link) or isinstance(b, Link) or hasattr(a, "file_field") or hasattr(b, "file_field"):
        return _identity(a, ctx) == _identity(b, ctx)
    if isinstance(a, Date) or isinstance(b, Date):
        left, right = _as_date(a), _as_date(b)
        return left is not None and right is not None and left.at == right.at
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        try:
            return as_number(a) == as_number(b)
        except Unknown:
            return False
    if isinstance(a, list) and isinstance(b, list):
        if depth >= MAX_NEST:
            raise Unknown("lists nested too deeply")
        return len(a) == len(b) and all(equal(x, y, ctx, depth + 1) for x, y in zip(a, b))
    return a == b


def _identity(value: Any, ctx: Context | None) -> str:
    if hasattr(value, "file_field"):
        return value.path.lower()
    if isinstance(value, Link):
        return (value.path or value.target or value.label).lower()
    if ctx is not None and isinstance(value, str):
        link = ctx.resolve(value)
        return (link.path or value).lower()
    return text_of(value).lower()


def _as_date(value: Any) -> Date | None:
    if isinstance(value, Date):
        return value
    return parse_date(value) if isinstance(value, str) else None


def _compare(op: str, a: Any, b: Any, dataview: bool = False) -> bool:
    for value in (a, b):
        if isinstance(value, Unreadable):
            value.fail()
    if dataview and (a is None or b is None):  # Dataview ranks "no value" below every value
        x, y = a is not None, b is not None
        return {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]
    if a is None or b is None or a == "" or b == "" or a == [] or b == []:
        return False
    if isinstance(a, Date) or isinstance(b, Date):
        left, right = _as_date(a), _as_date(b)
        if left is None or right is None:
            raise Unknown("compared a date with something that is not one")
        x, y = left.at, right.at
    elif isinstance(a, str) and isinstance(b, str):
        x, y = a, b
    else:
        x, y = as_number(a), as_number(b)
    return {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]


def _binary(op: str, left: tuple, right: tuple, ctx: Context) -> Any:
    if op == "&&":
        return truthy(evaluate(left, ctx)) and truthy(evaluate(right, ctx))
    if op == "||":
        return truthy(evaluate(left, ctx)) or truthy(evaluate(right, ctx))
    a, b = evaluate(left, ctx), evaluate(right, ctx)
    if op == "==":
        return equal(a, b, ctx)
    if op == "!=":
        return not equal(a, b, ctx)
    if op in ("<", "<=", ">", ">="):
        return _compare(op, a, b, ctx.dataview)
    for value in (a, b):
        if isinstance(value, Unreadable):
            value.fail()
    if op in ("+", "-"):
        if isinstance(a, Date) and isinstance(b, str):
            return shift(a, b, 1 if op == "+" else -1)
        if isinstance(a, Date) and isinstance(b, Date) and op == "-":
            return a.millis() - b.millis()
        if isinstance(a, Date) and isinstance(b, (int, float)):
            return shift(a, f"{(b if op == '+' else -b) / 1000:.0f}s", 1)
        # a property holding a date is text until something treats it as one
        if op == "-" and isinstance(a, str) and isinstance(b, Date) and parse_date(a):
            return parse_date(a).millis() - b.millis()
        if op == "+" and (isinstance(a, str) or isinstance(b, str)):
            return _cap(text_of(a) + text_of(b))
        if op == "+" and isinstance(a, list) and isinstance(b, list):
            if len(a) + len(b) > MAX_LIST:
                raise Unknown("list grew too long")
            return a + b
    x, y = as_number(a), as_number(b)
    if x is None or y is None:
        return None
    try:
        if op == "+":
            result = x + y
        elif op == "-":
            result = x - y
        elif op == "*":
            result = x * y
        elif y == 0:
            raise Unknown("divided by zero")  # "nothing" would rank below every value and pass "< 0.5"
        else:
            result = x / y if op == "/" else math.fmod(x, y)
    except (OverflowError, ValueError) as exc:
        raise Unknown("number out of range") from exc
    if abs(result) > 1e18:
        raise Unknown("number out of range")
    return result


def _arity(name: str, args: list, low: int, high: int | None = None) -> None:
    if not low <= len(args) <= (low if high is None else high):
        raise Unsupported(f"{name}() with {len(args)} arguments")


def _call(name: str, args: list[tuple], ctx: Context) -> Any:
    if name == "if":
        _arity("if", args, 2, 3)
        if truthy(evaluate(args[0], ctx)):
            return evaluate(args[1], ctx)
        return evaluate(args[2], ctx) if len(args) == 3 else None
    values = [evaluate(arg, ctx) for arg in args]
    for value in values:
        if isinstance(value, Unreadable):
            value.fail()
    if name in ("today", "now"):
        _arity(name, args, 0)
        if name == "now":
            return Date(ctx.now)
        return Date(ctx.now.replace(hour=0, minute=0, second=0, microsecond=0), False)
    if name in ("min", "max"):
        numbers = [n for n in (as_number(v) for v in values) if n is not None]
        return (min if name == "min" else max)(numbers) if numbers else None
    _arity(name, args, 1, 2 if name == "link" else 1)
    value = values[0]
    if name == "number":
        return as_number(value)
    if name == "list":
        return value if isinstance(value, list) else [] if value is None else [value]
    if name == "date":
        if value is None or value == "" or value == []:
            return None
        found = _as_date(value)
        if found is None:
            raise Unknown(f"not a date: {text_of(value)[:40]!r}")
        return found
    if name == "file":
        return ctx.file_of(value)
    link = _to_link(value, ctx)
    return Link(link.path, text_of(values[1]), link.target) if len(values) == 2 else link


def _to_link(value: Any, ctx: Context) -> Link:
    if isinstance(value, Link):
        return value
    if hasattr(value, "file_field"):
        return Link(value.path, value.basename, value.path)
    text = text_of(value)
    if text.startswith("[[") and text.endswith("]]"):
        target, _, alias = text[2:-2].partition("|")
        link = ctx.resolve(target)
        return Link(link.path, alias or link.label, link.target)
    return ctx.resolve(text)


def _each(items: list, body: tuple, ctx: Context, extra: dict[str, Any] | None = None, param: str = "value"):
    """(item, result) for each item, with `value`/`index` (or a lambda's own name) set."""
    held = ctx.locals
    try:
        for index, item in enumerate(items):
            ctx.locals = {**held, param: item, "index": index, **(extra or {})}
            yield item, evaluate(body, ctx)
    finally:
        ctx.locals = held


def _method(target: Any, name: str, args: list[tuple], ctx: Context) -> Any:
    if isinstance(target, Unreadable):
        target.fail()
    if hasattr(target, "file_field") and name in ("asLink", "hasLink", "hasTag", "hasProperty", "inFolder"):
        return target.file_method(name, [evaluate(arg, ctx) for arg in args], ctx)
    if name in ("filter", "map", "reduce"):
        items = target if isinstance(target, list) else [] if target is None else None
        if items is None:
            raise Unknown(f".{name}() needs a list")
        _arity(name, args, 2 if name == "reduce" else 1)
        if name == "reduce":
            held, total = ctx.locals, evaluate(args[1], ctx)
            try:
                for index, item in enumerate(items):
                    ctx.locals = {**held, "value": item, "index": index, "acc": total}
                    total = evaluate(args[0], ctx)
            finally:
                ctx.locals = held
            return total
        if name == "filter":
            return [item for item, keep in _each(items, args[0], ctx) if truthy(keep)]
        return [result for _, result in _each(items, args[0], ctx)]
    values = [evaluate(arg, ctx) for arg in args]
    for value in values:
        if isinstance(value, Unreadable):
            value.fail()
    if name == "isEmpty":
        return target is None or (isinstance(target, (str, list, dict)) and not target)
    if name == "isTruthy":
        return truthy(target)
    if name == "toString":
        return text_of(target)
    if name == "isType":
        _arity(name, args, 1)
        kinds = {"null": type(None), "boolean": bool, "number": (int, float), "string": str, "list": list,
                 "object": dict, "date": Date, "link": Link}
        if values[0] not in kinds:
            raise Unsupported(f"isType({text_of(values[0])!r})")
        if values[0] == "number" and isinstance(target, bool):
            return False
        return isinstance(target, kinds[values[0]])
    if name in ("contains", "containsAll", "containsAny"):
        if not values:
            raise Unsupported(f"{name}() with no arguments")
        if isinstance(target, list):
            found = [any(equal(item, value, ctx) for item in target) for value in values]
        else:
            haystack = text_of(target)
            spend(len(values), len(haystack) * len(values))
            found = [target is not None and text_of(value) in haystack for value in values]
        return all(found) if name == "containsAll" else any(found)
    if name in ("startsWith", "endsWith"):
        _arity(name, args, 1)
        if target is None:
            return False
        text, part = text_of(target), text_of(values[0])
        return text.startswith(part) if name == "startsWith" else text.endswith(part)
    if target is None:
        return None
    if name == "asFile":
        return ctx.file_of(target)
    if name in ("format", "date", "time"):
        when = _as_date(target)
        if when is None:
            raise Unknown(f".{name}() needs a date")
        if name == "date":
            return Date(when.at.replace(hour=0, minute=0, second=0, microsecond=0), False)
        if name == "time":
            return when.at.strftime("%H:%M:%S")
        _arity(name, args, 1)
        return format_date(when, text_of(values[0]))
    if name in ("abs", "ceil", "floor", "round", "toFixed"):
        number = as_number(target)
        if number is None:
            return None
        digits = int(as_number(values[0]) or 0) if values else 0
        if not 0 <= digits <= 20:
            raise Unknown("too many decimal places")
        if name == "abs":
            return abs(number)
        if name == "ceil":
            return math.ceil(number)
        if name == "floor":
            return math.floor(number)
        if name == "toFixed":
            return f"{number:.{digits}f}"
        scale = 10**digits
        result = math.floor(number * scale + 0.5) / scale  # halves go up, as in JavaScript
        return int(result) if not digits else result
    if name in ("slice", "reverse") and isinstance(target, (str, list)):
        if name == "reverse":
            return target[::-1]
        _arity(name, args, 1, 2)
        bounds = [int(as_number(v) or 0) for v in values]
        return target[slice(*bounds)] if len(bounds) == 2 else target[bounds[0]:]
    if isinstance(target, list):
        if name == "join":
            return _join(text_of(values[0]) if values else ",", target)
        if name == "flat":
            if sum(len(item) if isinstance(item, list) else 1 for item in target) > MAX_LIST:
                raise Unknown("list grew too long")
            return [x for item in target for x in (item if isinstance(item, list) else [item])]
        if name == "sort":
            return sorted(target, key=sort_key)
        if name == "unique":
            found: list = []
            for item in target:
                if not any(equal(item, other, ctx) for other in found):
                    found.append(item)
            return found
    if not isinstance(target, str):
        raise Unsupported(f".{name}() on this kind of value")
    if name == "lower":
        return target.lower()
    if name == "title":
        return target.title()
    if name == "trim":
        return target.strip()
    if name == "split":
        _arity(name, args, 1, 2)
        separator = values[0]
        spend(1, len(target))
        if isinstance(separator, Regex):
            _fits(separator, target)
            parts = separator.pattern.split(target)
        else:
            parts = target.split(text_of(separator)) if text_of(separator) else list(target)
        parts = _cap_list(parts)
        return parts[:int(as_number(values[1]) or 0)] if len(values) == 2 else parts
    if name == "replace":
        _arity(name, args, 2)
        replacement = text_of(values[1])
        if isinstance(values[0], Regex):
            if len(replacement) > 100:
                raise Unknown("replacement too long")
            return _cap(regex_replace(values[0], target, replacement))
        old = text_of(values[0])
        if old and len(target) + target.count(old) * len(replacement) > MAX_STRING:
            raise Unknown("text grew too long")
        return target.replace(old, replacement) if old else target
    raise Unsupported(f".{name}() on this kind of value")


def _dataview_date(name: str, value: Any) -> Date | None:
    """The date `value` holds, or None when it is empty. Anything else is ``Unknown``: Dataview may well read it, so
    it is not "no value", which would pass "due < date(today)"."""
    found = _as_date(value)
    empty = value in (None, []) or isinstance(value, str) and not value.strip()
    if found is None and not empty:
        raise Unknown(f"{name}() was given a value that is not read as a date here")
    return found


def _dataview_call(name: str, args: list[tuple], ctx: Context) -> Any:
    if name == "date" and len(args) == 1 and args[0][0] == "name" and args[0][1] in ("today", "now"):
        return _call(args[0][1], [], ctx)
    if name in ("filter", "map"):
        _arity(name, args, 2)
        items = evaluate(args[0], ctx)
        if args[1][0] != "lambda":
            raise Unsupported(f"{name}() without a (x) => … function")
        if isinstance(items, Unreadable):
            items.fail()  # wrapped in a list it would count as one item
        items = items if isinstance(items, list) else [] if items is None else [items]
        pairs = _each(items, args[1][2], ctx, param=args[1][1])
        return [item for item, keep in pairs if truthy(keep)] if name == "filter" else [r for _, r in pairs]
    values = [evaluate(arg, ctx) for arg in args]
    for value in values:
        if isinstance(value, Unreadable):
            value.fail()
    if name == "link":
        _arity(name, args, 1, 2)
        link = _to_link(values[0], ctx)
        return Link(link.path, text_of(values[1]), link.target) if len(values) == 2 else link
    if name == "default":
        _arity(name, args, 2)
        return values[1] if values[0] is None else values[0]
    if name == "regexreplace":
        _arity(name, args, 3)
        if values[0] is None:
            return None
        return _cap(regex_replace(make_regex(text_of(values[1]), "g"), text_of(values[0]), text_of(values[2])[:100]))
    if name in ("startswith", "endswith", "contains"):
        _arity(name, args, 2)
        method = {"startswith": "startsWith", "endswith": "endsWith", "contains": "contains"}[name]
        return _method(values[0], method, [("lit", values[1])], ctx)
    if name == "dateformat":
        _arity(name, args, 2)
        when = _dataview_date(name, values[0])
        return None if when is None else format_date(when, text_of(values[1]), luxon=True)
    if name == "round":
        _arity(name, args, 1, 2)
        return _method(values[0], "round", [("lit", v) for v in values[1:]], ctx)
    _arity(name, args, 1)
    if name == "length":
        return len(values[0]) if isinstance(values[0], (list, str, dict)) else 0 if values[0] is None else 1
    if name == "date":
        return _dataview_date(name, values[0])
    return None if values[0] is None else getattr(text_of(values[0]), name)()  # lower or upper, checked above


# ---------------------------------------------------------------- ordering


def natural(text: str) -> tuple:
    """Numbers inside text in number order. Only the start counts: one sort cannot be stopped once it runs."""
    spend(1, min(len(text), SORT_CHARS))
    return tuple((0, int(part), "") if part.isdecimal() else (1, 0, part)
                 for part in re.split(r"(\d{1,18})", text[:SORT_CHARS].casefold()) if part)


def is_blank(value: Any) -> bool:
    return value is None or isinstance(value, Unreadable) or (isinstance(value, (str, list)) and not value)


def sort_key(value: Any) -> tuple:
    """Numbers, then dates, then text; only ever compared within one view's column."""
    spend(1, len(value) if isinstance(value, str) else 0)
    if isinstance(value, (bool, int, float)):
        return (0, float(value), ())
    if isinstance(value, Date):
        return (1, value.millis(), ())
    if isinstance(value, str):
        found = parse_date(value)
        if found:
            return (1, found.millis(), ())
        if NUMBER_TEXT.match(value):
            return (0, float(value), ())
    if isinstance(value, Unreadable) or value is None:
        return (3, 0.0, ())
    return (2, 0.0, natural(text_of(value)))


def as_date(value: Any) -> Date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return Date(datetime(value.year, value.month, value.day), False)
    return _as_date(value)
