#!/usr/bin/env python3
"""May this commit skip Master Control's reading? Security's "routine lane" rule, checked by a program.

  routine_check.py <branch> <full commit id> [--json]

It answers "routine" (exit 0) or "not routine" with the reasons (exit 1; 64 for a wrong call). It merges nothing,
moves no ref and pushes nothing. Anything it cannot read or tell is "not routine". Like merge_gate.py, whose
functions it uses, it runs only from the main checkout's scripts/, so that main's rule decides and not a branch's.

Routine means all of:
  files     the merge changes only ALLOWED_FILES, or adds new backend/tests/test_*.py files; all plain files.
  powers    no new or changed code starts a program, opens a connection, writes or deletes files, loads code or adds
            a route. Judged on the parsed code, by what is known to be harmless: anything else is a doubt. So is any
            change to a function that does such a thing, or to what is handed to it, also by way of local names in
            that function. Directly in a file or class body, new or changed code may only be a function, class, import,
            value for one plain name, or pass.
  tests     no existing test, conftest.py or test setting is changed or removed.
  review    merge_gate's recorded accept of this very commit, as for --routine, by a report whose first line is
            exactly "Verdict: MERGE" (or MERGE) and that holds merge_gate's REVIEW-VERDICT line for the commit.
            merge_gate.py run by itself does not take "Verdict: MERGE" yet.
  guard     every job tied to the branch is over and has a clean trust record, with its last check where it ran.
  suites    the gate's checks pass on the merged result (run only when nothing above stands against it).
  lane      the file <company>/routine-lane-closed does not exist. A person creates it after one bad merge.

Still open: a value is not followed into a parameter of another function of the file, out of a return, or through an
attribute, and inherited methods are not checked. The last must be closed before a third file is allowed.

A routine answer also says `spot_check`: one commit in three, drawn at random and kept in
<main>/.git/routine-check-picks/ so that asking again does not draw again, is to be read after the merge.
"""

from __future__ import annotations

import argparse
import ast
import builtins
import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterator, TextIO

SCRIPTS = Path(__file__).resolve().parent

# --------------------------------------------------------------------------- what may be routine
# THE ONE PLACE that lists the allowed files. Only Security (CISO) adds to it, one file at a time.
# Never: titles.py and board_jobs.py (they mask), or anything in scripts/.
# Open: inherited methods are not checked. Close that before a third file is added.
ALLOWED_FILES = (
    "backend/heartbeat_console/progress.py",
    "backend/heartbeat_console/sources/usage.py",
)
NEW_TEST = re.compile(r"backend/tests/test_[A-Za-z0-9_]+\.py\Z")  # allowed only as a new file
# ---------------------------------------------------------------------------

LANE_CLOSED = "routine-lane-closed"  # in the company folder
PICKS = "routine-check-picks"  # under <main>/.git
ONE_IN = 3
FULL_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
PLAIN_FILE = "100644"
EXIT_ROUTINE, EXIT_NOT, EXIT_USAGE = 0, 1, 64


