#!/usr/bin/env python3
# Snapshot of the obsidian-control skill's REST client, shipped with the kit for scripts/vault_brain.py.
"""Drive a running Obsidian vault through the Local REST API plugin (stdlib only).

The plugin's API key, port and CA certificate are read at runtime from
<vault>/.obsidian/plugins/obsidian-local-rest-api/data.json and never printed.

Vault: --vault NAME|PATH, else $OBSIDIAN_VAULT_PATH, else the only vault marked
open in ~/.config/obsidian/obsidian.json.

Exit codes: 0 ok, 1 error, 2 usage/config, 3 precondition failed (HTTP 412: the
note changed since the version you named, or a create-only target exists;
re-read before retrying), 4 conflict (HTTP 409: --once content already there).
"""
from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import NoReturn

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "obsidian" / "obsidian.json"
PLUGIN_DATA = Path(".obsidian/plugins/obsidian-local-rest-api/data.json")
# Plugin 5.5.2 dropped the connection on the stateless 2026-07-28 revision; the
# sessionful 2025-06-18 revision works (initialize -> initialized -> call).
MCP_VERSION = "2025-06-18"


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}" if status else message)
        self.status = status


def die(message: str, code: int = 2) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(code)


def known_vaults() -> list[tuple[Path, bool]]:
    if not CONFIG.exists():
        return []
    vaults = json.loads(CONFIG.read_text()).get("vaults", {})
    return [(Path(v["path"]), bool(v.get("open"))) for v in vaults.values() if v.get("path")]


def resolve_vault(arg: str | None) -> Path:
    if arg and Path(arg).expanduser().is_dir():
        return Path(arg).expanduser().resolve()
    entries = known_vaults()
    names = ", ".join(f"{p.name}{' [open]' if o else ''}" for p, o in entries) or "none"
    if arg:
        hits = [p for p, _ in entries if p.name == arg]
        if len(hits) == 1:
            return hits[0]
        die(f"vault {arg!r} not found (known: {names})")
    env = os.environ.get("OBSIDIAN_VAULT_PATH")
    if env and Path(env).expanduser().is_dir():
        return Path(env).expanduser().resolve()
    opened = [p for p, o in entries if o]
    if len(opened) == 1:
        return opened[0]
    die(f"cannot choose a vault; pass --vault NAME|PATH (known: {names})")


class Vault:
    def __init__(self, root: Path, insecure: bool = False) -> None:
        data_file = root / PLUGIN_DATA
        if not data_file.exists():
            die(f"Local REST API plugin has no settings in {root}; install and enable it in Obsidian")
        cfg = json.loads(data_file.read_text())
        self.root = root
        self._key = cfg.get("apiKey") or ""
        if not self._key:
            die("Local REST API plugin settings contain no API key")
        self.base = f"https://127.0.0.1:{cfg.get('port', 27124)}"
        ca = (cfg.get("crypto") or {}).get("caCert")
        if ca and not insecure:
            self.ctx = ssl.create_default_context(cadata=ca)
        else:
            self.ctx = ssl.create_default_context()
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE

    def request(self, method: str, path: str, body: str | bytes | None = None,
                headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        data = body.encode() if isinstance(body, str) else body
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self._key}")
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=30) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                msg = json.loads(raw).get("message", "")
            except (ValueError, AttributeError):
                msg = raw[:300].decode(errors="replace")
            raise ApiError(exc.code, " ".join(str(msg).split())) from None
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ApiError(0, f"cannot reach {self.base} ({reason}); is Obsidian open on this vault "
                              "with the Local REST API plugin enabled?") from None


def vpath(path: str) -> str:
    return "/vault/" + urllib.parse.quote(path.lstrip("/"))


def as_tag(version: str) -> str:
    version = version.strip()
    return version if version.startswith(('"', "W/")) else f'"{version}"'


def bare(etag: str | None) -> str:
    return (etag or "").strip().strip('"')


def heading(path: str) -> list[str]:
    return [part.strip() for part in path.split("::")]


def read_content(args: argparse.Namespace) -> str:
    if args.text is not None:
        return args.text
    if args.file == "-":
        return sys.stdin.read()
    if args.file:
        return Path(args.file).read_text()
    die("give --text TEXT or --file PATH ('-' reads stdin)")


