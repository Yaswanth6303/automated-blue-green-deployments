import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { fetchHistory, fetchRun } from './api'
import {
  filterQuery,
  hasMoreAfterLatest,
  matchesFilter,
  mergeEvents,
  mergeLatestPage,
  type HistoryFilter,
} from './history'
import type { AppState } from './reducer'
import type { HistoryEvent, RunDetail } from './types'

interface Loaded {
  key: string // which first-page request this answers
  filter: HistoryFilter
  events: HistoryEvent[]
  hasMore: boolean
  error: string | null
}

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error))

/** The timeline for one filter: past events from the server plus the ones pushed live. */
export function useHistory(filter: HistoryFilter, state: AppState) {
  const { liveEvents, snapshots } = state
  const [attempt, setAttempt] = useState(0)
  const key = `${filter}:${snapshots}:${attempt}`
  const [loaded, setLoaded] = useState<Loaded>({ key: '', filter, events: [], hasMore: false, error: null })
  const [loadingOlder, setLoadingOlder] = useState<AbortController | null>(null)
  const olderRequest = useRef<AbortController | null>(null)

  // Never show one filter's results under another.
  const current = loaded.filter === filter ? loaded : null
  const known = current?.events
  const hasMore = current?.hasMore ?? false
  // Before the first snapshot there is no server to ask yet.
  const loadingLatest = loaded.key !== key

  useEffect(() => {
    if (snapshots === 0) return
    const controller = new AbortController()
    fetchHistory(filterQuery(filter), controller.signal).then(
      (page) => {
        if (controller.signal.aborted) return
        setLoaded((prev) => {
          const mine = prev.filter === filter
          const events = mergeLatestPage(mine ? prev.events : [], page)
          return { key, filter, events, hasMore: hasMoreAfterLatest(events, page, mine && prev.hasMore), error: null }
        })
      },
      (error) => {
        if (controller.signal.aborted) return
        setLoaded((prev) => ({
          ...(prev.filter === filter ? prev : { events: [], hasMore: false }),
          key,
          filter,
          error: messageOf(error),
        }))
      },
    )
    return () => {
      controller.abort()
      // An older page asked for before this point may no longer join up with the new list.
      olderRequest.current?.abort()
      olderRequest.current = null
    }
  }, [filter, snapshots, key])

  const loadOlder = useCallback(() => {
    const oldest = known?.at(-1)
    if (!oldest || !hasMore || loadingLatest || olderRequest.current) return
    const controller = new AbortController()
    olderRequest.current = controller
    setLoadingOlder(controller)
    fetchHistory({ ...filterQuery(filter), before: oldest.id }, controller.signal)
      .then(
        (page) => {
          if (controller.signal.aborted) return
          setLoaded((prev) => ({
            ...prev,
            events: mergeEvents(prev.events, page.events),
            hasMore: page.has_more,
            error: null,
          }))
        },
        (error) => {
          if (!controller.signal.aborted) setLoaded((prev) => ({ ...prev, error: messageOf(error) }))
        },
      )
      .finally(() => {
        if (olderRequest.current === controller) olderRequest.current = null
        setLoadingOlder((active) => (active === controller ? null : active))
      })
  }, [filter, known, hasMore, loadingLatest])

  const retry = useCallback(() => setAttempt((n) => n + 1), [])

  const events = useMemo(
    () => mergeEvents(known ?? [], liveEvents.filter((e) => matchesFilter(e, filter))),
    [known, liveEvents, filter],
  )

  return {
    events,
    hasMore,
    loading: loadingLatest || loadingOlder !== null,
    error: current?.error ?? null,
    loadOlder,
    retry,
  }
}

interface LoadedRun {
  runId: string | null
  detail: RunDetail | null
  error: string | null
}

/** One recorded run. While it is still going, its steps and output are fetched again as it moves on. */
export function useRunDetail(runId: string | null, state: AppState) {
  const { run, steps, liveEvents, snapshots } = state
  const [loaded, setLoaded] = useState<LoadedRun>({ runId: null, detail: null, error: null })

  const progress = run && run.id === runId ? `${steps.length}:${run.finished_at ?? ''}` : ''
  // The server may only see the switch just after Ansible exits; it then corrects "live after".
  const switches = useMemo(
    () => liveEvents.filter((e) => e.category === 'version' && e.run_id === runId).length,
    [liveEvents, runId],
  )

  useEffect(() => {
    if (runId === null || snapshots === 0) return
    const controller = new AbortController()
    fetchRun(runId, controller.signal).then(
      (detail) => {
        if (!controller.signal.aborted) setLoaded({ runId, detail, error: null })
      },
      (error) => {
        if (controller.signal.aborted) return
        setLoaded((prev) => ({
          runId,
          detail: prev.runId === runId ? prev.detail : null,
          error: messageOf(error),
        }))
      },
    )
    return () => controller.abort()
  }, [runId, snapshots, progress, switches])

  const mine = runId !== null && loaded.runId === runId
  return {
    detail: mine ? loaded.detail : null,
    loading: runId !== null && !mine, // refetching a run already on screen doesn't count
    error: mine ? loaded.error : null,
  }
}
