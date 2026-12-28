import sqlite3
import time

import pytest

from app.history import INTERRUPTED, SESSION_GAP_S, HistoryStore
from app.models import RunView


def make_run(run_id="r1", started_at=100.0, **over):
    return RunView(id=run_id, scenario_id="release", title="Release v2 → Green", started_at=started_at, **over)


@pytest.fixture
def store(tmp_path):
    store = HistoryStore(tmp_path / "sub" / "history.db", max_events=10, max_runs=2)
    store.open()
    yield store
    store.close()


def add(store, n, level="info", category="pod"):
    return [store.add_event(float(i), level, category, f"event {i}", {"n": i}) for i in range(n)]


def test_pages_newest_first_without_gaps(store):
    add(store, 5)

    first = store.events(limit=2)
    second = store.events(limit=2, before=first.events[-1].id)
    last = store.events(limit=2, before=second.events[-1].id)

    assert [e.data["n"] for e in first.events + second.events + last.events] == [4, 3, 2, 1, 0]
    assert [first.has_more, second.has_more, last.has_more] == [True, True, False]


def test_filters_by_category_and_problems(store):
    add(store, 2)
    add(store, 1, level="warning", category="system")
    add(store, 1, level="error")

    assert len(store.events(category="pod").events) == 3
    assert {e.level for e in store.events(problems=True).events} == {"warning", "error"}
    assert len(store.events(category="pod", problems=True).events) == 1


def test_prune_keeps_the_newest(store):
    add(store, 15)
    for i in range(3):
        store.start_run(make_run(f"r{i}", started_at=float(i)), None)
        store.add_run_line(f"r{i}", 1.0, "log", "line")

    store.prune()

    assert [e.data["n"] for e in store.events().events] == list(range(14, 4, -1))
    assert store.run("r0") is None
    assert store.run("r2").log == ["line"]
    assert store._execute("SELECT COUNT(*) FROM run_lines").fetchone()[0] == 2


def test_run_round_trip(store):
    store.start_run(make_run(), "Blue v1")
    store.add_run_line("r1", 101.0, "log", "TASK [x]")
    store.add_run_line("r1", 101.0, "step", "deploying")
    store.finish_run(make_run(finished_at=110.0, ok=True), "Blue v1")
    store.set_live_after("r1", "Green v2")

    detail = store.run("r1")

    assert detail.run.ok is True and detail.run.finished_at == 110.0
    assert (detail.run.live_before, detail.run.live_after) == ("Blue v1", "Green v2")
    assert [(s.kind, s.text) for s in detail.steps] == [("step", "deploying")]
    assert detail.log == ["TASK [x]"]


def test_reopening_closes_off_runs_that_were_cut_short(store):
    store.start_run(make_run("cut"), None)
    store.add_run_line("cut", 107.0, "log", "last words")
    store.start_run(make_run("done"), None)
    store.finish_run(make_run("done", finished_at=105.0, ok=True), None)
    store.close()

    cut_off = store.open()

    assert [r.id for r in cut_off] == ["cut"]
    run = store.run("cut").run
    assert (run.ok, run.reason, run.finished_at) == (False, INTERRUPTED, 107.0)
    assert store.run("done").run.ok is True


def test_session_counts_as_opened_when_new_or_long_away(store):
    assert store.touch_session("a", 1000.0) is True
    assert store.touch_session("a", 1010.0) is False
    assert store.touch_session("b", 1010.0) is True
    assert store.touch_session("a", 1011.0 + SESSION_GAP_S) is True


def test_only_one_server_can_use_the_file(store):
    second = HistoryStore(store.path)

    with pytest.raises(OSError, match="another server"):
        second.open()
    assert second.is_open is False

    store.close()
    second.open()
    second.close()


def test_a_locked_file_fails_fast(store):
    other = sqlite3.connect(store.path)
    other.execute("BEGIN IMMEDIATE")
    started = time.monotonic()

    with pytest.raises(sqlite3.OperationalError):
        add(store, 1)

    assert time.monotonic() - started < 1
    other.close()