def current_version(v: Vault, path: str) -> str:
    _, h, _ = v.request("GET", vpath(path), headers={"Accept": "text/markdown"})
    return bare(h.get("etag"))


def send_patch(v: Vault, path: str, instruction: dict, if_match: str | None) -> str:
    headers = {"Content-Type": "application/json"}
    if if_match:
        headers["If-Match"] = as_tag(if_match)
    _, h, _ = v.request("PATCH", vpath(path), json.dumps(instruction), headers)
    return bare(h.get("etag"))


def run_query(v: Vault, logic: dict) -> list[dict]:
    _, _, b = v.request("POST", "/search/", json.dumps(logic),
                        {"Content-Type": "application/vnd.olrapi.jsonlogic+json"})
    return [r for r in json.loads(b) if r.get("result")]


def need_yes(args: argparse.Namespace, what: str) -> None:
    if not args.yes:
        die(f"{what} changes the operator's Obsidian window or files; add --yes only when the operator asked for it")


# ---- commands ---------------------------------------------------------------

def cmd_status(v: Vault, a: argparse.Namespace) -> None:
    info = json.loads(v.request("GET", "/")[2])
    print(f"vault: {v.root}")
    print(f"api: {v.base} authenticated={info.get('authenticated')} versions={info.get('versions')}")
    cert = info.get("certificateInfo") or {}
    if cert:
        print(f"certificate: {cert.get('validityDays', 0):.0f} days left, "
              f"regenerate recommended={cert.get('regenerateRecommended')}")
    api_root = set(json.loads(v.request("GET", "/vault/")[2]).get("files", []))
    disk_root = {p.name + ("/" if p.is_dir() else "") for p in v.root.iterdir() if not p.name.startswith(".")}
    same = bool(api_root) and api_root <= disk_root
    print("api serves this vault: " + ("yes" if same else f"CHECK (api={sorted(api_root)[:5]} disk={sorted(disk_root)[:5]})"))


def cmd_plugins(root: Path) -> None:
    obs = root / ".obsidian"
    load = lambda name, default: json.loads((obs / name).read_text()) if (obs / name).exists() else default  # noqa: E731
    enabled = load("community-plugins.json", [])
    for pid in enabled:
        folder = obs / "plugins" / pid
        man = json.loads((folder / "manifest.json").read_text()) if (folder / "manifest.json").exists() else {}
        state = "configured" if (folder / "data.json").exists() else "defaults"
        print(f"{pid:34} {man.get('version', '?'):9} {state:10} {man.get('name', '')}")
    core = load("core-plugins.json", {})
    print("core:", ", ".join(k for k, on in core.items() if on) if isinstance(core, dict) else ", ".join(core))
    installed = sorted(p.name for p in (obs / "plugins").iterdir() if p.is_dir()) if (obs / "plugins").exists() else []
    disabled = [p for p in installed if p not in enabled]
    if disabled:
        print("installed but disabled:", ", ".join(disabled))


def cmd_ls(v: Vault, a: argparse.Namespace) -> None:
    path = "/vault/" + (urllib.parse.quote(a.dir.strip("/")) + "/" if a.dir else "")
    for name in json.loads(v.request("GET", path)[2]).get("files", []):
        print(name)


def cmd_read(v: Vault, a: argparse.Namespace) -> None:
    accept = {"json": "application/vnd.olrapi.note+json",
              "map": "application/vnd.olrapi.document-map+json"}.get(a.format, "text/markdown")
    _, h, b = v.request("GET", vpath(a.path), headers={"Accept": accept})
    sys.stdout.write(b.decode())
    sys.stdout.flush()
    if a.format == "markdown":
        print(f"\nversion={bare(h.get('etag'))}", file=sys.stderr)


def cmd_version(v: Vault, a: argparse.Namespace) -> None:
    print(current_version(v, a.path))


def cmd_create(v: Vault, a: argparse.Namespace) -> None:
    try:
        _, h, _ = v.request("PUT", vpath(a.path), read_content(a),
                            {"Content-Type": "text/markdown", "If-None-Match": "*"})
    except ApiError as exc:
        if exc.status == 412:
            die(f"{a.path} already exists; refusing to overwrite (use write --if-match VERSION)", 3)
        raise
    print(f"created version={bare(h.get('etag'))}")


