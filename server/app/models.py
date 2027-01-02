"""Data shapes shared by the server and the client (client/src/net/types.ts mirrors these)."""

from typing import Any, Literal

from pydantic import BaseModel

PodPhase = Literal["pending", "starting", "ready", "crashloop", "imagefail", "terminating"]


class PodView(BaseModel):
    name: str
    slot: str
    version: str
    node: str | None
    phase: PodPhase
    restarts: int
    crashing: bool = False  # Kubernetes is in CrashLoopBackOff: it keeps restarting this pod


class ServiceView(BaseModel):
    name: str
    slot: str | None
    annotations: dict[str, str]


class ClusterState(BaseModel):
    reachable: bool
    pods: list[PodView]
    live: ServiceView | None
    preview: ServiceView | None
    replicas: dict[str, int]  # desired replicas per slot


class ScenarioView(BaseModel):
    id: str
    title: str
    description: str
    target_slot: str | None
    version: str | None
    available: bool
    reason: str | None
    warning: str | None


class RunView(BaseModel):
    id: str
    scenario_id: str
    title: str
    started_at: float
    finished_at: float | None = None
    ok: bool | None = None
    reason: str | None = None


class RequestResult(BaseModel):
    ts: float
    ok: bool
    status: int | None
    slot: str | None
    version: str | None
    pod: str | None
    latency_ms: float
    error: str | None


class Stats(BaseModel):
    rps: float
    success_pct: float
    by_slot: dict[str, int]  # keys: blue, green, error
    p95_ms: float | None = None  # 95% of requests were at least this fast; None without traffic
    by_pod: dict[str, int] = {}  # requests each pod answered, including with an error


# --- history ---------------------------------------------------------------

EventLevel = Literal["info", "success", "warning", "error"]
EventCategory = Literal["version", "pod", "run", "system"]
SystemLevel = Literal["healthy", "degraded", "outage", "offline"]


class HistoryEvent(BaseModel):
    """One thing that happened, as shown in the History timeline."""

    id: int
    ts: float
    level: EventLevel
    category: EventCategory
    message: str
    data: dict[str, Any] = {}
    run_id: str | None = None


class HistoryPage(BaseModel):
    events: list[HistoryEvent]  # newest first
    has_more: bool


class RunRecord(RunView):
    live_before: str | None = None  # e.g. "Blue v1"
    live_after: str | None = None


class RunStep(BaseModel):
    ts: float
    kind: str  # task, step or reason
    text: str


class RunDetail(BaseModel):
    run: RunRecord
    steps: list[RunStep]
    log: list[str]


class SystemStatus(BaseModel):
    level: SystemLevel
    reason: str
    since: float


class SimulationView(BaseModel):
    active: bool = False
    step: int = 0  # 1-based; 0 = never started
    total: int = 0
    title: str | None = None  # the current step
    stopping: bool = False
    ok: bool | None = None  # result of the last simulation
    message: str | None = None
