# Frontend

Single-page command center in `frontend/`, built against `docs/API_CONTRACT.md`.
The backend serves `frontend/dist` at `/` and the API at `/api`; the SPA uses a
hash router so no server-side routing is needed.

## Stack

| Piece | Choice | Why |
| --- | --- | --- |
| Build | Vite 8 + `@vitejs/plugin-react`, TypeScript 7 (`tsc -b`) | create-vite default; fast HMR |
| UI | React 19, Tailwind v4 (`@tailwindcss/vite`, `@theme` tokens in `src/index.css`) | no config file, tokens as CSS vars |
| Routing | `react-router` 8, `HashRouter` (routes in `src/App.tsx`) | works from `file://`-style static hosting |
| Data | `@tanstack/react-query` 5 — 5 s polling, SSE invalidation | contract says poll ≥ 5 s when Herdr events are unavailable |
| Map | `@xyflow/react` 12 (canvas, custom nodes/edges) + `d3-force` (radial layout, computed once, deterministic) | one graph lib, no runtime layout thrash |
| Markdown | `react-markdown` + `remark-gfm` | handoff files use GFM tables/checkboxes |
| Icons | `lucide-react` | |
| Tests | vitest 4 + jsdom + Testing Library (+ user-event) | |
| Lint | oxlint (template default) | warnings only (fast-refresh notes on provider files) |

Fonts are a system stack (`Inter` if installed → system-ui; mono: JetBrains
Mono → ui-monospace). No network fonts, no analytics, no external requests.

## Scripts (`cd frontend`)

```bash
npm install
npm run dev            # http://127.0.0.1:5173, /api proxied to a development backend on 127.0.0.1:8788 (below)
npm run dev:fixtures   # same, but VITE_USE_FIXTURES=1 → served from src/fixtures
npm test -- --run      # vitest (jsdom)
npm run typecheck      # tsc -b
npm run lint           # oxlint
npm run build          # tsc -b && vite build → frontend/dist (served by the backend)
npm run preview        # serve dist on 127.0.0.1:4173
```

Dev servers bind `127.0.0.1` only (`vite.config.ts` `server.host`).

`npm run dev` and `npm run preview` need a second Console that trusts their ports. Start it from the repo root:

```bash
HEARTBEAT_CONSOLE_PORT=8788 HEARTBEAT_CONSOLE_DEV_PORTS=5173,4173 HEARTBEAT_CONSOLE_BRIDGE=none HEARTBEAT_CONSOLE_CHAT_RUNS_DIR= scripts/dev.sh --reload
```

- The live Console (8787) refuses pages on the Vite ports (`host_not_allowed` or `origin_not_allowed`). Do not set
  `HEARTBEAT_CONSOLE_DEV_PORTS` for it, and do not point Vite at it.
- This second Console reads the same real data, and its buttons act on it. `HEARTBEAT_CONSOLE_BRIDGE=none` turns only
  the chat off; leave it out to chat.
- Always keep the empty `HEARTBEAT_CONSOLE_CHAT_RUNS_DIR=`, also to chat: this Console then keeps its chat runs in memory
  only. Without it, one that starts while the live Console is down takes over the live chat runs.
- `HEARTBEAT_CONSOLE_DEV_BACKEND=http://127.0.0.1:<port>` points Vite at another backend. If Vite takes another port
  because 5173 is in use, name that port in `HEARTBEAT_CONSOLE_DEV_PORTS`.
- `npm run dev:fixtures` needs no backend.

## Structure

