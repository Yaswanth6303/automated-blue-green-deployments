import asyncio
import sqlite3
import time

import pytest
from conftest import make_state
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api import create_app
from app.demo import STEPS, DemoStep
from app.history import HistoryStore
from app.hub import QUEUE_LIMIT
from app.models import ClusterState, RunView
from app.runner import RunInProgress


class FakeWatcher:
    def __init__(self, state: ClusterState, on_change):
        self.state = state
        self.on_change = on_change

    async def run(self):
        self.on_change(self.state)
        await asyncio.Event().wait()


class FakeLoad:
    def __init__(self, publish_result):
        self.enabled = False
        self.rate = 20

    async def run(self):
        await asyncio.Event().wait()


class FakeRunner:
    def __init__(self, publish):
        self.publish = publish
        self.calls = []
        self.failure = "post-switch errors 62.5% > 10%; rolled back to blue v1"
        self.active = None
        self.on_change = None

    async def start(self, defn, extra_vars, title=None):
        if self.active is not None:
            raise RunInProgress(self.active.title)
        self.calls.append((defn.id, extra_vars, title))
        self.active = RunView(id=f"r{len(self.calls)}", scenario_id=defn.id, title=title or defn.label, started_at=1.0)
        self.publish({"type": "run_started", "run": self.active})
        return self.active

    def finish(self, ok=True, reason=None):
        run = self.active.model_copy(update={"finished_at": time.time(), "ok": ok, "reason": reason})
        self.active = None
        self.publish({"type": "run_finished", "run": run})
        return run

    async def drain(self):
        self.finish()

    async def wait(self):
        """Finishes the run at once; only the release that is meant to fail does fail."""
        await asyncio.sleep(0)
        ok = self.active.scenario_id != "release-post-switch-fail"
        return self.finish(ok=ok, reason=None if ok else self.failure)


def make_client(state: ClusterState, db, with_watchers=False, **demo_options):
    runners = []
    watchers = []

    def runner_factory(publish):
        runner = FakeRunner(publish)
        runners.append(runner)
        return runner

    def watcher_factory(on_change):
        watchers.append(FakeWatcher(state, on_change))
        return watchers[-1]

    app = create_app(
        watcher_factory=watcher_factory,
        loadgen_factory=FakeLoad,
        runner_factory=runner_factory,
        history_factory=lambda: HistoryStore(db),  # never the real history file
        demo_options={"pause_s": 0, "ready_timeout_s": 0.1, **demo_options},
    )
    return (app, runners, watchers) if with_watchers else (app, runners)


@pytest.fixture
def db(tmp_path):
    return tmp_path / "history.db"


@pytest.fixture
def blue_v1(db):
    app, runners = make_client(make_state(live_slot="blue", live_version="v1"), db)
    with TestClient(app) as client:
        yield client, runners[0]


def test_state_endpoint_when_unreachable(db):
    app, _ = make_client(make_state(reachable=False), db)
    with TestClient(app) as client:
        body = client.get("/api/state").json()

    assert body["cluster"]["reachable"] is False
    assert [s["id"] for s in body["scenarios"] if s["available"]] == ["setup"]
    assert body["run"] is None
    assert body["load"] == {"enabled": False, "rate": 20}


def test_state_endpoint_with_cluster(blue_v1):
    client, _ = blue_v1

    body = client.get("/api/state").json()

    assert body["cluster"]["live"]["slot"] == "blue"
    release = next(s for s in body["scenarios"] if s["id"] == "release")
    assert release["title"] == "Release v2 → Green"


def test_scenarios_endpoint(blue_v1):
    client, _ = blue_v1

    ids = [s["id"] for s in client.get("/api/scenarios").json()]

    assert ids[0] == "setup" and "rollback" in ids


def test_run_endpoint_starts_release_with_next_version(blue_v1):
    client, runner = blue_v1

    response = client.post("/api/scenarios/release/run")

    assert response.status_code == 202
    assert response.json()["scenario_id"] == "release"
    assert runner.calls == [("release", {"version": "v2"}, "Release v2 → Green")]


def test_run_endpoint_conflict(blue_v1):
    client, _ = blue_v1

    assert client.post("/api/scenarios/release/run").status_code == 202
    response = client.post("/api/scenarios/kill-pod/run")

    assert response.status_code == 409


