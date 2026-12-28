import asyncio
import logging
import sqlite3

import pytest
from conftest import make_pod, make_state

from app.history import HistoryStore
from app.models import RunView, Stats
from app.recorder import LATE_CHANGES_S, OUTAGE_OVER_S, Recorder, diff_states, system_status


def texts(drafts):
    return [d.message for d in drafts]


def stats(success_pct, rps=20):
    return Stats(rps=rps, success_pct=success_pct, by_slot={})


# --- diff_states ---


def test_no_change_no_events():
    assert diff_states(make_state(), make_state()) == []


def test_traffic_switch_records_both_versions():
    old = make_state("blue", "v1", pods=[])
    new = make_state("green", "v2", pods=[], replicas=old.replicas)

    [draft] = diff_states(old, new)

    assert (draft.category, draft.message) == ("version", "Traffic moved: Blue v1 → Green v2")
    assert draft.data == {"from_slot": "blue", "from_version": "v1", "to_slot": "green", "to_version": "v2"}


def test_version_change_in_the_same_slot():
    old, new = make_state("blue", "v2", pods=[]), make_state("blue", "v1", pods=[])

    assert texts(diff_states(old, new)) == ["Live version changed: Blue v2 → Blue v1"]


def test_first_setup_is_not_a_move():
    assert "Blue v1 started carrying traffic" in texts(diff_states(make_state(set_up=False), make_state()))


def test_scaling():
    old, new = make_state(replicas={"blue": 3, "green": 0}), make_state(replicas={"blue": 3, "green": 3})

    assert texts(diff_states(old, new)) == ["Green scaled from 0 to 3 pods"]


@pytest.mark.parametrize(("phase", "level", "text"), [
    ("ready", "success", "Pod g1 is ready in Green (v2)"),
    ("imagefail", "error", "Pod g1 can't get its image in Green (v2)"),
    ("terminating", "info", "Pod g1 is shutting down in Green (v2)"),
])
def test_pod_phase_changes(phase, level, text):
    old = make_state(pods=[make_pod("g1", "green", "v2", "starting")])
    new = make_state(pods=[make_pod("g1", "green", "v2", phase)])

    [draft] = diff_states(old, new)

    assert (draft.level, draft.message) == (level, text)


def test_pod_created_and_gone():
    none, pending = make_state(pods=[]), make_state(pods=[make_pod("g1", "green", "v2", "pending", node=None)])
    ready = make_state(pods=[make_pod("g1", "green", "v2")])
    ending = make_state(pods=[make_pod("g1", "green", "v2", "terminating")])

    assert texts(diff_states(none, pending)) == ["Pod g1 created in Green (v2)"]
    assert texts(diff_states(ready, none)) == ["Pod g1 was removed from Green"]
    assert diff_states(ending, none) == []  # shutting down was already recorded


def test_ready_pod_that_stops_being_ready_or_restarts():
    ready = make_pod("b1", "blue")
    starting = make_state(pods=[ready.model_copy(update={"phase": "starting"})])
    restarted = make_state(pods=[ready.model_copy(update={"restarts": 1})])

    assert texts(diff_states(make_state(pods=[ready]), starting)) == ["Pod b1 is no longer ready in Blue (v1)"]
    assert texts(diff_states(make_state(pods=[ready]), restarted)) == ["Pod b1 restarted in Blue (v1), restart 1"]


def crashing_pod(**over):
    return make_state(pods=[make_pod("g1", "green", "v2", "crashloop").model_copy(update=over)])


def test_one_restart_is_not_keeps_crashing():
    # The "crashloop" phase covers every unready pod that has ever restarted.
    ready = make_state(pods=[make_pod("g1", "green", "v2").model_copy(update={"restarts": 1})])

    assert texts(diff_states(make_state(pods=[make_pod("g1", "green", "v2")]), crashing_pod(restarts=1))) == [
        "Pod g1 restarted in Green (v2), restart 1"]
    assert texts(diff_states(ready, crashing_pod(restarts=1))) == ["Pod g1 is no longer ready in Green (v2)"]
    assert texts(diff_states(crashing_pod(restarts=1), ready)) == ["Pod g1 is ready in Green (v2)"]


def test_crash_loop_is_recorded_once_per_round():
    starting = make_state(pods=[make_pod("g1", "green", "v2", "starting")])
    first, waiting = crashing_pod(restarts=1), crashing_pod(restarts=1, crashing=True)
    second = crashing_pod(restarts=2)

    assert texts(diff_states(starting, first)) == ["Pod g1 restarted in Green (v2), restart 1"]
    [draft] = diff_states(first, waiting)
    assert (draft.level, draft.message) == ("error", "Pod g1 keeps crashing in Green (v2)")
    assert diff_states(waiting, waiting) == [] and diff_states(waiting, second) == []


# --- system_status ---