```
frontend/
  index.html, vite.config.ts, tsconfig*.json, package.json
  public/icon.svg                      favicon (the unused template favicon.svg and icons.svg were removed)
  screenshots/                         browser captures (git-ignored, regenerated)
  src/
    main.tsx, App.tsx                  providers (QueryClient, LiveProvider, UiProvider) + routes
    index.css                          Tailwind import, @theme tokens, base (element rules in @layer base, so utilities on buttons win), utilities, markdown, xyflow overrides
    api/
      types.ts                         mirrors docs/API_CONTRACT.md v1
      client.ts                        typed fetchers per endpoint, ApiError, normalisers, fixture mode
      queries.ts                       react-query hooks + query keys (qk)
      events.ts                        EventSource subscription for /api/events
    fixtures/                          *.json per endpoint + index.ts (fixture router + fixtureFetch)
    state/
      ui.tsx                           search text, selected project, selected agent, panel close
      live.tsx                         SSE connection state → effective poll interval
    lib/
      layout.ts                        buildGraph(): hub + radial rings via d3-force
      status.ts                        status → colour/label tones; board column order; autonomy names
      search.ts, board.ts, time.ts, cn.ts
    components/
      shell/                           Shell (hotkeys, drawer mount), LeftRail (nav), StatusStrip (health dots, search, live badge)
      ui/                              Chip/Kbd, Tabs (ARIA tablist), SidePanel/Section/KeyValue, EmptyState/LoadingState/ErrorState, Markdown
      map/ProjectMap.tsx               React Flow canvas, ProjectNode/HubNode, RadialEdge, legend, fit button
      drawer/ContextDrawer.tsx         project drawer: Overview | Context (markdown) | Git
      agents/AgentDetailPanel.tsx      agent drawer with role-coloured transcript tail
      usage/                           WindowSelector (1/7/30/90 d radiogroup), StackedBars (per-day stack by model, CSS columns),
                                       UsageTable (model × provider × store), BreakdownList (source / profile), RateLimitGauges,
                                       format.ts (fmtTokens/fmtUsd/dayRange/buildColumns/modelOrder…), useUsage.ts (query hook)
      lanes/                           lanes.ts (useLanes, useLaneActions, laneSections, labels), LaneRow.tsx (one lane)
      office/                          office.ts (words, colours, planFloor, buildOrg, useOfficeActions), Figure.tsx (inline SVG
                                       people and furniture), OfficeFloor.tsx (rooms, seats, lobby, legend, ticker),
                                       EmployeeCard.tsx (card, Fire dialog, approval and vacancy panels), OrgChart.tsx
                                       (org chart, former staff), office.css (floor plan, poses, motion)
    views/                             MapView, ProjectsView, AgentsView, OfficeView, BoardView, ChatView, UsageView, LanesView, ActivityView
    test/                              setup.ts (jsdom shims for xyflow), utils.tsx (mockFetch, renderApp), *.test.*
```

## Views

An address with capitals or a trailing slash (`#/Map`, `#/team/`) is replaced by its clean form, keeping the query.

1. **Map** (`1`) — centre hub "Heartbeat" (mode + project count); one node per
   project on rings by priority tier (P1–3 inner, P4–8, P9+, unranked, paused
   outer). Node size = priority, colour = status (active green / unranked amber
   / paused slate), outer ring thickness = autonomy level, red badge = the
   project's blocked cards on any board, without staff jobs (`N+` or `?` while a board is unread). Hover →
   tooltip (mission, autonomy, review age, branch); click → Context Drawer.
   Search dims non-matching nodes. Pan on drag/scroll, pinch to zoom, fit button.
   `useFitOnResize` (in `ProjectMap.tsx`) calls React Flow `fitView({ padding: 0.12 })`
   one frame after mount, after the node count changes and on every `ResizeObserver`
   tick of the map container — the `fitView` prop alone fits once at init with
   whatever size the container had, which left the graph small in the top-left at
   1440×900. Node positions (radial layout) are never recomputed by a fit.
2. **Projects** (`2`) — card grid sorted by priority (unranked after ranked,
   paused last); filter tabs All/Active/Unranked/Paused; global search; same drawer.
