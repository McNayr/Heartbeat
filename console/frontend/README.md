# Heartbeat Console — frontend

Vite + React 19 + TypeScript + Tailwind v4 single-page app. See
`../docs/FRONTEND.md` for the stack, scripts, structure, fixture mode and
design tokens, and `../docs/API_CONTRACT.md` for the API shapes this app
codes against.

```bash
npm install
npm run dev:fixtures   # UI on http://127.0.0.1:5173 backed by src/fixtures
npm run dev            # same, proxied to a development backend on 127.0.0.1:8788 (start it as in ../docs/FRONTEND.md)
npm test -- --run      # vitest (jsdom)
npm run build          # tsc -b && vite build → dist/ (served by the backend)
```
