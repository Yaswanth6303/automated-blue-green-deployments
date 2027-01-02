// Mirrors server/app/models.py field for field.

export type Slot = 'blue' | 'green'

export type PodPhase = 'pending' | 'starting' | 'ready' | 'crashloop' | 'imagefail' | 'terminating'

export interface PodView {
  name: string
  slot: string
  version: string
  node: string | null
  phase: PodPhase
  restarts: number
  crashing: boolean
}

export interface ServiceView {
  name: string
  slot: string | null
  annotations: Record<string, string>
}

export interface ClusterState {
  reachable: boolean
  pods: PodView[]
  live: ServiceView | null
  preview: ServiceView | null
  replicas: Record<string, number>
}

export interface ScenarioView {
  id: string
  title: string
  description: string
  target_slot: string | null
  version: string | null
  available: boolean
  reason: string | null
  warning: string | null
}

export interface RunView {
  id: string
  scenario_id: string
  title: string
  started_at: number
  finished_at: number | null
  ok: boolean | null
  reason: string | null
}

export interface RequestResult {
  ts: number
  ok: boolean
  status: number | null
  slot: string | null
  version: string | null
  pod: string | null
  latency_ms: number
  error: string | null
}

export interface Stats {
  rps: number
  success_pct: number
  by_slot: Record<string, number>
  p95_ms: number | null // 95% of requests were at least this fast
  by_pod: Record<string, number>
}

/** Same as MAX_LOAD_RATE in server/app/config.py, which enforces it. */
export const MAX_LOAD_RATE = 300

export interface LoadSettings {
  enabled: boolean
  rate: number
}

export type StepKind = 'task' | 'step' | 'reason'

export type EventLevel = 'info' | 'success' | 'warning' | 'error'
export type EventCategory = 'version' | 'pod' | 'run' | 'system'
export type SystemLevel = 'healthy' | 'degraded' | 'outage' | 'offline'

/** One thing that happened, as shown in the History timeline. */
export interface HistoryEvent {
  id: number
  ts: number
  level: EventLevel
  category: EventCategory
  message: string
  data: Record<string, unknown>
  run_id: string | null
}

export interface HistoryPage {
  events: HistoryEvent[] // newest first
  has_more: boolean
}

export interface RunRecord extends RunView {
  live_before: string | null // e.g. "Blue v1"
  live_after: string | null
}

export interface RunStep {
  ts: number
  kind: StepKind
  text: string
}

export interface RunDetail {
  run: RunRecord
  steps: RunStep[]
  log: string[]
}

export interface SystemStatus {
  level: SystemLevel
  reason: string
  since: number
}

export interface SimulationView {
  active: boolean
  step: number // 1-based; 0 = never started
  total: number
  title: string | null
  stopping: boolean
  ok: boolean | null
  message: string | null
}

export type ServerEvent =
  | {
      type: 'snapshot'
      cluster: ClusterState
      scenarios: ScenarioView[]
      run: RunView | null
      load: LoadSettings
      system: SystemStatus
      simulation: SimulationView
    }
  | { type: 'history_event'; event: HistoryEvent }
  | { type: 'system_status'; system: SystemStatus }
  | { type: 'simulation'; simulation: SimulationView }
  | { type: 'cluster'; cluster: ClusterState }
  | { type: 'scenarios'; items: ScenarioView[] }
  | { type: 'requests'; items: RequestResult[] }
  | { type: 'stats'; stats: Stats }
  | { type: 'load'; load: LoadSettings }
  | { type: 'run_started'; run: RunView }
  | { type: 'run_log'; line: string }
  | { type: 'run_step'; kind: StepKind; text: string }
  | { type: 'run_finished'; run: RunView }

export const ANN = 'bluegreen.rvce'