def cmd_write(v: Vault, a: argparse.Namespace) -> None:
    if not (a.if_match or a.force):
        die("overwriting needs --if-match VERSION (preferred) or --force")
    headers = {"Content-Type": "text/markdown"}
    if a.if_match:
        headers["If-Match"] = as_tag(a.if_match)
    _, h, _ = v.request("PUT", vpath(a.path), read_content(a), headers)
    print(f"written version={bare(h.get('etag'))}")


def cmd_insert(v: Vault, a: argparse.Namespace) -> None:
    content = read_content(a)
    if a.heading:
        instr = {"targetType": "heading", "target": heading(a.heading), "operation": a.cmd, "content": content}
        if a.once:
            instr["rejectIfContentPreexists"] = True
        if a.create_heading:
            instr["createTargetIfMissing"] = True
        print(f"{a.cmd}ed version={send_patch(v, a.path, instr, a.if_match)}")
        return
    if a.cmd != "append":
        die("prepend needs --heading")
    # POST appends bytes verbatim; start on a fresh paragraph so the text does
    # not merge into the note's last line.
    content = "\n" + content.strip("\n") + "\n"
    headers = {"Content-Type": "text/markdown"}
    if a.if_match:
        headers["If-Match"] = as_tag(a.if_match)
    if a.once:
        headers["Reject-If-Content-Preexists"] = "true"
    _, h, _ = v.request("POST", vpath(a.path), content, headers)
    print(f"appended version={bare(h.get('etag')) or current_version(v, a.path)}")


def cmd_set(v: Vault, a: argparse.Namespace) -> None:
    value = json.loads(a.value) if a.json else a.value
    instr = {"targetType": "frontmatter", "target": a.key, "operation": "replace",
             "value": value, "createTargetIfMissing": True}
    print(f"set version={send_patch(v, a.path, instr, a.if_match)}")


def cmd_patch(v: Vault, a: argparse.Namespace) -> None:
    raw = Path(a.instruction[1:]).read_text() if a.instruction.startswith("@") else a.instruction
    print(f"patched version={send_patch(v, a.path, json.loads(raw), a.if_match)}")


def cmd_move_heading(v: Vault, a: argparse.Namespace) -> None:
    instr = {"targetType": "heading", "target": heading(a.heading), "operation": "replace", "scope": "parent",
             "destination": {"parent": heading(a.to) if a.to else [], "place": a.place}}
    print(f"moved version={send_patch(v, a.path, instr, a.if_match)}")


def cmd_search(v: Vault, a: argparse.Namespace) -> None:
    query = urllib.parse.urlencode({"query": a.text, "contextLength": a.context})
    for hit in json.loads(v.request("POST", "/search/simple/?" + query)[2])[: a.max]:
        matches = hit.get("matches") or [{}]
        context = " ".join(str(matches[0].get("context", "")).split())[:120]
        print(f"{hit.get('filename')}\t{hit.get('score', 0):.2f}\t{context}")


def cmd_query(v: Vault, a: argparse.Namespace) -> None:
    raw = Path(a.logic[1:]).read_text() if a.logic.startswith("@") else a.logic
    for r in run_query(v, json.loads(raw)):
        print(r["filename"] if r["result"] is True else f"{r['filename']}\t{json.dumps(r['result'])}")


def cmd_where(v: Vault, a: argparse.Namespace) -> None:
    value = json.loads(a.value) if a.json else a.value
    cond: dict = {"==": [{"var": f"frontmatter.{a.key}"}, value]}
    if a.glob:
        cond = {"and": [cond, {"glob": [a.glob, {"var": "path"}]}]}
    for r in run_query(v, cond):
        print(r["filename"])


def cmd_tags(v: Vault, a: argparse.Namespace) -> None:
    data = json.loads(v.request("GET", "/tags/")[2])
    items = data.get("tags", data) if isinstance(data, dict) else data
    for item in items if isinstance(items, list) else [items]:
        if isinstance(item, dict):
            print(f"{item.get('name', item.get('tag'))}\t{item.get('count', '')}")
        else:
            print(item)


def cmd_commands(v: Vault, a: argparse.Namespace) -> None:
    for c in json.loads(v.request("GET", "/commands/")[2]).get("commands", []):
        line = f"{c['id']}\t{c.get('name', '')}"
        if not a.grep or a.grep.lower() in line.lower():
            print(line)


