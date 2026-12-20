---
name: python-urllib-offline-probing
description: Use when testing urllib code offline. Fake the connection.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [python, urllib, testing, review, offline, py314]
    related_skills: [systematic-debugging, requesting-code-review]
---

# Probing urllib / text-rule code offline on Python 3.12-3.14

## When to Use

Use this when you review or test code that posts with `urllib.request` (webhooks, ntfy, alert
sinks) or rewrites text, with no network, and every probe must hold on Python 3.12 through 3.14.

## Rules

- Drive the code's real opener (`build_opener(...)`) end to end and swap only the connection:
  patch `http.client.HTTPConnection`/`HTTPSConnection` (or the handler's `http_class`) with a
  fake that records host, tunnel, method, URL and headers and returns a canned response. The
  redirect, proxy and error handlers then run for real. Why: a stubbed `urlopen` skips them.
- A fake connection that doesn't subclass `HTTPConnection` needs
  `_get_content_length = staticmethod(http.client.HTTPConnection._get_content_length)`.
  Why: `AbstractHTTPHandler.do_request_` calls it on the class, so it's an AttributeError.
- `build_opener` always adds `ProxyHandler`, which reads `http_proxy`/`https_proxy` at build
  time, and `no_proxy` unset means even `localhost` goes through the proxy. Probe any
  "http only to loopback" rule with `http_proxy` set. Why: the request, and its Authorization
  header, go in cleartext to the proxy. Use `ProxyHandler({})` to keep loopback on the host.
- Validate the host the connection will use, not `urlsplit(url).hostname`. Why: `hostname`
  drops userinfo, but `Request.host` keeps it, so `http://x;@127.0.0.1/` passes a loopback
  check while `http.client` resolves `'x;@127.0.0.1'` by name. Refuse userinfo outright.
  Also, `urlsplit` raises its own ValueError for a non-ASCII netloc that NFKC folds into a
  delimiter, and that message echoes the netloc, userinfo included.
- To list decimal signals on 3.14, write them out (Clamped, DivisionByZero, Inexact,
  InvalidOperation, Overflow, Rounded, Subnormal, Underflow, FloatOperation).
  Why: `Context(traps=list(Context().flags))` raises `ValueError: invalid signal dict` there.
- On 3.14, close every `urllib.error.HTTPError`, including one built with `fp=None`, and never
  keep one as a module-level `parametrize` value. Why: its base class is a tempfile wrapper
  that warns `ResourceWarning: Implicitly cleaning up <HTTPError ...>` when deallocated, and
  under `-W error` focused runs then print "Exception ignored" at exit, though exit status stays 0.
- Run leak checks (token pieces in str, repr, args, tracebacks, logs, stderr) inside the probe,
  as substring tests on the bytes. Why: Hermes masks secret-looking strings in tool output, so
  eyeballing a result can't show a leak, and can't show that a test is vacuous.
- Time things with `$(( ($(date +%s%N) - start) / 1000000 ))` ms. Why: `bc` may be missing.

## Probe hygiene

- Keep one script per question, writing to `<prefix>-<name>.out`, and use a runner that runs
  each Python's venv, records `exit=` and wall time, and writes as it goes. A laptop sleeping
  mid-run then loses nothing.
- For mutation spot-checks, mutate a scratch copy only. Assert that each snippet occurs
  exactly once, run the test file with `-x` under `timeout -k 5 90`, restore the file after
  every mutant, and re-run the restored copy at the end. Why: a non-daemon-thread mutant
  hangs at exit, and the timeout's rc=124 still shows which test failed.
