"""HTTP + WebSocket API for the dashboard.

Run:  uv run uvicorn app.api:app --host 127.0.0.1 --port 8000

  GET  /api/state                 everything the dashboard needs, in one response
  GET  /api/scenarios             the scenario buttons for the current state
  POST /api/scenarios/{id}/run    start a scenario (runs its Ansible playbook)
  POST /api/load                  turn the traffic on/off and set its rate
  GET  /api/history               what happened, newest first
  GET  /api/history/runs/{id}     one past run with its steps and raw output
  POST /api/simulate              run the demo sequence on the cluster
  POST /api/simulate/stop         stop it after the current step
  WS   /ws?session=<id>           a snapshot, then live events
"""

import asyncio
import contextlib
import logging
import sqlite3
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect, WebSocketException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from starlette.requests import HTTPConnection

from app.cluster import ClusterWatcher
from app.config import ANSIBLE_DIR, HISTORY_DB, MAX_LOAD_RATE
from app.demo import DemoRunner
from app.history import HistoryStore
from app.hub import Hub
from app.loadgen import LoadGenerator
from app.models import (
    ClusterState,
    EventCategory,
    HistoryPage,
    RunDetail,
    RunView,
    ScenarioView,
    SimulationView,
)
from app.recorder import Recorder
from app.runner import PlaybookRunner, RunInProgress
from app.scenarios import SCENARIOS, compute_scenarios, resolve_vars

MIN_RATE = 1
MAX_PAGE = 200
MAX_ID = 2**63 - 1  # SQLite's largest integer
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

log = logging.getLogger(__name__)


class LoadSettings(BaseModel):
    enabled: bool
    rate: int


async def no_foreign_pages(connection: HTTPConnection) -> None:
    """Only our own dashboard may change things: a page on another website can also reach localhost."""
    origin = connection.headers.get("origin")
    is_websocket = connection.scope["type"] == "websocket"
    if origin is None or (not is_websocket and connection.scope["method"] in ("GET", "HEAD")):
        return
    page = urlsplit(origin)
    if page.hostname in LOCAL_HOSTS or (page.netloc and page.netloc == connection.headers.get("host")):
        return
    if is_websocket:
        raise WebSocketException(1008, "foreign origin")
    raise HTTPException(403, "requests from other websites are not allowed")


def _default_runner(publish: Callable[[dict], None]) -> PlaybookRunner:
    return PlaybookRunner(ANSIBLE_DIR, publish)


@contextlib.contextmanager
def history_errors():
    try:
        yield
    except sqlite3.Error as exc:
        raise HTTPException(503, "the history file can't be used; the server's console says why") from exc


def _default_history() -> HistoryStore:
    return HistoryStore(HISTORY_DB)