3. **Team** (`3`, `#/team?pane=`) — who is doing what. Sections **Office floor** (`office`, the first one; see 9),
   **Sessions** (`sessions`), **Tool calls** (`tools`) and **History** (`history`: system checks, check-ins and tests, and the team feed).
   `#/agents`, `#/office` and `#/activity?view=agents` redirect here and keep their query.
   **Sessions** has tabs All runs | Herdr | Hermes | Claude Code | Codex | Antigravity, with counts and an
   availability dot; rows with state chips (`working/blocked/done/idle/unknown/error`,
   `active/ended`, `running/stopped`), relative times (absolute on hover); click →
   detail panel with facts + transcript tail (monospace, role-coloured: user
   indigo, assistant green bar, tool amber, system grey). Unavailable sources get
   a designed state with the concrete fix (e.g. "Herdr not running" + `hc server
   status` / `hc ls`).
   The **Herdr** tab carries a backend chip (`data-testid="herdr-backend"`: `hc` =
   herdr-core, the runtime behind herdr-app; `legacy` = the old `herdr` server) and
   lists **every terminal/pane**, not only detected agents: columns terminal ·
   status · where · pane · cwd · program · last output · active. Each row has
   `data-role` (`agent` = a coding agent runs there, `pane` = anything else, shown as
   a chip), `data-backend` and `data-lifecycle` (`finished` hc terminals are dimmed
   with a `finished` chip); the status chip (`data-testid="herdr-state"`) is hc's
   reported OSC 7501 status or `unknown` when none is reported (nothing is guessed
   from the screen). The detail panel shows Row,
   Backend, Kind, Program, Status, Lifecycle, Where, Parent, Children, Started /
   Last active, Cwd, Terminal id (hc) or Workspace / Pane id (legacy); the
   transcript tail is the visible screen (hc) or the recent pane output (legacy).
4. **Work** (`4`, `#/work?pane=`) — what is being built and what got done. Jobs that need your verdict sit on top
   (the only list of them; the office floor links to it). Sections **Board** (`board`, the first one),
   **Finished today** (`finished`) and **Next up** (`next`). `#/board` redirects here and keeps its query.
   The **Board** section has columns todo/ready/running/blocked/review/done (extra
   statuses such as scheduled/triage/archived are appended as dimmed columns);
   cards show title, summary, assignee, P-level, board slug, updated. Blocked
   column and cards use the attention colour; the rail badge shows the blocked count.
5. **Chat** (`5`) — message list (assistant replies rendered as markdown),
   composer (Enter sends, Shift+Enter newline), session id chip from the last
   `POST /api/chat`. The view reads `health.sources.orchestrator` (additive, via
   `useHealth`): `false` → the "Orchestrator not configured yet" banner
   (`data-testid="chat-unconfigured"`, text names `GET /api/health`) and a disabled
   composer **before any send**; `true` → composer enabled; absent → nothing is
   assumed and the 503 path decides. A 503 on send shows the same banner (text
   names `POST /api/chat`) and disables the composer until Retry or until a later
   health poll reports `orchestrator: true`. `aria-label="Chat view"` carries
   `data-orchestrator` = `unconfigured | ready | unknown`.

   Since 2026-11-19 (`docs/specs/2026-11-19-chat-history-activity-design.md`):
   - **Sidebar:** New chat, then every chat from `GET /api/chat/sessions`, working chats first.
   - **Working bar:** Idle; Working (an animated bar, "Working · N s · Command: …", and Stop); "Waiting for your
     approval" in amber; "Stopping…".
   - **Live bubble:** the last 3 steps, then "N earlier steps · See all", which links to the chat's steps (see 8).
   - **State:** turns go through `POST /api/chat/runs` and live in `ChatProvider` (`state/chat.tsx`, above the
     routes). Leaving the page or reloading keeps the chat; the open chat is in `localStorage` `hb.chat.session`,
     and a running turn re-attaches through `GET /api/chat/runs/{id}/events?after=N`.
   - **Busy chat:** a message sent while the chat works joins its queue (`QueuePanel`) and waits its turn.
   - **Fallback:** a backend without the Runs API (501/404/405) falls back to `POST /api/chat/stream`.
   - **Rail and title:** while any turn runs, the browser title starts with "● ", and the rail marks Chat
     (accent, or amber while waiting for an approval).
   - **Auto check:** only a click on a chat in the sidebar (`openFromSidebar`) starts it.
     - It reads the chat's `subject` and lane, and shows `SubjectCard` above the messages.
     - It sends one "Auto check: …" turn through `send`, unless the chat is working, was checked in the last
       5 minutes, or has no project or no Hermes running (`components/chat/autoCheck.ts`).
     - Such turns render as an "Auto check · time" chip that expands to the full text.
