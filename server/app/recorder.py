"""Turn what the server already sees into history.

The recorder listens to the cluster watcher, the playbook runner and the traffic stats. Each
change becomes one event, which is saved, pushed to every browser and printed on the server's
console. It also works out the overall system status.

Recording must never break the server: if the history file can't be opened or written, the
problem is printed on the console and everything else carries on.
"""

import asyncio
import logging
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.config import ANN
from app.history import HistoryStore
from app.models import ClusterState, PodView, RunView, Stats, SystemStatus

OUTAGE_SUCCESS_PCT = 50  # same rule as isOutage in client/src/net/reducer.ts
DEGRADED_SUCCESS_PCT = 90
LATE_CHANGES_S = 10  # changes this soon after a run still belong to it (e.g. pods shutting down)
FIRST_CONNECT_S = 5
OUTAGE_OVER_S = 2  # an outage is over once things have been better for this long
SESSION_TOUCH_S = 60
REPEAT_LOG_S = 60  # the same server warning is recorded at most this often
SERVER_LOGGERS = ("app", "uvicorn.error", "asyncio")

# The console copy of the history. Separate from the `app` logger, whose warnings become events.
console = logging.getLogger("history")
CONSOLE_LEVELS = {"info": logging.INFO, "success": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}


@dataclass
class Draft:
    level: str
    category: str
    message: str
    data: dict = field(default_factory=dict)


# --- reading the cluster state (pure functions) ------------------------------


def slot_name(slot: str | None) -> str:
    return slot.capitalize() if slot else "none"


def live_of(state: ClusterState | None) -> tuple[str, str] | None:
    """(slot, version) carrying traffic, or None before setup."""
    if state is None or state.live is None or not state.live.slot:
        return None
    return state.live.slot, state.live.annotations.get(f"{ANN}/live-version", "")


def live_label(state: ClusterState | None) -> str | None:
    live = live_of(state)
    return f"{slot_name(live[0])} {live[1]}".strip() if live else None


def _live_pods(state: ClusterState) -> tuple[int, int]:
    """(ready, desired) pods in the live slot."""
    slot = state.live.slot
    return sum(1 for p in state.pods if p.slot == slot and p.phase == "ready"), state.replicas.get(slot, 0)


def diff_states(old: ClusterState, new: ClusterState) -> list[Draft]:
    """What changed between two reachable cluster states."""
    return [*_diff_live(old, new), *_diff_replicas(old, new), *_diff_pods(old, new)]


def _diff_live(old: ClusterState, new: ClusterState) -> list[Draft]:
    before, after = live_of(old), live_of(new)
    if before == after:
        return []
    data = {
        "from_slot": before[0] if before else None,
        "from_version": before[1] if before else None,
        "to_slot": after[0] if after else None,
        "to_version": after[1] if after else None,
    }
    if after is None:
        return [Draft("error", "version", f"No slot is carrying traffic any more (was {live_label(old)})", data)]
    if before is None:
        return [Draft("success", "version", f"{live_label(new)} started carrying traffic", data)]
    verb = "Traffic moved" if before[0] != after[0] else "Live version changed"
    return [Draft("success", "version", f"{verb}: {live_label(old)} → {live_label(new)}", data)]


def _diff_replicas(old: ClusterState, new: ClusterState) -> list[Draft]:
    drafts = []
    for slot in sorted(old.replicas.keys() | new.replicas.keys()):
        was, now = old.replicas.get(slot, 0), new.replicas.get(slot, 0)
        if was != now:
            drafts.append(Draft("info", "pod", f"{slot_name(slot)} scaled from {was} to {now} pods",
                                {"slot": slot, "from": was, "to": now}))
    return drafts


def _diff_pods(old: ClusterState, new: ClusterState) -> list[Draft]:
    before = {p.name: p for p in old.pods}
    after = {p.name: p for p in new.pods}
    drafts = []
    for name, pod in after.items():
        was = before.get(name)
        if was is None:
            where = f" on {pod.node}" if pod.node else ""
            drafts.append(_pod_draft(pod, "info", f"created in {slot_name(pod.slot)} ({pod.version}){where}"))
        drafts.extend(_health_drafts(was, pod))
    for name, pod in before.items():
        if name not in after and pod.phase != "terminating":
            drafts.append(_pod_draft(pod, "info", f"was removed from {slot_name(pod.slot)}"))
    return drafts


