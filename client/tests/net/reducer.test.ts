import { describe, expect, test } from 'vitest'
import { initialState, isOutage, MAX_LIVE_EVENTS, MAX_LOG, MAX_RECENT, reduce, type AppState } from '../../src/net/reducer'
import type { ClusterState, HistoryEvent, PodView, RequestResult, RunView, ServerEvent } from '../../src/net/types'

const run = (over: Partial<RunView> = {}): RunView => ({
  id: 'r1', scenario_id: 'release', title: 'Release v2 → Green', started_at: 1,
  finished_at: null, ok: null, reason: null, ...over,
})

const pod = (slot: string, phase: PodView['phase'] = 'ready', name = `${slot}-1`): PodView => ({
  name, slot, version: 'v1', node: 'bluegreen-worker', phase, restarts: 0, crashing: false,
})

const cluster = (liveSlot: string | null, pods: PodView[]): ClusterState => ({
  reachable: true,
  pods,
  live: liveSlot ? { name: 'app-live', slot: liveSlot, annotations: {} } : null,
  preview: null,
  replicas: {},
})

const request = (ts: number, ok = true): RequestResult => ({
  ts, ok, status: ok ? 200 : 500, slot: 'blue', version: 'v1', pod: 'p', latency_ms: 3, error: ok ? null : 'http 500',
})

const event = (id: number): HistoryEvent => ({
  id, ts: id, level: 'info', category: 'pod', message: `event ${id}`, data: {}, run_id: null,
})

const snapshot = (over: Partial<Extract<ServerEvent, { type: 'snapshot' }>> = {}): ServerEvent => ({
  type: 'snapshot', cluster: cluster('blue', [pod('blue')]), scenarios: [], run: null,
  load: { enabled: true, rate: 20 },
  system: { level: 'healthy', reason: 'Blue v1 is serving traffic', since: 1 },
  simulation: { active: false, step: 0, total: 5, title: null, stopping: false, ok: null, message: null },
  ...over,
})

describe('reduce', () => {
  test('snapshot replaces previous state', () => {
    const stale: AppState = {
      ...initialState, run: run(), steps: [{ kind: 'step', text: 'old' }], log: ['old line'],
    }

    const next = reduce(stale, snapshot({ run: null }))

    expect(next.run).toBeNull()
    expect(next.steps).toEqual([])
    expect(next.log).toEqual([])
    expect(next.cluster?.live?.slot).toBe('blue')
    expect(next.load).toEqual({ enabled: true, rate: 20 })
  })

  test('snapshot during a run keeps the run but not stale steps', () => {
    const next = reduce({ ...initialState, steps: [{ kind: 'step', text: 'old' }] }, snapshot({ run: run() }))

    expect(next.run?.id).toBe('r1')
    expect(next.steps).toEqual([])
  })

  test('run_started resets steps and log', () => {
    const before: AppState = { ...initialState, steps: [{ kind: 'step', text: 'x' }], log: ['x'] }

    const next = reduce(before, { type: 'run_started', run: run() })

    expect(next.run?.title).toBe('Release v2 → Green')
    expect(next.steps).toEqual([])
    expect(next.log).toEqual([])
  })

  test('run_step and run_log append, log capped at MAX_LOG', () => {
    let state = reduce(initialState, { type: 'run_step', kind: 'step', text: 'deploying' })
    for (let i = 0; i < MAX_LOG + 10; i++) state = reduce(state, { type: 'run_log', line: `line ${i}` })

    expect(state.steps).toEqual([{ kind: 'step', text: 'deploying' }])
    expect(state.log).toHaveLength(MAX_LOG)
    expect(state.log.at(-1)).toBe(`line ${MAX_LOG + 9}`)
  })

  test('requests appended and capped at MAX_RECENT', () => {
    const items = Array.from({ length: MAX_RECENT + 20 }, (_, i) => request(i))

    const next = reduce(initialState, { type: 'requests', items })

    expect(next.recent).toHaveLength(MAX_RECENT)
    expect(next.recent.at(-1)?.ts).toBe(MAX_RECENT + 19)
  })

  test('run_finished stores result', () => {
    const started = reduce(initialState, { type: 'run_started', run: run() })

    const next = reduce(started, { type: 'run_finished', run: run({ ok: false, reason: 'smoke test failed (0/10 ok)', finished_at: 9 }) })

    expect(next.run?.ok).toBe(false)
    expect(next.run?.reason).toBe('smoke test failed (0/10 ok)')
  })

  test('connection event sets connected', () => {
    expect(reduce(initialState, { type: 'connection', connected: true }).connected).toBe(true)
  })

  test('load event updates the traffic settings', () => {
    const load = { enabled: false, rate: 150 }

    expect(reduce(initialState, { type: 'load', load }).load).toEqual(load)
  })

  test('stats, cluster and scenarios replace their part', () => {
    let state = reduce(initialState, { type: 'stats', stats: { rps: 20, success_pct: 100, by_slot: { blue: 20, green: 0, error: 0 }, p95_ms: 20, by_pod: {} } })
    state = reduce(state, { type: 'cluster', cluster: cluster('green', [pod('green')]) })

    expect(state.stats?.rps).toBe(20)
    expect(state.cluster?.live?.slot).toBe('green')
  })
})