8. **Chat steps** (`8`, `#/chat/steps?session=&run=`; `#/activity` redirects here) shows each step the orchestrator took in a chat:
   - A chat picker and the run's status sit on top; the page opens on the active run, else the open chat.
   - There is one block per turn, with the user's message and its steps. A step row shows the time, the plain tool
     name, the label, the duration and an ok / error / running mark.
   - Clicking a step shows its result (a terminal result reads as its output).
   - Notes are muted lines, and helpers have rows of their own.
   - Live steps come from the provider and past turns from `GET /api/chat/sessions/{id}`. It follows the newest
     step only while scrolled to the bottom.
6. **Usage** (`6`, `#/usage?days=N`) — `GET /api/usage` over a 1 / 7 / 30 / 90-day window
   (`role="radiogroup"` "Window", kept in the hash query string, default 7). KPI cards:
   tokens on the window's last day (from `by_day`, with that day's estimated cost), tokens in
   the window (in / out / cache read), estimated cost (`n/a` when nothing is priced; "N sessions
   without pricing"), API calls (sessions · reasoning tokens). "Tokens per day": stacked
   columns per local day by model (hand-rolled flex/CSS, no chart dependency; one column for
   every day of the window incl. empty ones, `data-testid="chart-day"` / `chart-segment`,
   legend, labels thinned to every 5th/10th day on 30/90-day windows, tooltips with tokens and
   cost). Rate-limit gauges (Anthropic weekly, Codex 5 h + weekly): used %, reset relative +
   absolute on hover, `plan`/`band`/`stale` chips (`data-testid="gauge-anthropic|codex"`,
   `data-pct`, `data-band`; bar colour green → amber ≥ 75 % → attention ≥ 95 %); hermes-bag
   failure → "Rate limits unavailable" with the command to run (`data-testid="rate-limits-unavailable"`).
   Table by model × provider × store (`data-testid="usage-model-row"`, `data-source`) with
   the last 7 days against the week before and tokens per result (both per model, over all stores),
   sessions, total, est. cost (`n/a` for Claude Code / Codex —
   never invented) and share bar; calls and tokens by kind are in the records the stat tiles open; then "By source" (store chip + Hermes platform, e.g.
   `Hermes · subagent`) and "By Hermes profile" lists, both titled with the window's dates (`data-testid="usage-by-source|profile"`,
   rows `breakdown-row`). Designed states: no stores found (`stores` all false, names the three
   paths), empty window (names the stores found, selector stays reachable), loading, error.
   Model colours come from the console tokens (accent, cyan, green, amber, violet…) in share
   order; the hot attention red is reserved for exhausted rate limits.
7. **Lanes** (`7`, `#/projects?pane=lanes`, added 2026-11-19) — `GET /api/lanes` (`useLanes` in
   `components/lanes/lanes.ts`, 5 s polling: no live event refreshes lanes yet). Header counts
   (lanes shown · need you · working); sections **Needs you** (state blocked or error), **Lanes**
   (by portfolio priority, side lanes under their project), **Other lanes** (unattached
   checkpoints), **Quiet** (collapsed names), **Spaces with no lane**. A row (`LaneRow.tsx`):
   state dot, name + lane slug for side/unattached lanes, priority, space chip (match as
   tooltip) or "no space", terminal chips (`t1m · hermes · working`), "saved N ago" with blocker
   / card / job counts, the next step clamped to two lines (click: the whole step, the active
   task and the blockers), and the Resume button labelled by `resume.action` (Show / Open
   session / Create space; disabled with the hint when null) plus "New session" (`new: true`)
   when the lane has an agent and a project home. `api.resumeLane` posts to
   `/api/lanes/{key}/resume` and returns the script's result object for every status; its
   `message` stays on the row (error styling when `ok` is false). In fixture mode resume answers
   a canned dry-run result.