@pytest.mark.parametrize(("state", "severity", "level"), [
    (make_state(reachable=False), 0, "offline"),
    (make_state(set_up=False), 0, "offline"),
    (make_state(), 0, "healthy"),
    (make_state(), 1, "degraded"),
    (make_state(), 2, "outage"),
    (make_state(pods=[make_pod("b1", "blue")]), 0, "degraded"),
    (make_state(pods=[]), 0, "outage"),
])
def test_system_status_levels(state, severity, level):
    assert system_status(state, severity)[0] == level


# --- Recorder ---


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
async def rec(tmp_path):
    published = []
    recorder = Recorder(HistoryStore(tmp_path / "h.db"), published.append, clock=Clock())
    recorder.published = published
    recorder.start()
    yield recorder
    recorder.stop()


def seen(rec, **kw):
    return [e.message for e in reversed(rec.store.events(**kw).events)]


async def test_lost_connection_is_not_pods_deleted(rec):
    rec.on_cluster(make_state(reachable=False))  # the watcher always starts like this
    rec.on_cluster(make_state())
    rec.on_cluster(make_state(reachable=False))
    rec.on_cluster(make_state(reachable=False))
    rec.on_cluster(make_state())

    assert seen(rec, category="pod") == []
    assert seen(rec, category="system") == [
        "Server started",
        "Connected to the cluster: Blue v1 is live, 3 of 3 pods ready",
        "System is healthy: Blue v1 is serving traffic",
        "Lost the connection to the cluster",
        "Connection to the cluster restored: Blue v1 is live, 3 of 3 pods ready",
        "System is healthy: Blue v1 is serving traffic",
    ]


async def test_changes_during_a_lost_connection_say_so(rec):
    rec.on_cluster(make_state("blue", "v1"))
    rec.on_cluster(make_state(reachable=False))
    rec.on_cluster(make_state("green", "v2"))

    assert seen(rec, category="version") == ["Traffic moved: Blue v1 → Green v2 (while disconnected)"]


async def test_cluster_never_reached_is_reported_once(rec):
    rec.on_cluster(make_state(reachable=False))
    for _ in range(10):
        rec._clock.now += 1
        rec.on_stats(stats(100, rps=0))

    assert seen(rec, problems=True) == ["Can't reach the cluster. Still trying."]
    assert rec.system.reason == "Can't reach the cluster"


async def test_one_bad_second_does_not_change_the_status(rec):
    rec.on_cluster(make_state())
    levels = []
    for pct in (100, 20, 100, 20, 70, 20, 20):
        rec.on_stats(stats(pct))
        levels.append(rec.system.level)

    assert levels == ["healthy", "healthy", "healthy", "healthy", "degraded", "degraded", "outage"]


async def test_outage_ends_once_and_belongs_to_the_run_that_ended_it(rec):
    rec.on_cluster(make_state("green", "v3", pods=[]))
    fix = RunView(id="fix", scenario_id="reset", title="Reset", started_at=1000.0)
    rec.on_run_event({"type": "run_started", "run": fix})
    rec.on_cluster(make_state("blue", "v1", pods=[make_pod("b1", "blue")]))  # 1 of 3 ready
    rec.on_run_event({"type": "run_finished", "run": fix.model_copy(update={"finished_at": 1000.5, "ok": True})})
    rec._clock.now += 1
    rec.on_cluster(make_state("blue", "v1"))
    assert rec.system.level == "outage"
    rec.on_run_event({"type": "run_started", "run": fix.model_copy(update={"id": "next", "title": "Next"})})
    rec._clock.now += 1
    rec.on_stats(stats(100))

    statuses = [e for e in reversed(rec.store.events(category="system").events) if "status" in e.data]
    assert [(e.message, e.run_id) for e in statuses] == [
        ("Outage: Green v3 is live but has no ready pods", None),
        ("System is healthy: Blue v1 is serving traffic", "fix"),
    ]


async def test_cluster_changes_belong_to_the_run_that_caused_them(rec):
    run = RunView(id="r1", scenario_id="release", title="Release v2 → Green", started_at=1000.0)
    rec.on_cluster(make_state("blue", "v1"))
    rec.on_run_event({"type": "run_started", "run": run})
    rec._clock.now += 41
    rec.on_run_event({"type": "run_finished", "run": run.model_copy(update={"finished_at": rec._clock.now, "ok": True})})
    rec._clock.now += 1
    rec.on_cluster(make_state("green", "v2"))  # seen just after Ansible exited
    rec._clock.now += LATE_CHANGES_S
    rec.on_cluster(make_state("green", "v2", pods=[]))  # long after: nobody's run

    [moved] = rec.store.events(category="version").events
    assert (moved.run_id, moved.data["run_title"]) == ("r1", "Release v2 → Green")
    assert seen(rec, category="run") == ["Release v2 → Green: started", "Release v2 → Green: succeeded in 41 s"]
    detail = rec.store.run("r1").run
    assert (detail.live_before, detail.live_after) == ("Blue v1", "Green v2")
    assert rec.store.events(category="pod").events[0].run_id is None


