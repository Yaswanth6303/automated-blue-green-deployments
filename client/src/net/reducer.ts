import type {
  ClusterState,
  HistoryEvent,
  LoadSettings,
  RequestResult,
  RunView,
  ScenarioView,
  ServerEvent,
  SimulationView,
  Stats,
  StepKind,
  SystemStatus,
} from './types'

export const MAX_LOG = 500
export const MAX_RECENT = 300
export const MAX_LIVE_EVENTS = 2000
/** Below this success rate (with traffic flowing) the dashboard calls it an outage. */
export const OUTAGE_SUCCESS_PCT = 50

export interface Step {
  kind: StepKind | string
  text: string
}

export interface AppState {
  connected: boolean
  cluster: ClusterState | null
  scenarios: ScenarioView[]
  run: RunView | null
  steps: Step[]
  log: string[]
  stats: Stats | null
  recent: RequestResult[]
  load: LoadSettings
  system: SystemStatus | null
  simulation: SimulationView | null
  /** Events pushed since the last snapshot, oldest first. Older ones are fetched by the History view. */
  liveEvents: HistoryEvent[]
  /** Every event pushed since the page loaded; the Live tab uses it to count unseen ones. */
  eventCount: number
  /** Goes up with each (re)connect, so the History view knows to fetch again. */
  snapshots: number
}

export type Action = ServerEvent | { type: 'connection'; connected: boolean }

export const initialState: AppState = {
  connected: false,
  cluster: null,
  scenarios: [],
  run: null,
  steps: [],
  log: [],
  stats: null,
  recent: [],
  load: { enabled: true, rate: 20 },
  system: null,
  simulation: null,
  liveEvents: [],
  eventCount: 0,
  snapshots: 0,
}

const keepLast = <T,>(items: T[], max: number): T[] => (items.length > max ? items.slice(-max) : items)

export function reduce(state: AppState, action: Action): AppState {
  switch (action.type) {
    case 'connection':
      return { ...state, connected: action.connected }
    case 'snapshot':
      // A (re)connect: trust the server completely, and drop steps from a run we may have missed.
      return {
        ...state,
        cluster: action.cluster,
        scenarios: action.scenarios,
        run: action.run,
        load: action.load,
        steps: [],
        log: [],
        system: action.system,
        simulation: action.simulation,
        liveEvents: [],
        snapshots: state.snapshots + 1,
      }
    case 'history_event':
      return {
        ...state,
        liveEvents: keepLast([...state.liveEvents, action.event], MAX_LIVE_EVENTS),
        eventCount: state.eventCount + 1,
      }
    case 'system_status':
      return { ...state, system: action.system }
    case 'simulation':
      return { ...state, simulation: action.simulation }
    case 'cluster':
      return { ...state, cluster: action.cluster }
    case 'scenarios':
      return { ...state, scenarios: action.items }
    case 'requests':
      return { ...state, recent: keepLast([...state.recent, ...action.items], MAX_RECENT) }
    case 'stats':
      return { ...state, stats: action.stats }
    case 'load':
      return { ...state, load: action.load }
    case 'run_started':
      return { ...state, run: action.run, steps: [], log: [] }
    case 'run_step':
      return { ...state, steps: [...state.steps, { kind: action.kind, text: action.text }] }
    case 'run_log':
      return { ...state, log: keepLast([...state.log, action.line], MAX_LOG) }
    case 'run_finished':
      return { ...state, run: action.run }
    default:
      return state
  }
}

/** Ready pods in a slot. */
export function readyCount(cluster: ClusterState | null, slot: string | null | undefined): number {
  if (!cluster || !slot) return 0
  return cluster.pods.filter((p) => p.slot === slot && p.phase === 'ready').length
}

/**
 * Outage: users are not being served. Either the live slot has no ready pods, or traffic is
 * flowing and fewer than half the requests succeed. A cluster that isn't set up is not an outage.
 */
export function isOutage(state: AppState): boolean {
  const cluster = state.cluster
  if (!cluster || !cluster.reachable || !cluster.live?.slot) return false
  if (readyCount(cluster, cluster.live.slot) === 0) return true
  const stats = state.stats
  return !!stats && stats.rps > 0 && stats.success_pct < OUTAGE_SUCCESS_PCT
}