9. **Office floor** (`9`, `#/team?pane=office`, added 2026-12-26; a section of Team with no rail item of its own;
   `#/office` redirects here) — the operator's company, Your Company, as an office floor seen from above. Data: `GET /api/office`
   (`useOffice`, polled like the other live views and invalidated by the `agents` and `board` events, because the
   office joins the live agents and the dispatch jobs). Drawn with DOM, `components/office/office.css` and inline SVG
   (`Figure.tsx`): no canvas, no image files, no new dependency. Header: company name, plain counts (people on staff,
   working, waiting for you, to review, with a problem, paused, empty seats), tabs **Floor | Org chart | Former staff**.
   Under it, one link to Work when jobs need your decision, and a note when that could not be checked. If the office
   cannot be read at all, it says so and offers **Try again**.
   - **Floor** (`OfficeFloor.tsx`): the rooms in API order as walled areas on a tiled floor (`flex-wrap`, so the Tab
     order follows the rooms): Boardroom (one long table), Office of the CEO (the "CEO (you)" desk and the Chief of
     Staff), the departments, the Breakroom (coffee machine, sofa) and a **Lobby** strip for `visitors`. A room sign
     shows the name, "Led by …" and, on hover or focus of its info button, `room.description` (`role="tooltip"`);
     project chips fold after three. Every person is a `<button data-testid="office-character">` labelled with name,
     title, status in words and activity ("Parker Reed, Frontend Developer: working. Editing …"). Poses by `status`:
     working types (hands and screen move), blocked raises a hand under a bouncing amber "!" (a button of its own that
     opens the approval panel), done leans back under a blue check, error gets a red flag, idle sits dimmed, paused
     sits on the breakroom sofa while their desk shows a "Paused" plate. Vacancies are dashed desks ("Vacant: <title>";
     click: the bench candidates and "hiring is done by asking the Chief of Staff", no hire button). A legend explains
     the poses; a one-line ticker scrolls the newest `events` first (it stops on hover or focus). Animations move
     transform/opacity only; one `prefers-reduced-motion` block in `office.css` stops all of them and turns the ticker
     into a line you scroll. The global search dims the people who do not match.
   - **Employee card** (`EmployeeCard.tsx`, a `SidePanel`): status and level chips; Right now; for a raised hand the
     prompt (description, the command in a code block, and `ApprovalControls`, which posts
     `POST /api/agents/{terminal}/approval` with the activity as `expect`; a question or a sign-in only says what they
     wait for); Current job (task, project, state, runtime, mode, started, finished) with the verdict on a `done` job
     ("Accept the result", "Send back for rework" with an optional note; an `error` job offers only the rework;
     `POST /api/office/jobs/{name}/review`; no override button; when `unread` names `ledger`, the words above the
     buttons only warn that the verdict may be refused until the records are repaired) and the job's live screen through
     `useAgentDetail('herdr', agent_id)`; Scorecard ("X of N finished jobs", "Too early to judge: about N finished jobs
     are needed." until `judge_after`, rates or "—", tokens "not measured yet", "This informs your judgment; nothing
     happens automatically."); Your decisions (Pause or Resume, Fire…); About (title, level, department, reports to,
     persona file, model, hired). **Fire…** opens a dialog: what will happen, "Stop their running job now"
     (`stop_live`), a required reason of 1–500 characters (the red confirm stays disabled until then), and for the
     orchestrator (`agent_kind: profile`) a note that the chat keeps working. Every action (`useOfficeActions` in
     `office.ts`) shows the result's `message` (any status: 400/404/409/502/504 carry the same body; failures in the
     attention colour) and refetches the office.
   - **Org chart** (`OrgChart.tsx`): a nested `<ul>` under "CEO (you)": the Chief of Staff and the division heads,
     then everyone by `reports_to_seat`, vacancies in their place; the Board apart as "Board of Directors (advises the
     CEO)". Each person has a status dot and opens the same card.
   - **Former staff**: alumni newest first with title, date left, reason and persona file; "Nobody has been let go."
     when there are none.
   - `configured: false` → the "Start my company" form, unless `can_start` is `false` (the roster could not be read):
     then "Could not read your company" with the `setup_hint` (its `commands` shown as code). In fixture mode
     `GET /api/office` answers `fixtures/office.json` and the fire / pause / resume / review POSTs answer canned
     "Fixture mode: nothing was changed." results (or the usual 400 / 404 / 409).