def _health_drafts(was: PodView | None, pod: PodView) -> list[Draft]:
    where = f"in {slot_name(pod.slot)} ({pod.version})"
    old_phase = was.phase if was else None
    if pod.phase == "terminating":
        return [] if old_phase == "terminating" else [_pod_draft(pod, "info", f"is shutting down {where}")]
    drafts = []
    # The "crashloop" phase covers any unready pod that has restarted, so one restart isn't "keeps
    # crashing": that takes CrashLoopBackOff. While it lasts, that message stands for each restart.
    restarted = pod.restarts > (was.restarts if was else 0)
    if restarted and old_phase != "crashloop":
        drafts.append(_pod_draft(pod, "warning", f"restarted {where}, restart {pod.restarts}"))
    if pod.crashing and not (was and was.crashing):
        drafts.append(_pod_draft(pod, "error", f"keeps crashing {where}"))
    if pod.phase == "imagefail" and old_phase != "imagefail":
        drafts.append(_pod_draft(pod, "error", f"can't get its image {where}"))
    if pod.phase == "ready" and old_phase != "ready":
        drafts.append(_pod_draft(pod, "success", f"is ready {where}"))
    if old_phase == "ready" and pod.phase != "ready" and not drafts:
        drafts.append(_pod_draft(pod, "warning", f"is no longer ready {where}"))
    return drafts


def _pod_draft(pod: PodView, level: str, what: str) -> Draft:
    data = {"pod": pod.name, "slot": pod.slot, "version": pod.version, "node": pod.node, "phase": pod.phase}
    return Draft(level, "pod", f"Pod {pod.name} {what}", data)


def traffic_severity(stats: Stats) -> int:
    """0 = fine (or no traffic), 1 = degraded, 2 = outage."""
    if stats.rps <= 0 or stats.success_pct >= DEGRADED_SUCCESS_PCT:
        return 0
    return 2 if stats.success_pct < OUTAGE_SUCCESS_PCT else 1


def system_status(state: ClusterState, severity: int = 0, traffic: bool = True) -> tuple[str, str]:
    """(level, reason) for the whole system. Without traffic, `severity` is from when it stopped."""
    if not state.reachable:
        return "offline", "Can't reach the cluster"
    if live_of(state) is None:
        return "offline", "The cluster isn't set up"
    label = live_label(state)
    ready, desired = _live_pods(state)
    if ready == 0:
        return "outage", f"{label} is live but has no ready pods"
    if severity == 2:
        return "outage", "Most requests are failing" if traffic else "Most requests were failing when test traffic stopped"
    if severity == 1:
        return "degraded", "Some requests are failing" if traffic else "Some requests were failing when test traffic stopped"
    if ready < desired:
        return "degraded", f"{label} has {ready} of {desired} pods ready"
    return "healthy", f"{label} is serving traffic"


STATUS_LEVELS = {"healthy": "success", "degraded": "warning", "outage": "error", "offline": "error"}
STATUS_WORDS = {"healthy": "System is healthy", "degraded": "System is degraded", "outage": "Outage",
                "offline": "System is offline"}


def _duration(run: RunView) -> str:
    secs = max(0, round((run.finished_at or run.started_at) - run.started_at))
    return f"{secs} s" if secs < 60 else f"{secs // 60} min {secs % 60} s"


# --- the recorder ------------------------------------------------------------