def test_run_unknown_404(blue_v1):
    client, _ = blue_v1

    assert client.post("/api/scenarios/nope/run").status_code == 404


def test_run_unavailable_400(blue_v1):
    client, runner = blue_v1

    response = client.post("/api/scenarios/rollback/run")

    assert response.status_code == 400
    assert response.json()["detail"] == "nothing to roll back to"
    assert runner.calls == []


def test_ws_sends_snapshot_first(blue_v1):
    client, _ = blue_v1

    with client.websocket_connect("/ws") as ws:
        first = ws.receive_json()

    assert first["type"] == "snapshot"
    assert first["cluster"]["live"]["slot"] == "blue"
    assert any(s["id"] == "release" for s in first["scenarios"])
    assert first["run"] is None
    assert first["load"] == {"enabled": False, "rate": 20}


def test_ws_receives_published_events(blue_v1):
    client, runner = blue_v1

    with client.websocket_connect("/ws") as ws:
        ws.receive_json()  # snapshot
        runner.publish({"type": "run_step", "kind": "step", "text": "hello"})
        event = ws.receive_json()

    assert event == {"type": "run_step", "kind": "step", "text": "hello"}


def test_load_endpoint_clamps_rate(blue_v1):
    client, _ = blue_v1

    high = client.post("/api/load", json={"enabled": True, "rate": 500}).json()
    low = client.post("/api/load", json={"enabled": True, "rate": 0}).json()

    assert high == {"enabled": True, "rate": 300}
    assert low == {"enabled": True, "rate": 1}
    assert client.get("/api/state").json()["load"] == {"enabled": True, "rate": 1}


def test_load_change_reaches_open_dashboards(blue_v1):
    client, _ = blue_v1

    with client.websocket_connect("/ws") as ws:
        ws.receive_json()  # snapshot
        client.post("/api/load", json={"enabled": True, "rate": 150})
        events = [ws.receive_json() for _ in range(2)]  # the history event, then the new settings

    assert events[1] == {"type": "load", "load": {"enabled": True, "rate": 150}}


# --- history -----------------------------------------------------------------


def messages(client, **params):
    return [e["message"] for e in client.get("/api/history", params=params).json()["events"]]