**Today** (`0`, `#/`) and **Vault** (`v`, `#/vault`) are on the rail (`components/shell/LeftRail.tsx`); this file has no section for them yet.

Shell: left rail nav (`aria-label="Primary"`, keys 0–7 and v; 8 and 9 open the chat steps and the office floor), top status strip with
one health dot per source from `/api/health` (`data-state` ok/down/pending/offline),
mode chip, live/poll/fixtures indicator, search (`/` focuses, Esc clears).
Esc also closes open panels. Drawer widths 480/520 px, clamped on small screens;
layout holds down to ~900 px (source labels collapse to dots below `lg`).

## Data flow, fixtures and live updates

- `api/client.ts` prefixes every path with `import.meta.env.VITE_API_BASE ?? ''`
  (same origin in production). Non-2xx → `ApiError { status, body, path }`.
- **Fixture mode**: `VITE_USE_FIXTURES=1` makes `request()` resolve against
  `src/fixtures/index.ts` (`resolveFixture(method, path)`) instead of fetching.
  The same router backs `fixtureFetch`, which tests stub into `globalThis.fetch`
  — so tests exercise the real client/parsing path. `POST /api/chat` returns 503
  in fixture mode on purpose (the designed state). The status strip shows a
  yellow "fixtures" flag while this is on.
- `src/fixtures/*.json` are hand-written samples that cover every endpoint and
  every designed state (Herdr down, Herdr live with working/blocked/done/idle
  agents, kanban extra statuses, …). The backend author's real captures live in
  `docs/reference/fixtures/` and are cross-checked by
  `src/api/contract-fixtures.test.tsx` (counts are not hard-coded).
- **Live updates**: `LiveProvider` opens `EventSource('/api/events')` and on
  `agents|board|portfolio|chat` events invalidates the matching query key (`agents` and `board` also invalidate
  `['office']`). While the
  stream is open polling relaxes to 30 s; otherwise every query polls at 5 s
  (`portfolio` at 15 s). No EventSource in fixture mode.