class Recorder:
    def __init__(self, store: HistoryStore, publish: Callable[[dict], None], clock: Callable[[], float] = time.time):
        self.store = store
        self._publish = publish
        self._clock = clock
        self._started_at = clock()
        self._state: ClusterState | None = None  # latest
        self._known: ClusterState | None = None  # latest reachable
        self._lost = False  # connection-lost already recorded
        self._severity = 0
        self._last_severity = 0
        self._traffic = True  # requests are arriving
        self._better: tuple[float, str | None] | None = None  # since when an outage looks over, and during which run
        self._run: RunView | None = None  # active, or the last one finished
        self._unseen_end = False  # that run finished while the cluster was unreachable
        self._new_pods: dict[str, str | None] = {}  # pods that were never ready yet -> the run that made them
        self._logged: dict[str, float] = {}  # server warning -> when it was last recorded
        self._stopped = False
        self._sessions: dict[str, int] = {}  # connected browsers -> open sockets
        self._touched_at = clock()
        self._log_handler: _HistoryLogHandler | None = None
        self.system = SystemStatus(level="offline", reason="Connecting to the cluster", since=self._started_at)

    # --- lifecycle ---

    def start(self) -> None:
        _set_up_console()
        cut_off = []
        try:
            cut_off = self.store.open()
        except (sqlite3.Error, OSError) as exc:
            console.error("running without history: can't use %s: %s", self.store.path, exc)
        self._started_at = self._clock()
        self.system.since = self._started_at
        self._log_handler = _HistoryLogHandler(self, asyncio.get_running_loop())
        for name in SERVER_LOGGERS:
            logging.getLogger(name).addHandler(self._log_handler)
        self.record("info", "system", "Server started")
        for run in cut_off:
            self.record("warning", "run", f"{run.title}: {run.reason}", {"scenario_id": run.scenario_id}, run.id)

    def stop(self) -> None:
        if self._log_handler is not None:
            for name in SERVER_LOGGERS:
                logging.getLogger(name).removeHandler(self._log_handler)
            self._log_handler = None
        self.record("info", "system", "Server stopped")
        self._stopped = True
        self.store.close()

    def record(self, level: str, category: str, message: str, data: dict | None = None,
               run_id: str | None = None, echo: bool = True, exc_info=None) -> None:
        """Print one event, save it and push it to the browsers."""
        if self._stopped:
            return
        if echo:  # first, so it is seen even if it can't be saved
            console.log(CONSOLE_LEVELS[level], "%s: %s", category, message, exc_info=exc_info)
        event = self._save(self.store.add_event, self._clock(), level, category, message, data, run_id)
        if event is not None:
            self._publish({"type": "history_event", "event": event})

    def record_log(self, level: str, message: str, data: dict, echo: bool, exc_info=None) -> None:
        """One of the server's own warnings. A repeated one must not push everything else out."""
        now = self._clock()
        if now - self._logged.get(message, float("-inf")) < REPEAT_LOG_S:
            if echo:
                console.log(CONSOLE_LEVELS[level], "%s", message, exc_info=exc_info)
            return
        if len(self._logged) > 200:
            self._logged.clear()
        self._logged[message] = now
        self.record(level, "system", f"Server: {message}", data, echo=echo, exc_info=exc_info)

    def _save(self, write: Callable, *args):
        if not self.store.is_open:  # running without history, or already stopped
            return None
        try:
            return write(*args)
        except sqlite3.Error as exc:
            console.error("could not write the history file: %s", exc)
            return None

    # --- browsers ---

    def client_opened(self, session_id: str) -> None:
        self._sessions[session_id] = self._sessions.get(session_id, 0) + 1
        if self._save(self.store.touch_session, session_id, self._clock()):
            self.record("info", "system", "Dashboard opened")

    def client_closed(self, session_id: str) -> None:
        self._save(self.store.touch_session, session_id, self._clock())
        left = self._sessions.get(session_id, 0) - 1
        if left > 0:
            self._sessions[session_id] = left
        else:
            self._sessions.pop(session_id, None)

    # --- cluster ---

    def on_cluster(self, state: ClusterState) -> None:
        self._state = state
        run_id = self._run_id()
        if not state.reachable:
            # An unreachable state has no pods. That is not the same as the pods being deleted.
            if self._known is not None and not self._lost:
                self._lost = True
                self.record("error", "system", "Lost the connection to the cluster", run_id=run_id)
        else:
            run_id = self._on_reachable(state)
        self._update_system(run_id)

    def _on_reachable(self, state: ClusterState) -> str | None:
        """Record what changed. Returns the run behind it, if any."""
        old, self._known = self._known, state
        was_lost, self._lost = self._lost, False
        if old is None:
            self.record("success", "system", f"Connected to the cluster: {_summary(state)}")
            return None
        run_id = self._run_id()
        if was_lost:
            self.record("success", "system", f"Connection to the cluster restored: {_summary(state)}", run_id=run_id)
        if not self._traffic and live_of(old) != live_of(state):
            self._severity = self._last_severity = 0  # says nothing about what is live now
        for draft in diff_states(old, state):
            if was_lost:
                draft.message += " (while disconnected)"
            run = self._current_run()
            if draft.category == "version" and run is not None:
                draft.data["run_title"] = run.title
                if run.finished_at is not None:  # the watcher saw the switch after Ansible exited
                    self._save(self.store.set_live_after, run.id, live_label(state))
            run_id = self._run_behind(draft, old)
            self.record(draft.level, draft.category, draft.message, draft.data, run_id)
        self._new_pods = {p.name: self._new_pods[p.name] for p in state.pods
                          if p.name in self._new_pods and p.phase != "ready"}
        if self._unseen_end and self._run is not None:
            self._unseen_end = False
            self._save(self.store.set_live_after, self._run.id, live_label(state))
        return run_id

    def _run_behind(self, draft: Draft, old: ClusterState) -> str | None:
        """The run a change belongs to. A new pod belongs to the run that made it until it is ready."""
        name = draft.data.get("pod")
        if name is None or draft.data["phase"] == "terminating":
            return self._run_id()
        if name not in self._new_pods and all(p.name != name for p in old.pods):
            self._new_pods[name] = self._run_id()
        return self._new_pods[name] if name in self._new_pods else self._run_id()

    # --- system status ---

    def on_stats(self, stats: Stats) -> None:
        """Called once a second."""
        now = self._clock()
        self._traffic = stats.rps > 0
        if self._traffic:  # no traffic is no news: keep what we knew
            severity = traffic_severity(stats)
            # Move only as far as two seconds in a row agree on, so one bad second doesn't flicker.
            low, high = sorted((severity, self._last_severity))
            self._severity = min(max(self._severity, low), high)
            self._last_severity = severity
        if self._known is None and not self._lost and now - self._started_at > FIRST_CONNECT_S:
            self._lost = True
            self.record("warning", "system", "Can't reach the cluster. Still trying.")
        if now - self._touched_at > SESSION_TOUCH_S:
            self._touched_at = now
            for session_id in self._sessions:
                self._save(self.store.touch_session, session_id, now)
        self._update_system(self._run_id())

    def _update_system(self, run_id: str | None) -> None:
        if self._state is None or (self._known is None and not self._lost):
            return  # still connecting
        level, reason = system_status(self._state, self._severity, self._traffic)
        if (level, reason) == (self.system.level, self.system.reason):
            self._better = None
            return
        if self.system.level == "outage" and level in ("degraded", "healthy"):
            self._better = self._better or (self._clock(), run_id)
            since, run_id = self._better
            if self._clock() - since < OUTAGE_OVER_S:
                return
        self._better = None
        changed = level != self.system.level
        self.system = SystemStatus(level=level, reason=reason, since=self._clock() if changed else self.system.since)
        self._publish({"type": "system_status", "system": self.system})
        if changed and self._state.reachable:  # "Lost the connection" already says it is offline
            self.record(STATUS_LEVELS[level], "system", f"{STATUS_WORDS[level]}: {reason}", {"status": level}, run_id)

    # --- playbook runs ---

    def on_run_event(self, event: dict) -> None:
        """Every event the runner publishes passes through here."""
        self._publish(event)
        match event["type"]:
            case "run_started":
                run = event["run"]
                self._run = run
                self._unseen_end = False
                self._save(self.store.start_run, run, live_label(self._state))
                self.record("info", "run", f"{run.title}: started", {"scenario_id": run.scenario_id}, run.id)
            case "run_log" if self._run is not None:
                self._save(self.store.add_run_line, self._run.id, self._clock(), "log", event["line"])
            case "run_step" if self._run is not None:
                self._save(self.store.add_run_line, self._run.id, self._clock(), event["kind"], event["text"])
            case "run_finished":
                run = event["run"]
                self._run = run
                self._unseen_end = self._state is None or not self._state.reachable
                self._save(self.store.finish_run, run, live_label(self._state))
                data = {"scenario_id": run.scenario_id, "ok": run.ok}
                if run.ok:
                    self.record("success", "run", f"{run.title}: succeeded in {_duration(run)}", data, run.id)
                else:
                    why = f": {run.reason}" if run.reason else ""
                    self.record("error", "run", f"{run.title}: failed after {_duration(run)}{why}", data, run.id)

    def _current_run(self) -> RunView | None:
        run = self._run
        if run is None or run.finished_at is None or self._unseen_end:
            return run
        return run if self._clock() - run.finished_at <= LATE_CHANGES_S else None

    def _run_id(self) -> str | None:
        run = self._current_run()
        return run.id if run else None