def _gate() -> Any:
    spec = importlib.util.spec_from_file_location("routine_check_merge_gate",
                                                  Path(__file__).resolve().with_name("merge_gate.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gate = _gate()
_gate_says = gate.report_says


def _first_line(report: str) -> tuple[int, str]:
    """(where, what) the first line with text is; (-1, "") when there is none."""
    return next(((i, line) for i, line in enumerate(report.splitlines()) if line.strip()), (-1, ""))


def _loop_merge(line: str) -> bool:
    """The fan-out loop's "Verdict: MERGE", marks and a final full stop aside. An indented line is a quotation."""
    words = " ".join(line.replace("*", "").replace("#", "").split())
    return not line[:1].isspace() and words.removesuffix(".") == "Verdict: MERGE"


def _report_says(text: str, branch: str, commit: str) -> str | None:
    """merge_gate's report_says, which also takes the loop's first line. All else it asks still holds."""
    at, first = _first_line(text)
    if _loop_merge(first):
        lines = text.splitlines()
        lines[at] = "MERGE"
        text = "\n".join(lines)
    return _gate_says(text, branch, commit)


gate.report_says = _report_says  # in this script's own copy of the gate; merge_gate.py itself is unchanged


# --------------------------------------------------------------------------- what code may do
# Everything not named here counts as a power.

# What may be imported from, or read on, each safe module. By name: these modules import others (json.codecs.sys).
SAFE_MODULES = {module: frozenset(names.split()) for module, names in (
    ("__future__", "annotations"),
    ("collections", "Counter defaultdict"),
    ("dataclasses", "dataclass field"),
    ("datetime", "UTC date datetime time timedelta timezone tzinfo"),
    ("json", "JSONDecodeError dumps loads"),
    ("math", "ceil floor inf nan pi"),
    ("re", "A ASCII DOTALL I IGNORECASE M MULTILINE Match Pattern S VERBOSE X compile error escape findall finditer "
           "fullmatch match search split"),
    ("typing", "Any Callable ClassVar Final Iterable Iterator Literal Mapping NamedTuple Optional Sequence TypedDict "
               "Union"),
)}
SAFE_BUILTINS = frozenset(
    "abs all any bool bytes chr classmethod dict divmod enumerate float frozenset hash int isinstance issubclass "
    "iter len list max min next object ord property range repr reversed round set slice sorted staticmethod str sum "
    "tuple zip None True False NotImplemented Ellipsis".split()
) | frozenset(n for n in dir(builtins)
              if isinstance(getattr(builtins, n), type) and issubclass(getattr(builtins, n), BaseException))
SAFE_IMPORTED_CALLS = frozenset("Counter date datetime dataclass defaultdict field timedelta timezone".split())
SAFE_METHODS = frozenset(
    "add append astimezone casefold ceil combine count date decode dumps encode endswith extend find findall finditer "
    "floor fromisoformat fromkeys fromtimestamp fullmatch get group groups index insert isalnum isalpha isdigit "
    "isoformat items join keys loads lower lstrip match partition pop removeprefix removesuffix replace rfind "
    "rpartition rsplit rstrip search setdefault sort split splitlines startswith strftime strip timestamp update "
    "upper values zfill".split()
)
CALLABLE_KEYWORDS = ("cls", "default_factory", "key", "object_hook", "object_pairs_hook", "parse_constant",
                     "parse_float", "parse_int")
PYTEST_NAMES = ("approx", "fixture", "mark", "raises")  # for new test files only
DECORATORS = ("classmethod", "dataclass", "property", "staticmethod")
TEST_DECORATORS = ("pytest.fixture", "pytest.mark.parametrize")
DUNDER_DEFS = ("__init__", "__post_init__")
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _parse(source: bytes) -> ast.Module:
    """The code without its docstrings. Bytes, so that a coding comment is read as Python reads it."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, *FUNCTIONS)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                node.body = node.body[1:] or [ast.Pass()]
    return tree


class Module:
    """What one parsed file defines and imports, and which of its functions and classes use no power."""

    def __init__(self, tree: ast.Module, others: dict[str, "Module"] | None = None, test: bool = False,
                 known: set[str] | None = None) -> None:
        self.tree, self.test, self.others = tree, test, others or {}
        self.known = known  # the attributes that may be read without a call; None: this is main's own code
        self.defs: dict[str, list[ast.AST]] = {}  # "name" or "Class.name" -> functions and classes
        self.constants: set[str] = set()
        self._collect(tree.body, "")
        self.own = {name for name in self.defs if "." not in name}  # these names keep their one meaning
        self.imports: dict[str, tuple[str, str]] = {}  # bound name -> (module, name in it; "" for the module)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.imports[a.asname or a.name.split(".")[0]] = (a.name, "")
            elif isinstance(node, ast.ImportFrom):
                module = "." * node.level + (node.module or "")
                for a in node.names:
                    self.imports[a.asname or a.name] = (module, a.name)
        # name -> the safe modules it is bound to anywhere in the file: a later import of the name must not hide one
        self.safe: dict[str, set[str]] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name in SAFE_MODULES:
                        self.safe.setdefault(a.asname or a.name, set()).add(a.name)
        self.pure = set(self.defs)
        changed = True
        while changed:
            changed = False
            for name in sorted(self.pure):
                if any(self._own_powers(name, node) for node in self.defs[name]):
                    self.pure.discard(name)
                    changed = True

    def _collect(self, body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, (ast.ClassDef, *FUNCTIONS)):
                self.defs.setdefault(prefix + node.name, []).append(node)
                if isinstance(node, ast.ClassDef):
                    self._collect(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        self.constants.add(prefix + target.id)

    def _own_powers(self, name: str, node: ast.AST) -> list[str]:
        parent = name.rpartition(".")[0]
        if not isinstance(node, ast.ClassDef):
            return Scan(self, parent, self.pure).powers(node)
        # making an object runs the class's header and its __init__, not its other methods
        found = Scan(self, parent, self.pure).powers(_header(node))
        found += [f"{m} uses a power" for m in (f"{name}.{d}" for d in DUNDER_DEFS)
                  if m in self.defs and m not in self.pure]
        return found

    def member(self, name: str) -> str | None:
        """Why another file may not use `name` of this one, or None."""
        if name in self.constants:
            return None
        if name not in self.defs:
            return f"{name} is not defined there"
        if name not in self.pure:
            return f"{name} uses a power"
        return f"{name} is not a static or class method" if "." in name and self.plain(name) else None

    def plain(self, name: str) -> bool:
        """Whether "Class.name" is a method whose first argument, called on the class, is whatever it is handed."""
        bound = {"classmethod", "staticmethod"}
        return any(isinstance(n, FUNCTIONS) and not bound & {_dotted(d) for d in n.decorator_list}
                   for n in self.defs[name])

    def names_a_power(self, attr: str, pure: set[str]) -> bool:
        """Whether a function or method called `attr`, here or in an allowed file, uses a power."""
        return any(key.rpartition(".")[2] == attr and key not in harmless and any(isinstance(n, FUNCTIONS) for n in nodes)
                   for module, harmless in ((self, pure), *((m, m.pure) for m in self.others.values()))
                   for key, nodes in module.defs.items())

    def readable(self) -> set[str]:
        """The attributes this file reads without calling them, and the fields of its classes."""
        called = {id(n.func) for n in ast.walk(self.tree) if isinstance(n, ast.Call)}
        reads = {n.attr for n in ast.walk(self.tree)
                 if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and id(n) not in called}
        return reads | {c.rpartition(".")[2] for c in self.constants if "." in c}


def _header(node: ast.ClassDef) -> ast.ClassDef:
    return ast.ClassDef(name=node.name, bases=node.bases, keywords=node.keywords, body=[],
                        decorator_list=node.decorator_list, type_params=node.type_params)


class Scan(ast.NodeVisitor):
    """The powers a piece of code uses. `pure` None: calls within the file are taken as harmless, which leaves the
    powers the code uses itself; `handed` then collects every name in those calls."""

    def __init__(self, module: Module, cls: str, pure: set[str] | None) -> None:
        self.module, self.cls, self.pure = module, cls, pure
        self.found: list[str] = []
        self.handed: set[str] = set()
        self.scope = "class" if cls else "module"  # where a name bound here ends up
        self.depth = 0  # how many functions deep
        self.me, self.instance = "", False  # the method's first argument, and whether it is an object of the class
        self.allowed_args: set[int] = set()
        self.called: set[int] = set()

    def powers(self, node: ast.AST) -> list[str]:
        self.found = []
        self.visit(node)
        return list(dict.fromkeys(self.found))

    def _impure(self, name: str) -> bool:
        return self.pure is not None and name not in self.pure

    def _own(self, node: ast.Attribute) -> str | None:
        """"Class.name" for self.name, cls.name or Class.name defined in this file."""
        if not isinstance(node.value, ast.Name):
            return None
        base = node.value.id
        if base in ("self", "cls"):
            if base != self.me:
                return None
            base = self.cls
        name = f"{base}.{node.attr}"
        return name if name in self.module.defs or name in self.module.constants else None

    def _from_allowed(self, name: str) -> tuple[Module, str] | None:
        """(allowed module, name in it; "" for the module itself) that `name` was imported from, in a test."""
        if not self.module.test or name not in self.module.imports:
            return None
        module, inner = self.module.imports[name]
        full = f"{module}.{inner}" if inner else module
        if full in self.module.others:
            return self.module.others[full], ""
        return (self.module.others[module], inner) if module in self.module.others else None

    # ---- imports and names
    def _imports_over(self, name: str) -> None:
        if any(c.rpartition(".")[2] == name for c in self.module.constants):
            self.found.append(f"gives the name of the constant {name} to an import")

    def visit_Import(self, node: ast.Import) -> None:
        for a in node.names:
            self._imports_over(a.asname or a.name.split(".")[0])
            self._names(a.asname or a.name.split(".")[0])
            if not (a.name in SAFE_MODULES or (self.module.test and a.name == "pytest" and not a.asname)):
                self.found.append(f"imports {a.name}")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = "." * node.level + (node.module or "")
        for a in node.names:
            self._imports_over(a.asname or a.name)
            self._names(a.asname or a.name)
            # not renamed: a call is judged by the name it is made under
            if a.name in SAFE_MODULES.get(module, ()) and a.asname in (None, a.name):
                continue
            ours = self._from_allowed(a.asname or a.name)
            if not ours or (ours[1] and ours[0].member(ours[1])):
                self.found.append(f"imports {a.name} from {module}")

    def visit_Name(self, node: ast.Name) -> None:
        name = node.id
        if _dunder(name):
            self.found.append(f"uses {name}")
        elif not isinstance(node.ctx, ast.Load):
            self._binds(name)
        elif name in self.module.imports:
            module, inner = self.module.imports[name]
            safe = module in SAFE_MODULES and (not inner or inner in SAFE_MODULES[module])
            allowed = safe or (self.module.test and module == "pytest") or self._from_allowed(name)
            if not allowed:
                self.found.append(f"uses {name}, imported from {module}")
            elif self._is_module(name):  # visit_Attribute does not come here for the module it reads from
                self.found.append(f"uses the module {name} by itself")
        elif name in self.module.defs:
            if self._impure(name):
                self.found.append(f"uses {name}, which uses a power")
        elif hasattr(builtins, name) and name not in SAFE_BUILTINS:
            self.found.append(f"uses {name}")

    def _is_module(self, name: str) -> bool:
        """Whether `name` is an imported module that may be read from. Passed on, it could be read unseen."""
        if name in self.module.safe:
            return True
        ours = self._from_allowed(name)
        if ours:
            return not ours[1]
        return self.module.test and self.module.imports.get(name) == ("pytest", "")

    def _binds(self, name: str, arg: ast.arg | None = None) -> None:
        if name in self.module.imports or name in ("pytestmark", "pytest_plugins"):
            self.found.append(f"rebinds {name}")
        self._names(name, arg)

    def _names(self, name: str, arg: ast.arg | None = None) -> None:
        """A name that is given a meaning, by an import or otherwise. Calls are trusted by name."""
        method = self.scope == "class" and f"{self.cls}.{name}" in self.module.defs
        if name in SAFE_BUILTINS or name in self.module.own or method:
            self.found.append(f"rebinds {name}")
        elif name in ("self", "cls") and id(arg) not in self.allowed_args:
            self.found.append(f"rebinds {name}")
        self._class_name(name)

    def _class_name(self, name: str) -> None:
        # .get() and the like are harmless by name, so no class may put something of its own there
        if self.scope == "class" and name in SAFE_METHODS:
            self.found.append(f"gives a class the name {name}, which passes as a safe method")

    def _defines(self, name: str) -> None:
        """A def or class statement. Only at the top of the file may it have one of the file's own names."""
        if name in self.module.imports or name in SAFE_BUILTINS or name in ("pytestmark", "pytest_plugins") or \
                (self.scope != "module" and name in self.module.own):
            self.found.append(f"rebinds {name}")
        self._class_name(name)

    def visit_arg(self, node: ast.arg) -> None:
        self._binds(node.arg, node)

    # names that Python keeps as plain text, which visit_Name never sees
    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self._binds(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs | ast.MatchStar) -> None:
        if node.name:
            self._binds(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        if node.rest:
            self._binds(node.rest)
        self.generic_visit(node)

    def visit_MatchClass(self, node: ast.MatchClass) -> None:
        for attr in node.kwd_attrs:  # each is read from the object being matched
            if _dunder(attr):
                self.found.append(f"uses .{attr}")
            self._reads(attr, called=False)
        self.generic_visit(node)

    def _reads(self, attr: str, called: bool) -> None:
        """An attribute of something this file does not tell: it may be a method that is then passed on."""
        if self.pure is not None and self.module.names_a_power(attr, self.pure):
            self.found.append(f"uses .{attr}, the name of a function that uses a power")
        elif not called and self.module.known is not None and attr not in self.module.known:
            self.found.append(f"reads .{attr} without calling it")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if _dunder(node.attr):
            self.found.append(f"uses .{node.attr}")
        if not isinstance(node.ctx, ast.Load):
            self.found.append(f"sets or deletes the attribute .{node.attr}")
        own = self._own(node)
        if own and own in self.module.defs:
            if self._impure(own):
                self.found.append(f"uses {own}, which uses a power")
            elif not (node.value.id == self.me and self.instance) and self.module.plain(own):
                self.found.append(f"uses {own}, which is not a static or class method")
        if isinstance(node.value, ast.Name):
            base = node.value.id
            unlisted = sorted(m for m in self.module.safe.get(base, ()) if node.attr not in SAFE_MODULES[m])
            if unlisted:
                self.found.append(f"uses {base}.{node.attr}, which is not on the list for {unlisted[0]}")
            ours = self._from_allowed(base)
            if ours:
                why = ours[0].member(f"{ours[1]}.{node.attr}" if ours[1] else node.attr)
                if why:
                    self.found.append(f"uses {base}.{node.attr}: {why}")
            elif self.module.test and base == "pytest" and node.attr not in PYTEST_NAMES:
                self.found.append(f"uses pytest.{node.attr}")
            if self._is_module(base):
                return  # read from, not passed on
        if own is None and isinstance(node.ctx, ast.Load):
            self._reads(node.attr, id(node) in self.called)
        self.visit(node.value)

    # ---- calls
    def _call_doubt(self, node: ast.Call) -> str | None:
        func = node.func
        if isinstance(func, ast.Name):
            name = func.id
            if name in self.module.defs:
                return f"calls {name}, which uses a power" if self._impure(name) else None
            if name in self.module.imports:
                ours = self._from_allowed(name)
                if ours:
                    return None if ours[1] and not ours[0].member(ours[1]) else f"calls {name}, which uses a power"
                if self.module.imports[name][0] in SAFE_MODULES and name in SAFE_IMPORTED_CALLS:
                    return self._factory_doubt(node) if name == "defaultdict" else None
                return f"calls {name}"
            if name not in SAFE_BUILTINS or (name == "iter" and len(node.args) != 1):
                return f"calls {name}"
            return None
        if isinstance(func, ast.Attribute):
            own = self._own(func)
            if own and own in self.module.defs:
                return f"calls {own}, which uses a power" if self._impure(own) else None
            if isinstance(func.value, ast.Name):
                ours = self._from_allowed(func.value.id)
                if ours:
                    why = ours[0].member(f"{ours[1]}.{func.attr}" if ours[1] else func.attr)
                    return f"calls {func.value.id}.{func.attr}: {why}" if why else None
            if self.module.test and _dotted(func) == "pytest.mark.parametrize":
                return None
            if self.module.test and _dotted(func) == "pytest.fixture":
                return None
            # str.replace takes two arguments; with one, this is Path.replace, which moves a file
            if func.attr not in SAFE_METHODS or (func.attr == "replace" and len(node.args) < 2):
                return f"calls .{func.attr}()"
            return None
        return "calls something that cannot be named"

    def _factory_doubt(self, node: ast.Call) -> str | None:
        first = node.args[0] if node.args else None
        if first is None or self._harmless_callable(first):
            return None
        return "hands defaultdict something that may not be harmless"

    def _harmless_callable(self, node: ast.expr) -> bool:
        if isinstance(node, ast.Lambda):
            return True
        if isinstance(node, ast.Constant):
            return node.value is None
        if isinstance(node, ast.Name):
            return node.id in SAFE_BUILTINS
        return isinstance(node, ast.Attribute) and self._own(node) in self.module.defs

    def visit_Call(self, node: ast.Call) -> None:
        self.called.add(id(node.func))
        doubt = self._call_doubt(node)
        callables = CALLABLE_KEYWORDS
        if isinstance(node.func, ast.Attribute) and node.func.attr == "dumps":
            callables += ("default",)  # json calls it with what it cannot encode
        if doubt is None and any(k.arg is None or (k.arg in callables and not self._harmless_callable(k.value))
                                 for k in node.keywords):
            doubt = f"hands {_dotted(node) or 'a call'} arguments that cannot be told harmless"
        if doubt is None and any(isinstance(a, ast.Starred) for a in node.args):
            doubt = f"hands {_dotted(node) or 'a call'} starred arguments, which hide what and how many"
        if doubt:
            self.found.append(doubt)
            for inner in ast.walk(node):
                if isinstance(inner, ast.Name):
                    self.handed.add(inner.id)
                elif isinstance(inner, ast.Attribute):
                    self.handed.add(inner.attr)
        self.generic_visit(node)

    # ---- definitions
    def _decorators(self, nodes: list[ast.expr]) -> None:
        allowed = DECORATORS + (TEST_DECORATORS if self.module.test else ())
        for node in nodes:
            if _dotted(node) not in allowed:
                self.found.append(f"adds the decorator {_dotted(node) or '(unnamed)'} (a route is one)")
            self.visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if (_dunder(node.name) and node.name not in DUNDER_DEFS) or node.name.startswith("pytest_"):
            self.found.append(f"defines {node.name}")
        self._defines(node.name)
        if node.type_params:
            self.found.append(f"gives {node.name} type parameters")
        self._decorators(node.decorator_list)
        outer = self.scope, self.me, self.instance
        params = [*node.args.posonlyargs, *node.args.args]
        decorators = {_dotted(d) for d in node.decorator_list}
        if self.scope == "class" and not self.depth and params and params[0].arg in ("self", "cls") \
                and "staticmethod" not in decorators:
            self.allowed_args.add(id(params[0]))
            self.me, self.instance = params[0].arg, "classmethod" not in decorators
        self.scope, self.depth = "function", self.depth + 1
        self.visit(node.args)
        self._annotation(node.returns)
        for inner in node.body:
            self.visit(inner)
        self.depth -= 1
        self.scope, self.me, self.instance = outer

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        if node.keywords:
            self.found.append(f"gives the class {node.name} keywords")
        self._defines(node.name)
        if node.type_params:
            self.found.append(f"gives {node.name} type parameters")
        self._decorators(node.decorator_list)
        for base in node.bases:
            self.visit(base)
        outer, self.scope = self.scope, "class"
        for inner in node.body:
            self.visit(inner)
        self.scope = outer

    def _annotation(self, node: ast.expr | None) -> None:
        """A type name is not a use; a call or a dunder in one is."""
        if node is not None and any(isinstance(n, ast.Call) or (isinstance(n, ast.Attribute) and _dunder(n.attr))
                                    for n in ast.walk(node)):
            self.visit(node)

    def visit_arguments(self, node: ast.arguments) -> None:
        for a in (*node.posonlyargs, *node.args, node.vararg, *node.kwonlyargs, node.kwarg):
            if a is not None:
                self._binds(a.arg, a)
                self._annotation(a.annotation)
        for default in (*node.defaults, *node.kw_defaults):
            if default is not None:
                self.visit(default)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self.visit(node.target)
        self._annotation(node.annotation)
        if node.value is not None:
            self.visit(node.value)

    def visit_Global(self, node: ast.Global) -> None:
        self.found.append("rebinds a global name")

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self.found.append("rebinds an outer name")


def _units(body: list[ast.stmt], prefix: str = "") -> Iterator[tuple[str, str, ast.stmt]]:
    """(key, class it is in, node): every statement of the module and of its classes, a class header on its own."""
    cls = prefix.rstrip(".")
    for node in body:
        if isinstance(node, ast.ClassDef):
            yield prefix + node.name, cls, _header(node)
            yield from _units(node.body, f"{prefix}{node.name}.")
        elif isinstance(node, FUNCTIONS):
            yield prefix + node.name, cls, node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            yield prefix + ", ".join(ast.unparse(t) for t in targets), cls, node
        else:
            yield f"{prefix}{ast.unparse(node).splitlines()[0]}", cls, node


def _versions(module: Module) -> dict[str, list[tuple[str, str, ast.stmt]]]:
    found: dict[str, list[tuple[str, str, ast.stmt]]] = {}
    for key, cls, node in _units(module.tree.body):
        found.setdefault(key, []).append((ast.dump(node), cls, node))
    return found


MUTATORS = ("add", "append", "extend", "insert", "setdefault", "update")


def _feeds(function: ast.AST) -> Iterator[tuple[ast.AST, list[ast.AST]]]:
    """(what is given a value or added to, what it gets it from) for every such place in a function."""
    for n in ast.walk(function):
        if isinstance(n, ast.Assign):
            for target in n.targets:
                yield target, [n.value]
                if isinstance(n.value, ast.Name):  # one object under two names: what is added to either is in both
                    yield n.value, [target]
        elif isinstance(n, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and n.value is not None:
            yield n.target, [n.value]
        elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
            yield n.target, [n.iter]
        elif isinstance(n, ast.withitem) and n.optional_vars is not None:
            yield n.optional_vars, [n.context_expr]
        elif isinstance(n, ast.Match):
            for case in n.cases:
                yield case.pattern, [n.subject, case.pattern]
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in MUTATORS:
            yield n.func.value, [*n.args, *(k.value for k in n.keywords)]


def _bound(target: ast.AST) -> set[str]:
    """The local names in a target; in a match pattern they are plain text."""
    found: set[str] = set()
    for n in ast.walk(target):
        if isinstance(n, ast.Name):
            found.add(n.id)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
            found.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest:
            found.add(n.rest)
    return found - {"self", "cls"}  # the object is not a local: every method would feed it


def _read(source: ast.AST) -> set[str]:
    found: set[str] = set()
    for n in ast.walk(source):
        if isinstance(n, ast.Name):
            found.add(n.id)
        elif isinstance(n, ast.Attribute):
            found.add(n.attr)
        elif isinstance(n, ast.MatchClass):
            found.update(n.kwd_attrs)
    return found


def _through_locals(function: ast.AST, handed: set[str]) -> set[str]:
    """`handed`, and everything that reaches one of those names through names of the function, however many."""
    feeds = [(_bound(target), set().union(*map(_read, sources))) for target, sources in _feeds(function)]
    reached = set(handed)
    while True:
        more = set().union(*(read for bound, read in feeds if bound & reached)) - reached
        if not more:
            return reached
        reached |= more


def _protected(module: Module) -> set[str]:
    """Names that feed a power: everything in a call that is one or that reaches such a call through local names,
    and the constants its function reads."""
    constants = {c.rpartition(".")[2] for c in module.constants}
    found: set[str] = set()
    for key, cls, node in _units(module.tree.body):
        scan = Scan(module, cls, None)
        if isinstance(node, FUNCTIONS) and scan.powers(node):
            found |= _through_locals(node, scan.handed)
            found |= {getattr(n, "id", getattr(n, "attr", "")) for n in ast.walk(node)} & constants
    return found


def _odd_statement(node: ast.stmt) -> str | None:
    """Why a statement directly in a file or class body is a doubt in itself. Any other form may give a method or
    constant a second meaning where the checks by name do not look."""
    odd = "is not a function, class, import, value for one plain name, or pass"
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if len(targets) != 1 or not isinstance(targets[0], ast.Name):
            return odd
    elif not isinstance(node, (ast.ClassDef, *FUNCTIONS, ast.Import, ast.ImportFrom, ast.Pass)):
        return odd
    # := names a second thing inside an allowed form; in a function's body it stays there, around it it does not
    parts = [*node.decorator_list, node.args, node.returns] if isinstance(node, FUNCTIONS) else [node]
    if any(isinstance(n, ast.NamedExpr) for part in parts if part is not None for n in ast.walk(part)):
        return "names a value inside an expression (:=) in a file or class body"
    return None


def code_doubts(path: str, old: Module | None, new: Module) -> list[str]:
    """Why what changed in `path` may use a power (`old` None: a new file, so all of it changed)."""
    before, after = _versions(old) if old else {}, _versions(new)
    protected = _protected(new) | (_protected(old) if old else set())
    doubts = []
    for key in dict.fromkeys((*after, *before)):
        was, now = before.get(key, []), after.get(key, [])
        if [v[0] for v in was] == [v[0] for v in now]:
            continue
        where = f"{path}: `{key}`"
        if old and any(Scan(old, cls, None).powers(node) for _, cls, node in was):
            doubts.append(f"{where} changes code that uses a power")
        if old and key.rpartition(".")[2] in protected:
            doubts.append(f"{where} changes what is handed to code that uses a power")
        for _, cls, node in now:
            odd = _odd_statement(node)
            if odd:
                doubts.append(f"{where} {odd}")
            doubts.extend(f"{where} {why}" for why in Scan(new, cls, new.pure).powers(node))
    return list(dict.fromkeys(doubts))


# --------------------------------------------------------------------------- files and tests

def _blob(repo: Path, revision: str) -> bytes:
    done = subprocess.run(["git", "-c", "core.fsmonitor=false", "cat-file", "blob", revision], cwd=repo,
                          env=gate.git_env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    if done.returncode != 0:
        raise gate.refuse(f"cannot read {revision}")
    return done.stdout


def _module_name(path: str) -> str:
    return path.removeprefix("backend/").removesuffix(".py").replace("/", ".")


def change_doubts(main: Path, base: str, head: str) -> list[str]:
    """Why what merging `head` into `base` would change is not routine (files, powers, tests)."""
    merged = gate.git_run(main, "merge-tree", "--write-tree", "--no-messages", base, head)
    if merged.returncode != 0:
        return ["it does not merge cleanly into main"]
    tree = merged.stdout.split("\n", 1)[0].strip()
    fields = gate.git(main, "diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev",
                      "--ignore-submodules=none", base, tree, "--").split("\0")
    changes = [(meta.lstrip(":").split(), path) for meta, path in zip(fields[::2], fields[1::2])]
    if not changes:
        return ["it changes no file"]
    doubts, judged = [], []
    for (old_mode, new_mode, old_id, new_id, status), path in changes:
        existing = status != "A"
        name = path.rpartition("/")[2]
        if path in ALLOWED_FILES:
            if status != "M" or {old_mode, new_mode} != {PLAIN_FILE}:
                doubts.append(f"{path} is not a plain change to an existing plain file ({status}, {new_mode})")
            else:
                judged.append((path, old_id, new_id))
        elif NEW_TEST.match(path) and not existing:
            if new_mode != PLAIN_FILE:
                doubts.append(f"{path} is not a plain file (mode {new_mode})")
            else:
                judged.append((path, None, new_id))
        elif existing and ("/tests/" in f"/{path}" or ".test." in name):
            doubts.append(f"{path}: an existing test is changed or removed")
        elif name in ("conftest.py", "pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg", "package.json") or \
                name.startswith(("vite.config", "vitest.config", "tsconfig")):
            doubts.append(f"{path}: a conftest.py or test setting is changed, added or removed")
        else:
            doubts.append(f"{path!r} is not on the list of allowed files")

    others, readable = {}, set()
    for allowed in ALLOWED_FILES:
        try:
            others[_module_name(allowed)] = Module(_parse(_blob(main, f"{tree}:{allowed}")))
            readable |= Module(_parse(_blob(main, f"{base}:{allowed}"))).readable()  # for new tests: main's
        except (gate.Stop, SyntaxError, ValueError):
            pass  # a test that imports it is then not routine
    for path, old_id, new_id in judged:
        try:
            old = Module(_parse(_blob(main, old_id))) if old_id else None
            new = Module(_parse(_blob(main, new_id)), others, test=old is None,
                         known=old.readable() if old else readable)
            doubts.extend(code_doubts(path, old, new))
        except (SyntaxError, ValueError, RecursionError) as exc:
            doubts.append(f"{path} cannot be parsed ({type(exc).__name__})")
    return doubts


# --------------------------------------------------------------------------- review, guard, lane

def plain_merge(report: str) -> bool:
    """The first line with text is exactly "Verdict: MERGE" or MERGE, headings and bold aside, with at most a final
    full stop, and not indented."""
    first = _first_line(report)[1]
    return _loop_merge(first) or (not first[:1].isspace() and first.strip("#* \t") in ("MERGE", "MERGE."))


def review_doubts(branch: str, worktree: Path | None, committed: int, sha: str,
                  ahead: frozenset[str]) -> tuple[list[str], str | None]:
    """(why the review does not do, the review job)."""
    try:
        review = gate.find_review(branch, worktree, committed, sha, True, ahead)
        name = review["review_job"]
        job = next(j for j in gate.company.list_jobs() if j.get("name") == name)
        if not plain_merge(gate.job_report(job) or ""):
            return [f"review: the first line of job {name}'s report is not a plain MERGE"], name
    except gate.Stop as exc:
        return [f"review: {exc.message}"], None
    return [], name


def _had_go_ahead(folder: Path) -> bool:
    """Whether the job's run had dispatch.py's go-ahead. A go-used that cannot be looked at counts as there."""
    try:
        os.lstat(folder / "go-used")
    except FileNotFoundError:
        return False
    except OSError:
        pass
    return True


def guard_doubts(branch: str, worktree: Path | None, sha: str, ahead: frozenset[str],
                 review_job: str | None) -> list[str]:
    """Every job tied to the branch, and every report on the commit, must be over, with a clean trust record that has
    the last check of any run that had the go-ahead."""
    company, trust = gate.company, gate.company.trust
    named = {str(e.get("job")) for e in gate.read_ledger()
             if e.get("branch") == branch or str(e.get("commit")) in ahead} | {str(review_job)}
    tied = {}
    for job in company.list_jobs():
        name = str(job.get("name"))
        speaks = False
        if job.get("mode") == "ask":
            try:
                speaks = gate.report_says(gate.job_report(job, errors="replace") or "", branch, sha) is not None
            except OSError:
                speaks = True
        if (speaks or name in named or job.get("branch") == branch
                or (worktree is not None and gate.inside(job.get("cwd"), worktree))
                or str(job.get("end_commit")) in ahead
                or (job.get("mode") != "ask" and str(job.get("commit")) in ahead)):
            tied[name] = job
    if not tied:
        return ["guard: no job is tied to this branch, so there is no trust record to read"]
    doubts = []
    for name, job in tied.items():
        rec = trust.load(company.dispatch_dir(), name)
        if company.running(job):
            doubts.append(f"guard: job {name} has not finished")
        # as dispatch.no_last_mark: an early check is not a job's last
        if _had_go_ahead(company.dispatch_dir() / name) and not trust.last_checked(rec):
            doubts.append(f"guard: job {name} has no last trust check on record")
        if rec is None:
            doubts.append(f"guard: job {name} has no trust record")
        elif not rec.get("checked_at") or rec.get("state") != "clean" or rec.get("error") or rec.get("earlier_error"):
            state = rec.get("state") if rec.get("checked_at") else "not checked"
            doubts.append(f"guard: job {name} is marked ({state or 'unknown'})")
    return doubts


def lane_doubts() -> list[str]:
    closed = gate.company.company_dir() / LANE_CLOSED
    return [f"the routine lane is closed ({closed} exists)"] if os.path.lexists(closed) else []


def spot_check(main: Path, sha: str) -> bool:
    """Whether this commit is read after the merge. Drawn once; asking again reads the same draw."""
    folder = main / ".git" / PICKS
    folder.mkdir(exist_ok=True)
    try:
        with open(folder / sha, "x", encoding="ascii") as fh:
            fh.write("1" if secrets.randbelow(ONE_IN) == 0 else "0")
    except FileExistsError:
        pass
    drawn = (folder / sha).read_text(encoding="ascii")
    if drawn not in ("0", "1"):
        raise gate.refuse(f"the kept draw {folder / sha} cannot be read")
    return drawn == "1"


# --------------------------------------------------------------------------- the answer

def suites(main: Path, main_sha: str, sha: str, run: Any, rows: list[dict[str, Any]]) -> None:
    """The gate's checks on the merged result, in a throwaway checkout; main does not move."""
    with tempfile.TemporaryDirectory(prefix="routine-check-") as tmp:
        wt = Path(tmp).resolve() / "merged"
        gate.git(main, "worktree", "add", "--quiet", "--detach", str(wt), main_sha)
        try:
            done = gate.git_run(wt, "merge", "--no-ff", "--no-edit", "-m", "routine check", sha)
            if done.returncode != 0:
                raise gate.refuse("it does not merge cleanly into main")
            gate.run_checks(wt, main, wt.parent / "dist", run, lambda _line: None, rows)
        finally:  # our own throwaway checkout
            gate.git_run(main, "worktree", "remove", "--force", str(wt), timeout=gate.REMOVE_TIMEOUT)


def judge(branch: str, sha: str, run: Any, result: dict[str, Any]) -> None:
    """Adds every reason to result["reasons"]."""
    reasons = result["reasons"]
    main = gate.main_checkout()
    if SCRIPTS != (main / "scripts").resolve():
        raise gate.refuse(f"this routine_check.py is in {SCRIPTS}: run it from {main / 'scripts'}")
    if branch == gate.MAIN_BRANCH or branch.startswith("-"):
        raise gate.refuse(f"{branch} is not a branch to merge")
    if not FULL_ID.match(sha):
        raise gate.refuse(f"{sha} is not a full commit id")
    reasons.extend(lane_doubts())
    with gate.merge_lock(main):
        main_sha = gate.check_main(main)
        result["main_sha"] = main_sha
        if gate.branch_head(main, branch) != sha:
            raise gate.refuse(f"{branch} is not at {sha}")
        if gate.git_run(main, "merge-base", "--is-ancestor", sha, main_sha).returncode == 0:
            raise gate.refuse(f"{branch} has nothing to merge")
        holder = next((e for e in gate.worktrees(main)[1:] if e.get("branch") == f"refs/heads/{branch}"), None)
        worktree = Path(holder["worktree"]).resolve() if holder else None
        committed = gate.newest_commit(main, sha, f"^{main_sha}")
        ahead = frozenset(gate.git(main, "rev-list", sha, f"^{main_sha}", "--").split())

        reasons.extend(change_doubts(main, main_sha, sha))
        review, review_job = review_doubts(branch, worktree, committed, sha, ahead)
        reasons.extend(review)
        reasons.extend(guard_doubts(branch, worktree, sha, ahead, review_job))
        if reasons:
            reasons.append("the suites were not run, because of the reasons above")
            return
        suites(main, main_sha, sha, run, result["checks"])

        # a last look: a no, a mark or a move may have come in while the suites ran
        if gate.check_main(main) != main_sha or gate.branch_head(main, branch) != sha:
            raise gate.refuse("main or the branch moved while the suites ran")
        review, review_job = review_doubts(branch, worktree, committed, sha, ahead)
        reasons.extend(review + guard_doubts(branch, worktree, sha, ahead, review_job) + lane_doubts())
        if not reasons:
            result["spot_check"] = spot_check(main, sha)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise gate.Stop(EXIT_USAGE, message)


def main(argv: list[str] | None = None, run: Any = None, out: TextIO | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    out = out or sys.stdout
    result: dict[str, Any] = {"routine": False, "branch": None, "commit": None, "main_sha": None, "spot_check": None,
                              "reasons": [], "checks": []}
    code = EXIT_NOT
    try:
        # no --help: it would exit 0, which here means routine
        parser = _Parser(prog="routine_check.py", add_help=False, allow_abbrev=False)
        parser.add_argument("branch")
        parser.add_argument("commit")
        parser.add_argument("--json", action="store_true")
        args = parser.parse_args(raw)
        result.update(branch=args.branch, commit=args.commit)
        judge(args.branch, args.commit, run or gate.sandbox.run_sandboxed, result)
    except gate.Stop as exc:
        if exc.code == EXIT_USAGE and result["branch"] is None:
            code = EXIT_USAGE
        result["reasons"].append(exc.message)
    except Exception as exc:  # noqa: BLE001 - what cannot be told is not routine
        result["reasons"].append(f"the check itself failed: {type(exc).__name__}: {exc}")
    if not result["reasons"]:
        result["routine"], code = True, EXIT_ROUTINE
    if "--json" in raw:
        print(json.dumps(result), file=out)
    else:
        print("routine" if result["routine"] else "not routine", file=out)
        for reason in result["reasons"]:
            print(f"- {reason}", file=out)
        if result["spot_check"]:
            print("spot check: this one is to be read after the merge", file=out)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