def until(check, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


def test_history_starts_with_server_and_cluster(blue_v1):
    client, _ = blue_v1

    assert messages(client) == [
        "System is healthy: Blue v1 is serving traffic",
        "Connected to the cluster: Blue v1 is live, 3 of 3 pods ready",
        "Server started",
    ]


def test_history_filters_and_pages(blue_v1):
    client, runner = blue_v1
    client.post("/api/scenarios/release/run")
    client.portal.call(lambda: runner.finish(ok=False, reason="smoke test failed"))

    first = client.get("/api/history", params={"limit": 1}).json()
    older = client.get("/api/history", params={"limit": 1, "before": first["events"][0]["id"]}).json()

    assert first["has_more"] is True
    assert older["events"][0]["message"] == "Release v2 → Green: started"
    assert len(messages(client, category="run")) == 2
    assert all("smoke test failed" in m for m in messages(client, problems=True))
    assert client.get("/api/history", params={"category": "nope"}).status_code == 422
    assert client.get("/api/history", params={"limit": 0}).status_code == 422


def test_past_run_keeps_steps_and_output(blue_v1):
    client, runner = blue_v1
    run_id = client.post("/api/scenarios/release/run").json()["id"]

    def play():
        runner.publish({"type": "run_log", "line": "TASK [x] ***"})
        runner.publish({"type": "run_step", "kind": "step", "text": "deploying v2"})
        runner.finish()

    client.portal.call(play)
    detail = client.get(f"/api/history/runs/{run_id}").json()

    assert detail["run"]["ok"] is True
    assert detail["run"]["live_before"] == "Blue v1"
    assert [s["text"] for s in detail["steps"]] == ["deploying v2"]
    assert detail["log"] == ["TASK [x] ***"]
    assert client.get("/api/history/runs/nope").status_code == 404


def test_history_survives_a_restart_and_closes_off_cut_runs(db):
    state = make_state()
    with TestClient(make_client(state, db)[0]) as client:
        run_id = client.post("/api/scenarios/release/run").json()["id"]
    with sqlite3.connect(db) as raw:  # as a crash would leave it
        raw.execute("UPDATE runs SET finished_at = NULL, ok = NULL")

    with TestClient(make_client(state, db)[0]) as client:
        seen = messages(client)
        run = client.get(f"/api/history/runs/{run_id}").json()["run"]

    assert seen.count("Server started") == 2 and "Server stopped" in seen
    assert "Release v2 → Green: server stopped during this run" in seen
    assert run["ok"] is False and run["finished_at"] is not None


def test_ws_pushes_history_live(blue_v1):
    client, _ = blue_v1

    with client.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        client.post("/api/load", json={"enabled": True, "rate": 50})
        event = ws.receive_json()

    assert first["system"]["level"] == "healthy"
    assert first["simulation"]["active"] is False
    assert event["type"] == "history_event"
    assert event["event"]["message"] == "Test traffic set to 50 requests/s"


def test_reload_is_not_a_second_open(blue_v1):
    client, _ = blue_v1

    for session in ("a", "a", "b"):
        with client.websocket_connect(f"/ws?session={session}") as ws:
            ws.receive_json()

    assert messages(client).count("Dashboard opened") == 2


# --- simulation --------------------------------------------------------------


def simulation(client):
    return client.get("/api/state").json()["simulation"]


def test_simulate_runs_every_step_in_order(db):
    # A previous release exists, so rollback is available in this fixed fake state.
    state = make_state(previous_slot="green", previous_version="v2")
    app, runners = make_client(state, db)
    with TestClient(app) as client:
        assert client.post("/api/simulate").status_code == 202
        until(lambda: not simulation(client)["active"])
        result = simulation(client)
        run_messages = messages(client, category="run")

    assert [c[0] for c in runners[0].calls] == ["reset", "release", "kill-pod", "rollback", "release-post-switch-fail"]
    assert result["ok"] is True
    assert run_messages[0].startswith("Simulation finished") and run_messages[-1] == "Simulation started: 5 steps"


def test_simulate_stops_when_a_step_goes_wrong(db):
    steps = [DemoStep("release", expect_ok=False), DemoStep("reset")]
    app, runners = make_client(make_state(), db, steps=steps)
    with TestClient(app) as client:
        client.post("/api/simulate")
        until(lambda: not simulation(client)["active"])
        result = simulation(client)

    assert [c[0] for c in runners[0].calls] == ["release"]
    assert result["ok"] is False and "should have failed" in result["message"]


def test_simulate_gives_up_on_a_step_that_never_becomes_available(db):
    app, runners = make_client(make_state(), db, steps=[DemoStep("rollback")])
    with TestClient(app) as client:
        client.post("/api/simulate")
        until(lambda: not simulation(client)["active"])
        result = simulation(client)

    assert runners[0].calls == []
    assert result["ok"] is False and "didn't become available" in result["message"]


def test_stop_during_the_pause_and_buttons_stay_busy(db):
    app, runners = make_client(make_state(), db, pause_s=30)
    with TestClient(app) as client:
        client.post("/api/simulate")
        until(lambda: runners[0].calls and runners[0].active is None)  # now pausing after step 1

        assert client.post("/api/simulate").status_code == 409
        assert client.post("/api/scenarios/release/run").status_code == 409
        assert not any(s["available"] for s in client.get("/api/scenarios").json())

        assert client.post("/api/simulate/stop").json()["stopping"] is True
        until(lambda: not simulation(client)["active"])
        assert "stopped by you after step 1 of 5" in simulation(client)["message"]
        assert client.post("/api/simulate/stop").status_code == 409
        assert any(s["available"] for s in client.get("/api/scenarios").json())

    assert len(runners[0].calls) == 1


def test_simulate_refused_when_busy_or_not_set_up(blue_v1, tmp_path):
    client, _ = blue_v1
    client.post("/api/scenarios/release/run")
    assert client.post("/api/simulate").status_code == 409

    app, _ = make_client(make_state(set_up=False), tmp_path / "other.db")
    with TestClient(app) as other:
        assert other.post("/api/simulate").status_code == 400


def test_simulate_does_not_accept_a_failure_without_rollback(db):
    app, runners = make_client(make_state(), db, steps=[STEPS[-1]])
    runners[0].failure = "no healthy fallback: blue has 0 ready pods; traffic left on green v2"
    with TestClient(app) as client:
        client.post("/api/simulate")
        until(lambda: not simulation(client)["active"])
        result = simulation(client)

    assert result["ok"] is False
    assert "didn't fail the way it was meant to (no healthy fallback" in result["message"]


def test_stopping_the_server_ends_the_simulation_and_the_run(db):
    app, runners = make_client(make_state(), db, pause_s=30)
    with TestClient(app) as client:
        client.post("/api/simulate")
        until(lambda: runners[0].calls and runners[0].active is None)

    with TestClient(make_client(make_state(), db)[0]) as client:
        client.post("/api/scenarios/release/run")  # still going when the server stops
        assert "Simulation interrupted at step 1 of 5: the server is stopping" in messages(client)

    with TestClient(make_client(make_state(), db)[0]) as client:
        seen = messages(client)
    assert any(m.startswith("Release v2 → Green: succeeded") for m in seen)
    assert not any("server stopped during this run" in m for m in seen)


# --- when things go wrong ----------------------------------------------------


def test_server_runs_without_a_usable_history_file(db):
    db.write_bytes(b"this is not a database, not even close" * 100)
    app, _ = make_client(make_state(), db)

    with TestClient(app) as client:
        assert client.get("/api/state").json()["system"]["level"] == "healthy"
        assert client.post("/api/scenarios/release/run").status_code == 202
        assert client.get("/api/history").status_code == 503
        assert client.get("/api/history/runs/r1").status_code == 503


def test_second_server_leaves_the_history_alone(db):
    with TestClient(make_client(make_state(), db)[0]) as first:
        run_id = first.post("/api/scenarios/release/run").json()["id"]
        before = messages(first)
        with TestClient(make_client(make_state(), db)[0]) as second:
            assert second.get("/api/history").status_code == 503

        assert messages(first) == before
        assert first.get(f"/api/history/runs/{run_id}").json()["run"]["finished_at"] is None


@pytest.mark.parametrize("before", [0, -1, 2**63])
def test_history_refuses_impossible_ids(blue_v1, before):
    client, _ = blue_v1

    assert client.get("/api/history", params={"before": before}).status_code == 422


@pytest.mark.parametrize(("origin", "allowed"), [
    ("http://localhost:5173", True),
    ("http://127.0.0.1:8000", True),
    ("http://testserver", True),  # same host as the server itself
    ("https://evil.example", False),
    ("http://localhost.evil.example", False),
    ("null", False),
])
def test_other_websites_cannot_change_anything(blue_v1, origin, allowed):
    client, _ = blue_v1
    headers = {"Origin": origin}

    response = client.post("/api/load", json={"enabled": True, "rate": 30}, headers=headers)
    try:
        with client.websocket_connect("/ws?session=x", headers=headers) as ws:
            opened = ws.receive_json()["type"] == "snapshot"
    except WebSocketDisconnect:
        opened = False

    assert (response.status_code == 200, opened) == (allowed, allowed)
    assert ("Dashboard opened" in messages(client)) is allowed


def test_browser_that_falls_behind_is_disconnected(blue_v1):
    client, runner = blue_v1

    with client.websocket_connect("/ws") as ws:
        ws.receive_json()

        def flood():
            for i in range(QUEUE_LIMIT + 1):
                runner.publish({"type": "run_log", "line": str(i)})

        client.portal.call(flood)
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                ws.receive_json()

    assert closed.value.code == 1013


def test_simulate_waits_for_the_last_step_to_settle(db):
    degraded = make_state(pods=make_state().pods[:2])  # a replacement pod isn't ready yet
    steps = [DemoStep("reset"), DemoStep("release")]
    app, runners, watchers = make_client(degraded, db, steps=steps, ready_timeout_s=30, with_watchers=True)
    with TestClient(app) as client:
        client.post("/api/simulate")
        until(lambda: runners[0].calls and runners[0].active is None)
        time.sleep(0.3)
        assert [c[0] for c in runners[0].calls] == ["reset"]

        client.portal.call(watchers[0].on_change, make_state())
        until(lambda: not simulation(client)["active"])

    assert [c[0] for c in runners[0].calls] == ["reset", "release"]
