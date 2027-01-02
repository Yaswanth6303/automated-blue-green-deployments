# Server: blue-green control panel

A FastAPI server that sits between the dashboard and the cluster:

- it sends real HTTP traffic to the live Service (`127.0.0.1:30080`);
- it watches pods, Services and Deployments in the `bluegreen` namespace;
- it runs one Ansible playbook at a time when a scenario button is pressed, and streams its output;
- it records what happens in a small SQLite file, and works out the overall system status.

The server never decides anything about a deployment. Ansible does that.

## Layout

| File | What it does |
|---|---|
| `app/config.py` | Settings (cluster context, namespace, URLs, paths) |
| `app/models.py` | Data shapes sent to the browser |
| `app/cluster.py` | Turns Kubernetes objects into simple views; `ClusterWatcher` keeps them live |
| `app/scenarios.py` | The scenario buttons: what each runs and whether it can run now |
| `app/runner.py` | Runs a playbook, streams its `STEP:` / `REASON:` lines, and lets it finish before the server stops |
| `app/loadgen.py` | Sends real requests to `:30080` (a new connection each time, so switches show) |
| `app/history.py` | The history file (SQLite): events, past runs with their output, and dashboard sessions |
| `app/recorder.py` | Turns cluster changes, runs, traffic and server warnings into history events; works out the system status |
| `app/demo.py` | The Simulate button: five real scenarios in order, the last one meant to fail |
| `app/hub.py` | Sends events to every connected browser; batches requests every 0.1 s, stats every 1 s |
| `app/api.py` | The HTTP and WebSocket API |

## Commands

```bash
uv sync             # install dependencies
uv run pytest -q    # run the tests
```

## Run

The cluster must exist first (see `infra/ansible`, `playbooks/setup.yml`). Then:

```bash
uv run uvicorn app.api:app --host 127.0.0.1 --port 8000
```

| Endpoint | What it does |
|---|---|
| `GET /api/state` | Cluster, scenario buttons, current run, traffic settings |
| `GET /api/scenarios` | The scenario buttons for the current state |
| `POST /api/scenarios/{id}/run` | Start a scenario. `202` started, `400` not available now, `404` unknown, `409` another run in progress |
| `POST /api/load` | `{"enabled": true, "rate": 20}`: turn traffic on or off and set requests per second (1–300). Every open dashboard is told |
| `GET /api/history` | What happened, newest first. Optional: `category` (`version`, `pod`, `run` or `system`), `problems=true` (warnings and errors only), `limit` (1–200, default 100), and `before` (an event id, for the next page). `422` if a value isn't allowed |
| `GET /api/history/runs/{id}` | One past run: result, live version before and after, steps and raw output. `404` unknown |
| `POST /api/simulate` | Run the demo sequence. `202` started, `400` cluster not set up, `409` another run or simulation in progress |
| `POST /api/simulate/stop` | Stop it once the current step has finished. `409` no simulation in progress |
| `WS /ws?session=<id>` | A `snapshot` first, then live events: `cluster`, `scenarios`, `requests`, `stats`, `load`, `run_started`, `run_step`, `run_log`, `run_finished`, `history_event`, `system_status`, `simulation` |

While a simulation is in progress, starting a scenario also returns `409`. The history endpoints return `503` if the history file can't be used. `POST` requests and WebSockets that come from a page on another website are refused (`403`).

`session` is optional. The dashboard sends one id per browser tab, so a reload or a short disconnect isn't recorded as opening the dashboard again. Being away for more than 30 minutes is.

Try it without the dashboard:

```bash
curl -s 127.0.0.1:8000/api/state | python -m json.tool | head -30
curl -s -X POST 127.0.0.1:8000/api/scenarios/release/run
curl -s '127.0.0.1:8000/api/history?category=version' | python -m json.tool
```

## History

History is kept in `data/history.db` (set by `HISTORY_DB` in `app/config.py`), which is not in Git. It keeps the newest 10,000 events and 200 runs. To clear it, stop the server and delete the `data` folder. Each event is also printed on the server's console.

If the file is damaged or can't be written, the server says so on its console and runs without history. Only one server can use the file at a time; a second one runs without history.

## Stopping

If a playbook is running when you stop the server, the server waits for it to finish first (up to 5 minutes). Otherwise a release stopped just after the switch would never get its automatic rollback.
