---
name: agent-llm-backends
description: Use when self-hosting an LLM for agents. Tool-calls first.
version: 0.1.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [llm, agents, self-hosting, ollama, cloud-gpu, tool-calling, api-keys]
---

# LLM Backends for Autonomous Agents

## When to Use

When picking and standing up the LLM backend — a hosted API key or a self-hosted
model on a rented GPU — that drives autonomous/agentic tooling.

## Gate first: a subscription is NOT an API key

A ChatGPT/Codex Plus or Claude Pro/Max SUBSCRIPTION is an OAuth login for the
official app/CLI, not an API key, and will NOT authenticate as
`OPENAI_API_KEY`/`ANTHROPIC_API_KEY` in third-party tools. API access is a
separate, separately-billed product (platform.openai.com / console.anthropic.com).
- Where these creds live locally: `~/.codex/auth.json`
  (`access_token`/`id_token`/`refresh_token` = OAuth) and
  `~/.claude/.credentials.json` (`sk-ant-oat…`/`ort…` = OAuth access+refresh,
  NOT a billable `sk-ant-api…` key).
- So before wiring any tool to "my Claude/OpenAI," confirm there's a real API
  key, not just a subscription. If only a subscription exists, the paths are:
  create a pay-as-you-go API key, or self-host (below).
- Never print a live key/token into chat (it can persist in history/backups);
  confirm WHERE it lives and show only a masked tail (derive it masked, never echo).

## Pick the host before you provision

- Confirm WHICH box is the backend. A user's "the VPS"/"the server" for an LLM
  may be their production self-hosted-services box, NOT the GPU box — the two
  coexist. "Burning credits" names a rented on-demand GPU instance (bills while
  it exists), distinct from a fixed-cost services VPS. SSH into the exact host
  from the connection details and read its specs before assessing or installing.
- A model needs headroom the box may not have. Before installing Ollama, check a
  GPU is present (`nvidia-smi`) and free VRAM/RAM ≥ the model's on-disk size. A
  no-GPU box, or one already RAM-saturated and swapping while running production
  containers (Matrix, Vaultwarden, DBs…), cannot host a model: an LLM there
  OOM-kills the live services and crawls at a few tok/s on CPU. Put the model
  where the GPU is, not where it's convenient.

## Model selection — rank by what an agent needs

1. tool-calling reliability, 2. instruction-following + agentic reasoning,
3. long context, 4. low refusals on authorized work, 5. coding/CLI fluency.
"Uncensored" is #4, not #1.
- Abliteration (zeroing the refusal direction) degrades instruction-following and
  especially tool-call/structured-output reliability — the exact capability an
  agent depends on. Don't reach for a crudely abliterated general model for
  agentic work.
- For security red/blue work where stock models refuse authorized offensive
  tasks, prefer a SECURITY-DOMAIN model (e.g. WhiteRabbitNeo/DeepHat — a code-base
  fine-tune with improved tool-calling) over a hacked general one: it keeps the
  agentic strength AND won't refuse.
- Size the model to the GPU VRAM, and don't judge the whole self-hosting approach
  on a too-small model — a 7B failing a task a 32B passes is a false negative on
  self-hosting, not on the idea.

## Serving with Ollama — agentic gotchas

- Default context is ~4K. Agents accumulate long state and silently truncate at
  it. Raise it: systemd override `Environment="OLLAMA_CONTEXT_LENGTH=32768"`, or
  per-model `num_ctx`.
- Ollama has NO auth, and its unauthenticated `/api/pull` is also an SSRF sink
  (the server can be driven to fetch attacker URLs). Never expose port 11434 to
  the public internet: default-deny the box's firewall (ufw: deny incoming, allow
  SSH, allow only the tailnet interface) — not merely leave the port unpublished —
  and reach it over an SSH tunnel or a private tailnet. Exposed = an open LLM
  anyone can run up your bill on.
- It serves an OpenAI-compatible API at `/v1`; point the agent's
  OpenAI-compatible provider there (model = the pulled tag; api key = any
  non-empty string, Ollama ignores it).
- Point the agent at Ollama by IP, not hostname: its DNS-rebinding guard 403s a
  request whose Host header is a name (a docker service name, a tailnet name) but
  allows a bare IP, so `http://ollama-box:11434/v1` fails where
  `http://<container-ip>:11434/v1` works. Put the resolved IP in the base URL (or
  widen `OLLAMA_HOST`/allowed origins).
- A raw `hf.co/<repo>-GGUF` pull may lack a chat/tool template → broken
  tool-calling. Prefer a GGUF that carries the tool template (Qwen2.5-based
  models do) or a published model with the template.

## Rented cloud GPU — cost model

- On-demand GPU bills continuously while the instance EXISTS, even idle;
  destroying the instance is the only way to stop charges. Work in
  "spin up → run → destroy" bursts, not always-on.
- A small prepaid credit allowance is a few GPU-hours, not an always-on box;
  24/7 self-hosting is a deliberate monthly spend — price it before promising it.
- Minimize billed setup time (a provisioning script, or a template with the stack
  pre-installed). The clock starts at instance creation.
- Private link to the agent host: bind the server to localhost, then SSH-tunnel
  or tailnet it to where the agent runs — never public.
- Settle how you will REACH the box before it exists — the meter starts at
  creation and an auth dead-end burns it on the clock. A provider's deploy-time
  SSH-key field often does not end up effective on the GPU image (or a different
  key does), so logins fail with `Permission denied (publickey)` while you debug
  billed. Confirm up front that the key you hold is the one the box accepts, or
  skip SSH entirely with a Tailscale auth key so the box joins your tailnet on
  boot and you reach it by tailnet IP. Verify reachability, THEN provision.
- From a dockerized agent, a small SSH port-forwarding sidecar on the agent's
  docker network (a local port mapped to the box's Ollama port) reaches the box
  container-to-container and auto-reconnects, avoiding a host-level tunnel.

## Access

For SSH/console access to the GPU box and key troubleshooting, see the
`ssh-remote-access` skill.