def create_app(
    watcher_factory: Callable = ClusterWatcher,
    loadgen_factory: Callable = LoadGenerator,
    runner_factory: Callable = _default_runner,
    history_factory: Callable[[], HistoryStore] = _default_history,
    demo_options: dict | None = None,
) -> FastAPI:
    hub = Hub()
    cluster = {"state": ClusterState(reachable=False, pods=[], live=None, preview=None, replicas={})}
    recorder = Recorder(history_factory(), hub.publish)
    hub.on_stats = recorder.on_stats
    runner = runner_factory(recorder.on_run_event)
    loadgen = loadgen_factory(hub.add_result)

    def scenarios() -> list[ScenarioView]:
        return compute_scenarios(cluster["state"], run_active=runner.active is not None or demo.active)

    def publish_scenarios() -> None:
        hub.publish({"type": "scenarios", "items": scenarios()})

    def on_cluster_change(state: ClusterState) -> None:
        cluster["state"] = state
        hub.publish({"type": "cluster", "cluster": state})
        publish_scenarios()
        recorder.on_cluster(state)

    async def launch(scenario_id: str) -> RunView:
        """Start a scenario if it can run right now. Used by the buttons and by the simulation."""
        defn = SCENARIOS[scenario_id]
        if runner.active is not None:
            raise HTTPException(409, f"another run in progress: {runner.active.title}")
        view = runnable(scenario_id)
        if not view.available:
            raise HTTPException(400, view.reason or "not available right now")
        try:
            return await runner.start(defn, resolve_vars(defn, cluster["state"]), title=view.title)
        except RunInProgress as exc:
            raise HTTPException(409, f"another run in progress: {exc}") from exc

    def runnable(scenario_id: str) -> ScenarioView:
        """The scenario as the cluster sees it, ignoring that a simulation keeps the buttons busy."""
        views = compute_scenarios(cluster["state"], run_active=runner.active is not None)
        return next(v for v in views if v.id == scenario_id)

    def title_if_available(scenario_id: str) -> str | None:
        view = runnable(scenario_id)
        return view.title if view.available else None

    def on_simulation_change(view: SimulationView) -> None:
        hub.publish({"type": "simulation", "simulation": view})
        publish_scenarios()

    def is_settled() -> bool:
        return recorder.system.level == "healthy"

    demo = DemoRunner(launch, runner.wait, title_if_available, is_settled, on_simulation_change, recorder.record,
                      **(demo_options or {}))
    runner.on_change = publish_scenarios
    watcher = watcher_factory(on_cluster_change)

    def load_settings() -> dict:
        return {"enabled": loadgen.enabled, "rate": loadgen.rate}

    def snapshot() -> dict:
        return {
            "cluster": cluster["state"],
            "scenarios": scenarios(),
            "run": runner.active,
            "load": load_settings(),
            "system": recorder.system,
            "simulation": demo.view,
        }

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        recorder.start()
        tasks = [
            asyncio.create_task(watcher.run(), name="watcher"),
            asyncio.create_task(loadgen.run(), name="loadgen"),
            asyncio.create_task(hub.flush_loop(), name="flush"),
        ]
        try:
            yield
        finally:
            await demo.close()
            if runner.active is not None:
                log.warning("waiting for “%s” to finish before stopping", runner.active.title)
                await runner.drain()
            if hasattr(watcher, "stop"):
                watcher.stop()
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            recorder.stop()

    app = FastAPI(title="Blue-green control panel", lifespan=lifespan, dependencies=[Depends(no_foreign_pages)])

    @app.get("/api/state")
    async def get_state():
        return jsonable_encoder(snapshot())

    @app.get("/api/scenarios", response_model=list[ScenarioView])
    async def get_scenarios():
        return scenarios()

    @app.post("/api/scenarios/{scenario_id}/run", status_code=202, response_model=RunView)
    async def run_scenario(scenario_id: str):
        if scenario_id not in SCENARIOS:
            raise HTTPException(404, f"unknown scenario '{scenario_id}'")
        if demo.active:
            raise HTTPException(409, "a simulation is in progress")
        return await launch(scenario_id)

    @app.post("/api/simulate", status_code=202, response_model=SimulationView)
    async def start_simulation():
        if demo.active:
            raise HTTPException(409, "a simulation is already in progress")
        if runner.active is not None:
            raise HTTPException(409, f"another run in progress: {runner.active.title}")
        first = runnable("reset")
        if not first.available:
            raise HTTPException(400, first.reason or "not available right now")
        return demo.start()

    @app.post("/api/simulate/stop", response_model=SimulationView)
    async def stop_simulation():
        if not demo.active:
            raise HTTPException(409, "no simulation is in progress")
        return demo.stop()

    @app.get("/api/history", response_model=HistoryPage)
    async def get_history(
        category: EventCategory | None = None,
        problems: bool = False,
        before: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 100,
    ):
        with history_errors():
            return recorder.store.events(category=category, problems=problems, before=before, limit=limit)

    @app.get("/api/history/runs/{run_id}", response_model=RunDetail)
    async def get_run(run_id: str):
        with history_errors():
            detail = recorder.store.run(run_id)
        if detail is None:
            raise HTTPException(404, f"no recorded run '{run_id}'")
        return detail

    @app.post("/api/load")
    async def set_load(settings: LoadSettings):
        before = load_settings()
        loadgen.enabled = settings.enabled
        loadgen.rate = min(MAX_LOAD_RATE, max(MIN_RATE, settings.rate))
        after = load_settings()
        if after != before:
            what = f"set to {loadgen.rate} requests/s" if loadgen.enabled else "turned off"
            recorder.record("info", "system", f"Test traffic {what}", after)
            hub.publish({"type": "load", "load": after})
        return after

    @app.websocket("/ws")
    async def websocket(ws: WebSocket, session: Annotated[str | None, Query(max_length=64)] = None):
        await ws.accept()
        if session:
            recorder.client_opened(session)
        queue = hub.connect(ws)
        try:
            await ws.send_json(jsonable_encoder({"type": "snapshot", **snapshot()}))
            while (event := await queue.get()) is not None:
                await ws.send_json(event)
            await ws.close(1013)  # it fell too far behind
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.disconnect(queue)
            if session:
                recorder.client_closed(session)

    return app


app = create_app()