def _summary(state: ClusterState) -> str:
    if live_of(state) is None:
        return "not set up yet"
    ready, desired = _live_pods(state)
    return f"{live_label(state)} is live, {ready} of {desired} pods ready"


# --- logging -----------------------------------------------------------------


class _HistoryLogHandler(logging.Handler):
    """Adds the server's own warnings and errors to the history. Any thread may log."""

    def __init__(self, recorder: Recorder, loop: asyncio.AbstractEventLoop):
        super().__init__(level=logging.WARNING)
        self._recorder = recorder
        self._loop = loop

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            data = {"logger": record.name}
            if record.exc_info and record.exc_info[1] is not None:
                exc = record.exc_info[1]
                data["error"] = f"{type(exc).__name__}: {exc}"
            level = "error" if record.levelno >= logging.ERROR else "warning"
            echo = not record.name.startswith("uvicorn")  # uvicorn prints its own
            exc_info = record.exc_info
            self._loop.call_soon_threadsafe(
                lambda: self._recorder.record_log(level, message, data, echo, exc_info)
            )
        except RuntimeError:  # the event loop has closed
            pass
        except Exception:
            self.handleError(record)


def _set_up_console() -> None:
    if console.handlers:
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
    console.addHandler(handler)
    console.setLevel(logging.INFO)
    console.propagate = False