- Query keys: `['health']`, `['portfolio']`, `['project', slug]`,
  `['project', slug, 'context']`, `['agents']`, `['agents', source, id]`, `['board']`, `['office']`,
  `['usage', days]` (`useUsage` in `components/usage/useUsage.ts`; 30 s stale time and a
  ≥ 30 s refetch, matching the backend's 30 s cache; not SSE-invalidated).

## Design tokens

Colour values per theme and mode are in `src/themes/themes.css`; `src/index.css` `@theme` names them (`transparent` there) and sets the fonts and radii.

Utilities: `glass`, `glass-strong` (translucent panels with blur), `text-micro`
(uppercase 10.5 px labels), `clamp-2/3`. Motion: 150–250 ms, `hb-slide-in-right`
for panels, `hb-fade-up` for content, `hb-pulse` for live dots; everything is
disabled under `prefers-reduced-motion`. Focus: 2 px accent `:focus-visible` ring.

## Tests

`npm run test:run` → 65 test files at the batch15 merge (`9fa71e9`; the number moves as tests are added; jsdom; the list below names the main files):

- `api/client.test.ts` — portfolio parse + sort, 503 `ApiError`, fixture mode bypasses fetch, `VITE_API_BASE` prefix, agents/board normalisers, transcript parse, stable sort.
- `api/usage-client.test.ts` — `api.usage(days)` hits `/api/usage?days=N` (default 7) and parses the fixture; `normalizeUsage` fills missing lists, derives `tokens_total`, keeps unknown costs `null`.
- `api/contract-fixtures.test.tsx` — backend reference fixtures through normalisers, layout and the Map/Agents views.
- `lib/lib.test.ts` — graph (N+1 nodes, N edges, deterministic, ring distance, sizes), relative time.
- `views/MapProjects.test.tsx` — Map renders N nodes + hub, click opens drawer (Overview), blocked badge from board, Projects grid order, Context tab renders markdown (headings/table, no raw `#`), Git tab commits, status filter, `fitView` runs on mount and again when the map container's `ResizeObserver` fires (the real `useReactFlow().fitView` is wrapped by a spy via `vi.mock('@xyflow/react')`).
- `views/AgentsBoardChat.test.tsx` — tab switching + rows per source, Herdr unavailable state (both backends down, `hc server status` hint, no backend chip), Herdr live rows (state chips per row, `agent`/`pane` role chips, `data-backend`/`data-lifecycle`, `hc` backend chip in the tab, finished terminal dimmed, hc facts in the detail panel incl. "no status reported" and children), plain-pane detail, detail panel transcript roles + close, board column grouping/extra columns/attention, board unavailable, chat gated by `health.sources.orchestrator` (false → banner + disabled composer before any send; true → enabled), chat 503 banner + disabled composer, chat success path.
- `components/shell/Shell.test.tsx` — health dots per source, hotkeys 1–5, `/` focus, typing does not switch views, Esc clears.
- `views/Usage.test.tsx` — KPI cards + model table from `fixtures/usage.json` (Codex cost `n/a`), source/profile breakdowns, chart has one column per window day + legend, window selector refetches `?days=30` and marks the active radio, "No usage stores found" / "No usage in the last 7 days" states, rate-limit gauges (`data-pct`, reset text, `stale`, `data-band`), unavailable rate limits name the hermes-bag command, rail key `6` reaches `#/usage`.
- `views/Office.test.tsx` — the eight rooms, 29 people, the empty seat, the CEO desk and the lobby from `fixtures/office.json`; the button label per status (working, waiting, finished, problem, paused, idle, vacant, the raised hand) and Robin's sofa seat plus "Paused" desk; Tab order by room, the room tooltip, the project fold; legend and ticker order; the card (job, live screen, scorecard with "Too early to judge" and dashes; Esc closes it and the focus goes back to the person); Fire (confirm disabled until a reason, then `{reason, stop_live: false}` to `/api/office/staff/parker-reed/fire`; `stop_live: true` and the orchestrator note for Avery; a 502 stays in the dialog); Pause / Resume POSTs; a 409 as an alert; Accept on Morgan Hale's done job (`{verdict: 'accept'}` to `/api/office/jobs/bag-review-77d1/review`, no override button) and rework-only with a note on Shiloh's error job; the raised hand's command and four answers (posted with the activity) and a question without answers; the vacancy panel; the org chart nesting (Parker under Morgan under Logan under the CEO, the vacancy under Cameron, the Board apart); former staff and its empty state; `configured: false`; rail key `9`. `api/contract-fixtures.test.tsx` checks the office fixture's shapes and fixture routes too, and any `docs/reference/fixtures/office*.json` the backend captures.
- `views/Lanes.test.tsx` — rail key `7` reaches `#/projects?pane=lanes`; sections and their order, header counts (exact text), quiet collapse/expand, spaces with no lane (ambiguous ones name their candidates), row chips and counts, the next-step clamp (`clamp-2` without `block`) and its expansion, Resume / New session bodies and result messages (409/503 as errors, unreachable backend), disabled Resume for a null action, empty / error / Herdr-window-down states.
- `test/debug.test.ts` — guards the jsdom shims xyflow needs (`ResizeObserver`, `DOMMatrixReadOnly`, `UIEvent.view`).

`src/test/setup.ts` holds the xyflow jsdom shims; nodes are not draggable and
carry the `nopan` class, so clicking a node never starts a d3 pan gesture.

## Contract requests (status 2026-11-06 evening)

- ✅ `GET /api/health` `sources.orchestrator: bool` — implemented (additive) and consumed by the Chat view.
- ✅ `GET /api/agents` Herdr block: `started_at` / `last_active_at`, `role`, `backend`, `program`, `status`,
  `lifecycle`, `where`, `parent`, `children` on rows and `backend` / `backends` on the block — implemented
  (additive, see `docs/API_CONTRACT.md` "Implementation notes"); `HerdrAgent` / `HerdrBlock` in
  `src/api/types.ts` mirror them as optional fields.
- ✅ `GET /api/board`: tasks carry `project_slug` (set in `_kanban_board`, `backend/heartbeat_console/app.py`). The Map and Projects blocked badges count by `project_slug` on any board, leaving staff jobs out, and show `N+` (a known count) or `?` (none known) while a board is unread (`boardUnread.ts`).
- ✅ `GET /api/events`: a `hello` event on connect (`events.py:72`).

## Verification captured on 2026-11-06

`npm run dev -- --host 127.0.0.1 --port 5173` with `VITE_USE_FIXTURES=1`, Chromium
via the browser tool at 1440×900 (and 900×700 for the responsive check); copies in
`frontend/screenshots/` (git-ignored): `map.png`, `map-drawer-overview.png`,
`map-drawer-context.png`, `map-900px-drawer.png`, `projects.png`, `agents-hermes.png`,
`agents-detail.png`, `agents-herdr-unavailable.png`, `board.png`, `chat-503.png`.
Dev server stopped afterwards.

Polish lane (evening, live backend on `127.0.0.1:8789` via `scripts/dev.sh`):
`docs/screenshots/2026-11-06-live-map-fit.png` (Map fills 1440×900 — 18 nodes at
`scale(0.946)`; resizing the window to 900×700 refits to `scale(0.723)` and back) and
`docs/screenshots/2026-11-06-live-herdr-hc.png` (Herdr tab with the `hc` chip, the
operator's four Hermes terminals from herdr-core, a throwaway `console-smoke` pane,
the legacy panes, and the hc detail panel).

Usage lane (night, live backend on `127.0.0.1:8790` via `scripts/dev.sh`):
`docs/screenshots/2026-11-06-live-usage.png` — the Usage view at 1440×900 on real data (7-day
window Oct 31 – Nov 6, 605 M tokens, $370 estimated for the Hermes rows, 16 sessions without
pricing, Anthropic weekly gauge at 42 % and the stale/exhausted Codex gauge from the last local
rollout). The 90-day window was checked too (90 columns, labels every 10th day). The real
`GET /api/usage?days=7` response is captured in `docs/reference/fixtures/usage.json`.

## Known gaps / next

- Bundle: ~790 kB JS (245 kB gzip) split into `vendor`, `flow`, `markdown`, app chunks; the Usage view added
  no dependency (~30 kB raw in the app chunk).
- Herdr rows from hc show `unknown` when a terminal reports no OSC 7501 status. `backend/heartbeat_console/background_agents.py` says Hermes reports its own status; that comes from a code comment, not a live test.
- `docs/HERDR.md` now covers herdr-core (`hc`) as primary with the legacy `herdr`
  server as an appendix; `docs/BACKEND.md` and `docs/API_CONTRACT.md` hold the contract.
