# heartbeat_console (backend)

FastAPI service for the Heartbeat Console. Reads the agent stores; writes only its own chat runs, themes and usage cache, and acts through `scripts/` on request.
See `../docs/BACKEND.md` for layout, run instructions and source heuristics,
and `../docs/API_CONTRACT.md` for the HTTP contract.

```bash
cd backend
uv sync
uv run pytest -q
uv run uvicorn heartbeat_console.app:app --host 127.0.0.1 --port 8787
```