def cmd_run(v: Vault, a: argparse.Namespace) -> None:
    need_yes(a, "running an Obsidian command")
    v.request("POST", f"/commands/{urllib.parse.quote(a.command_id)}/")
    print(f"ran {a.command_id}")


def cmd_open(v: Vault, a: argparse.Namespace) -> None:
    need_yes(a, "opening a note")
    v.request("POST", "/open/" + urllib.parse.quote(a.path) + ("?newLeaf=true" if a.new_leaf else ""))
    print(f"opened {a.path}")


def cmd_active(v: Vault, a: argparse.Namespace) -> None:
    try:
        _, _, b = v.request("GET", "/active/", headers={"Accept": "application/vnd.olrapi.note+json"})
    except ApiError as exc:
        if exc.status == 404:
            print("(no active file)")
            return
        raise
    print(json.loads(b).get("path", ""))


def cmd_delete(v: Vault, a: argparse.Namespace) -> None:
    need_yes(a, "deleting a file")
    v.request("DELETE", vpath(a.path) + ("?permanent=true" if a.permanent else ""))
    print(f"deleted {a.path}{' permanently' if a.permanent else ' (to trash)'}")


def mcp_post(v: Vault, message: dict, sid: str | None = None) -> tuple[str | None, dict]:
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": MCP_VERSION}
    if sid:
        headers["Mcp-Session-Id"] = sid
    _, h, b = v.request("POST", "/mcp/", json.dumps(message), headers)
    text = b.decode(errors="replace")
    data = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
    payload = data[-1] if data else text
    return h.get("mcp-session-id"), (json.loads(payload) if payload.strip() else {})