describe('reduce: history, status and simulation', () => {
  test('history events are kept in order, capped, and all counted', () => {
    let state = initialState
    for (let id = 1; id <= MAX_LIVE_EVENTS + 5; id++) state = reduce(state, { type: 'history_event', event: event(id) })

    expect(state.liveEvents).toHaveLength(MAX_LIVE_EVENTS)
    expect(state.liveEvents.at(-1)?.id).toBe(MAX_LIVE_EVENTS + 5)
    expect(state.eventCount).toBe(MAX_LIVE_EVENTS + 5)
  })

  test('a reconnect asks for a refetch but keeps the count of events seen', () => {
    let state = reduce(initialState, snapshot())
    state = reduce(state, { type: 'history_event', event: event(1) })

    state = reduce(state, snapshot())

    expect(state.snapshots).toBe(2)
    expect(state.liveEvents).toEqual([])
    expect(state.eventCount).toBe(1)
  })

  test('status and simulation come with the snapshot, then update on their own', () => {
    let state = reduce(initialState, snapshot())
    expect(state.system?.level).toBe('healthy')
    expect(state.simulation?.active).toBe(false)

    state = reduce(state, { type: 'system_status', system: { level: 'outage', reason: 'no ready pods', since: 5 } })
    state = reduce(state, {
      type: 'simulation',
      simulation: { active: true, step: 2, total: 5, title: 'Release v2 → Green', stopping: false, ok: null, message: null },
    })

    expect(state.system).toEqual({ level: 'outage', reason: 'no ready pods', since: 5 })
    expect(state.simulation).toMatchObject({ active: true, step: 2 })
  })
})

describe('isOutage', () => {
  test('true when live slot has zero ready pods', () => {
    const state = { ...initialState, cluster: cluster('blue', [pod('blue', 'crashloop'), pod('green')]) }

    expect(isOutage(state)).toBe(true)
  })

  test('true when rps>0 and success<50', () => {
    const state: AppState = {
      ...initialState,
      cluster: cluster('green', [pod('green')]),
      stats: { rps: 20, success_pct: 30, by_slot: { blue: 0, green: 6, error: 14 }, p95_ms: 20, by_pod: {} },
    }

    expect(isOutage(state)).toBe(true)
  })

  test('false when healthy', () => {
    const state: AppState = {
      ...initialState,
      cluster: cluster('blue', [pod('blue')]),
      stats: { rps: 20, success_pct: 100, by_slot: { blue: 20, green: 0, error: 0 }, p95_ms: 20, by_pod: {} },
    }

    expect(isOutage(state)).toBe(false)
  })

  test('false before setup', () => {
    expect(isOutage({ ...initialState, cluster: cluster(null, []) })).toBe(false)
    expect(isOutage({ ...initialState, cluster: { ...cluster(null, []), reachable: false } })).toBe(false)
    expect(isOutage(initialState)).toBe(false)
  })
})