async def test_turning_traffic_off_does_not_end_an_outage(rec):
    rec.on_cluster(make_state("green", "v2"))
    for pct, rps in ((0, 20), (0, 20), (100, 0), (100, 0)):
        rec.on_stats(stats(pct, rps))

    assert (rec.system.level, rec.system.reason) == ("outage", "Most requests were failing when test traffic stopped")

    rec.on_cluster(make_state("blue", "v1"))  # what we knew was about Green v2
    rec._clock.now += OUTAGE_OVER_S
    rec.on_stats(stats(100, rps=0))

    assert rec.system.level == "healthy"


def start_run(rec, run_id="r1", title="Release v2 → Green"):
    run = RunView(id=run_id, scenario_id="release", title=title, started_at=rec._clock.now)
    rec.on_run_event({"type": "run_started", "run": run})
    return run


def finish_run(rec, run, ok=True):
    done = run.model_copy(update={"finished_at": rec._clock.now, "ok": ok})
    rec.on_run_event({"type": "run_finished", "run": done})


async def test_live_version_is_unknown_while_the_cluster_is_unreachable(rec):
    rec.on_cluster(make_state("green", "v2"))
    rec.on_cluster(make_state(reachable=False))
    finish_run(rec, start_run(rec), ok=False)

    run = rec.store.run("r1").run
    assert (run.live_before, run.live_after) == (None, None)


async def test_run_that_ends_while_disconnected_is_completed_later(rec):
    rec.on_cluster(make_state("blue", "v1"))
    run = start_run(rec)
    rec.on_cluster(make_state(reachable=False))
    finish_run(rec, run)
    rec._clock.now += LATE_CHANGES_S * 5
    rec.on_cluster(make_state("green", "v2"))
    rec.on_cluster(make_state("green", "v2", pods=[]))  # later changes are nobody's

    assert rec.store.run("r1").run.live_after == "Green v2"
    assert rec.store.events(category="version").events[0].run_id == "r1"
    assert rec.store.events(category="pod").events[0].run_id is None


async def test_new_pod_belongs_to_the_run_that_made_it(rec):
    blue = [make_pod(f"b{i}", "blue") for i in range(2)]
    replacement = make_pod("b9", "blue", phase="starting")
    rec.on_cluster(make_state(pods=[*blue, make_pod("b2", "blue")]))
    kill = start_run(rec, "kill", "Kill a pod in Blue")
    rec.on_cluster(make_state(pods=[*blue, replacement]))
    finish_run(rec, kill)
    rec._clock.now += 3
    start_run(rec, "next", "Roll back")
    rec.on_cluster(make_state(pods=[*blue, make_pod("b9", "blue")]))
    rec.on_cluster(make_state(pods=[*blue, make_pod("b9", "blue", phase="terminating")]))

    owners = {e.message: e.run_id for e in reversed(rec.store.events().events)}  # the latest of each
    assert owners["Pod b9 is ready in Blue (v1)"] == "kill"
    assert owners["System is healthy: Blue v1 is serving traffic"] == "kill"
    assert owners["Pod b9 is shutting down in Blue (v1)"] == "next"


async def test_repeated_server_errors_do_not_flood_the_history(rec):
    try:
        raise ValueError("the cause")
    except ValueError:
        for _ in range(5):
            logging.getLogger("app").exception("it broke")
    await asyncio.sleep(0.01)

    assert seen(rec, problems=True) == ["Server: it broke"]


async def test_console_shows_the_traceback_even_if_saving_fails(rec, monkeypatch, caplog):
    def fail(*args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(rec.store, "add_event", fail)
    logging.getLogger("history").addHandler(caplog.handler)
    try:
        raise ValueError("the cause")
    except ValueError:
        logging.getLogger("app").exception("it broke")
    await asyncio.sleep(0.01)
    logging.getLogger("history").removeHandler(caplog.handler)

    assert "ValueError: the cause" in caplog.text and "database is locked" in caplog.text


async def test_server_warnings_from_any_thread_become_events(rec):
    await asyncio.to_thread(logging.getLogger("app.cluster").error, "watch %s broke", "pods")
    logging.getLogger("app.cluster").info("not interesting")
    await asyncio.sleep(0.01)

    assert seen(rec, problems=True) == ["Server: watch pods broke"]


async def test_a_broken_history_file_does_not_break_the_server(rec, monkeypatch):
    def fail(*args):
        raise sqlite3.OperationalError("disk is full")

    monkeypatch.setattr(rec.store, "add_event", fail)
    rec.on_cluster(make_state())

    assert rec.system.level == "healthy"
    assert rec.published[-1]["type"] == "system_status"


async def test_events_after_shutdown_are_ignored(tmp_path):
    published = []
    recorder = Recorder(HistoryStore(tmp_path / "h.db"), published.append)
    recorder.start()
    recorder.stop()

    recorder.record("info", "system", "too late")

    assert published[-1]["event"].message == "Server stopped"