def mcp_request(v: Vault, method: str, params: dict) -> dict:
    sid, _ = mcp_post(v, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": MCP_VERSION, "capabilities": {},
        "clientInfo": {"name": "hermes-obsidian-api", "version": "1.0"}}})
    try:
        mcp_post(v, {"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
        _, reply = mcp_post(v, {"jsonrpc": "2.0", "id": 2, "method": method, "params": params}, sid)
    finally:
        if sid:
            try:
                v.request("DELETE", "/mcp/", headers={"Mcp-Session-Id": sid, "MCP-Protocol-Version": MCP_VERSION})
            except ApiError:
                pass
    if "error" in reply:
        raise ApiError(0, f"MCP error: {reply['error']}")
    return reply.get("result", {})


def mcp_tool(v: Vault, tool: str, arguments: dict) -> str:
    result = mcp_request(v, "tools/call", {"name": tool, "arguments": arguments})
    text = "\n".join(item.get("text", json.dumps(item)) for item in result.get("content", []))
    if result.get("isError"):
        raise ApiError(0, f"{tool} failed: {text}")
    return text


def cmd_move(v: Vault, a: argparse.Namespace) -> None:
    need_yes(a, "moving a file")
    args = {"path": a.path, "destination": a.destination}
    if a.if_match:
        args["ifMatch"] = bare(a.if_match)
    print(mcp_tool(v, "vault_move", args) or f"moved {a.path} -> {a.destination}")


def cmd_mcp_tools(v: Vault, a: argparse.Namespace) -> None:
    for tool in mcp_request(v, "tools/list", {}).get("tools", []):
        if a.schema:
            if tool["name"] == a.schema:
                print(json.dumps(tool.get("inputSchema", {}), indent=1))
            continue
        required = ", ".join(tool.get("inputSchema", {}).get("required", []))
        summary = (tool.get("description") or "").strip().splitlines()[0][:90]
        print(f"{tool['name']}\t({required})\t{summary}")


def cmd_mcp_call(v: Vault, a: argparse.Namespace) -> None:
    print(mcp_tool(v, a.tool, json.loads(a.arguments)))


# ---- CLI ----------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--vault", help="vault name or path (default: $OBSIDIAN_VAULT_PATH or the open vault)")
    ap.add_argument("--insecure", action="store_true", help="skip TLS verification (plugin certificate missing)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name: str, func, help_text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=func)
        return p

    def content(p: argparse.ArgumentParser) -> None:
        p.add_argument("--text", help="content as an argument")
        p.add_argument("--file", help="content from a file, '-' for stdin")

    add("status", cmd_status, "server, auth, certificate and which vault the API serves")
    add("plugins", None, "enabled community/core plugins from the vault config (no API needed)")
    p = add("ls", cmd_ls, "list a vault folder"); p.add_argument("dir", nargs="?", default="")
    p = add("read", cmd_read, "print a note (version goes to stderr)"); p.add_argument("path")
    p.add_argument("--format", choices=("markdown", "json", "map"), default="markdown",
                   help="json = content+frontmatter+tags+links+version; map = headings/blocks/fields for PATCH")
    p = add("version", cmd_version, "print a note's current version token"); p.add_argument("path")
    p = add("create", cmd_create, "create a note; refuses to overwrite (If-None-Match: *)"); p.add_argument("path"); content(p)
    p = add("write", cmd_write, "overwrite a note (needs --if-match or --force)"); p.add_argument("path"); content(p)
    p.add_argument("--if-match"); p.add_argument("--force", action="store_true")
    for name in ("append", "prepend"):
        p = add(name, cmd_insert, f"{name} text to a heading section (or append to the end of the note)")
        p.add_argument("path"); content(p)
        p.add_argument("--heading", help="heading path, top level first, joined with '::' (e.g. 'Title::Q2. Who?')")
        p.add_argument("--if-match", help="version read before composing the change")
        p.add_argument("--once", action="store_true", help="fail with exit 4 if the text is already there")
        p.add_argument("--create-heading", action="store_true", help="create the heading if missing")
    p = add("set", cmd_set, "set a frontmatter field (created if missing)"); p.add_argument("path")
    p.add_argument("key"); p.add_argument("value"); p.add_argument("--json", action="store_true", help="value is JSON")
    p.add_argument("--if-match")
    p = add("patch", cmd_patch, "send a raw PATCH instruction (JSON or @file)"); p.add_argument("path")
    p.add_argument("instruction"); p.add_argument("--if-match")
    p = add("move-heading", cmd_move_heading, "move a heading section, text untouched, under another heading")
    p.add_argument("path"); p.add_argument("--heading", required=True); p.add_argument("--to", default="",
                   help="new parent heading path ('' = document root)")
    p.add_argument("--place", choices=("first", "last"), default="last"); p.add_argument("--if-match")
    p = add("search", cmd_search, "Obsidian simple text search"); p.add_argument("text")
    p.add_argument("--context", type=int, default=60); p.add_argument("--max", type=int, default=20)
    p = add("query", cmd_query, "JsonLogic query over note metadata (JSON or @file)"); p.add_argument("logic")
    p = add("where", cmd_where, "notes whose frontmatter KEY equals VALUE"); p.add_argument("key"); p.add_argument("value")
    p.add_argument("--glob", help="limit to paths matching this glob"); p.add_argument("--json", action="store_true")
    add("tags", cmd_tags, "all tags with counts")
    p = add("commands", cmd_commands, "list command ids"); p.add_argument("--grep")
    p = add("run", cmd_run, "execute an Obsidian command (needs --yes)"); p.add_argument("command_id")
    p.add_argument("--yes", action="store_true")
    p = add("open", cmd_open, "open a note in the Obsidian window (needs --yes)"); p.add_argument("path")
    p.add_argument("--new-leaf", action="store_true"); p.add_argument("--yes", action="store_true")
    add("active", cmd_active, "path of the note the operator has focused (content not printed)")
    p = add("delete", cmd_delete, "delete a file (needs --yes; trash unless --permanent)"); p.add_argument("path")
    p.add_argument("--permanent", action="store_true"); p.add_argument("--yes", action="store_true")
    p = add("move", cmd_move, "move/rename a file inside Obsidian via MCP vault_move (needs --yes)")
    p.add_argument("path"); p.add_argument("destination", help="new path; ending in '/' keeps the file name")
    p.add_argument("--if-match"); p.add_argument("--yes", action="store_true")
    p = add("mcp-tools", cmd_mcp_tools, "list the plugin's MCP tools"); p.add_argument("--schema", help="print one tool's input schema")
    p = add("mcp-call", cmd_mcp_call, "call an MCP tool with JSON arguments"); p.add_argument("tool"); p.add_argument("arguments")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = resolve_vault(args.vault)
    if args.cmd == "plugins":
        cmd_plugins(root)
        return 0
    vault = Vault(root, args.insecure)
    try:
        args.func(vault, args)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return {412: 3, 409: 4}.get(exc.status, 1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
