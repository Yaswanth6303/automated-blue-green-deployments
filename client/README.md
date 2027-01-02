# Client: Blue-Green Live dashboard

The browser dashboard for the blue-green demo, built with React, TypeScript, Vite and Tailwind CSS. The 3D traffic view uses Three.js.

It connects to the control-panel server (`server/`, port 8000) over one WebSocket, and fetches past events over HTTP. The header always shows which slot is carrying traffic (the route lamps) and the system status: Healthy, Degraded, Outage or Offline.

There are two views:

| View | What it shows |
|---|---|
| **Live** (`#live`) | The 3D traffic view; live traffic numbers (requests per second, success rate, p95 latency, where requests went); a slider for the request rate; Simulate and the scenario buttons, greyed out with a reason when they can't run; each step Ansible takes, as it happens |
| **History** (`#history`) | A timeline of past events by day, newest first, which updates as things happen. Filters: All, Versions, Pods, Runs, System, Problems only. Beside it, the version history, or the result, steps and raw Ansible output of the run you pick |

On Live, the History link counts the events you haven't seen yet.

## Commands

```bash
bun install      # once
bun run dev      # http://localhost:5173 (proxies /api and /ws to 127.0.0.1:8000)
bun run test     # unit tests (vitest)
bun run build    # type-check and production build
bun run lint     # oxlint
```

Start the server first (`cd ../server && uv run uvicorn app.api:app --port 8000`). If the server isn't running, the page says so and reconnects on its own.

## Layout

| Path | What it does |
|---|---|
| `src/net/types.ts` | Data shapes, mirroring `server/app/models.py` |
| `src/net/reducer.ts` | Turns server events into page state; decides when it's an outage |
| `src/net/useBackend.ts` | The WebSocket connection, with automatic reconnect and one session id per browser tab |
| `src/net/api.ts` | Starting scenarios and simulations, setting the test traffic, fetching history |
| `src/net/history.ts` | Merging, filtering and grouping history events by day |
| `src/net/useHistory.ts` | Loads past events and run details, and adds live events as they arrive |
| `src/ui/` | Header route lamps, scenario buttons, Ansible log, traffic numbers and slider, outage banner, light/dark button |
| `src/ui/HistoryView.tsx` | The History view: timeline, filters and version history |
| `src/ui/RunDetail.tsx` | One past run: result, live version before and after, steps and raw output |
| `src/ui/RunSteps.tsx` | The step list and raw output, shared by the live Ansible log and past runs |
| `src/ui/SystemStatus.tsx` | The system status in the header, and the status strip in History |
| `src/ui/SimulateControl.tsx` | The Simulate button and its progress |
| `src/scene/` | The 3D view (three.js via React Three Fiber): users, gateways, slot zones, node platforms, pods, one particle per real request |
| `tests/` | Unit tests (vitest), mirroring `src/`: `tests/net/reducer.test.ts`, `tests/net/history.test.ts`, `tests/scene/layout.test.ts` |
| `src/index.css` | Design tokens (colours, type scale) as a Tailwind `@theme` |
