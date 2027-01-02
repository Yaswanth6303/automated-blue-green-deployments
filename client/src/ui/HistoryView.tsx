import { memo, useEffect, useRef, useState } from 'react'
import { formatTime, groupByDay, type HistoryFilter } from '../net/history'
import type { AppState } from '../net/reducer'
import type { EventCategory, EventLevel, HistoryEvent } from '../net/types'
import { useHistory } from '../net/useHistory'
import { RunDetail } from './RunDetail'
import { PANEL_HEADING } from './ScenarioPanel'
import { SimulateControl } from './SimulateControl'
import { StatusStrip } from './SystemStatus'

const FILTERS: { id: HistoryFilter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'version', label: 'Versions' },
  { id: 'pod', label: 'Pods' },
  { id: 'run', label: 'Runs' },
  { id: 'system', label: 'System' },
  { id: 'problems', label: 'Problems only' },
]

const CATEGORY: Record<EventCategory, string> = { version: 'Version', pod: 'Pod', run: 'Run', system: 'System' }

// Each level has its own mark as well as its own colour.
const LEVEL: Record<EventLevel, { mark: string; name: string; lamp: string }> = {
  info: { mark: '', name: '', lamp: 'bg-lamp-off' },
  success: { mark: '✓', name: 'OK: ', lamp: 'bg-slot-green-ink' },
  warning: { mark: '!', name: 'Warning: ', lamp: 'bg-signal-ink' },
  error: { mark: '✕', name: 'Error: ', lamp: 'bg-fail-ink' },
}

export function HistoryView({ state, clusterReady }: { state: AppState; clusterReady: boolean }) {
  const [filter, setFilter] = useState<HistoryFilter>('all')
  const [runId, setRunId] = useState<string | null>(null)
  const detailRef = useRef<HTMLDivElement>(null)

  // On a narrow page the detail sits above the timeline, so bring it into view.
  useEffect(() => {
    if (runId !== null) detailRef.current?.scrollIntoView({ block: 'nearest' })
  }, [runId])

  const back = () => {
    setRunId(null)
    detailRef.current?.focus() // the back button is about to go away
  }

  return (
    <main
      aria-label="History"
      className="col-span-full grid min-h-0 gap-4 max-[1100px]:grid-cols-1 min-[1101px]:grid-cols-[minmax(0,1fr)_400px] min-[1101px]:grid-rows-[auto_minmax(0,1fr)]"
    >
      <div className="col-span-full">
        <StatusStrip state={state} />
      </div>
      <aside className="flex min-h-0 flex-col gap-4 min-[1101px]:order-last">
        <SimulateControl
          simulation={state.simulation}
          run={state.run}
          connected={state.connected}
          clusterReady={clusterReady}
        />
        <div
          ref={detailRef}
          tabIndex={-1}
          className={`min-h-0 focus:outline-none flex-1 scroll-mt-4 pr-1 min-[1101px]:overflow-y-auto ${
            runId === null ? 'max-[1100px]:max-h-72 max-[1100px]:overflow-y-auto' : ''
          }`}
        >
          {runId === null ? (
            <VersionHistory state={state} onSelectRun={setRunId} />
          ) : (
            <RunDetail key={runId} runId={runId} state={state} onBack={back} />
          )}
        </div>
      </aside>
      <Timeline state={state} filter={filter} onFilter={setFilter} runId={runId} onSelectRun={setRunId} />
    </main>
  )
}

function Timeline({
  state,
  filter,
  onFilter,
  runId,
  onSelectRun,
}: {
  state: AppState
  filter: HistoryFilter
  onFilter: (filter: HistoryFilter) => void
  runId: string | null
  onSelectRun: (id: string) => void
}) {
  const { events, hasMore, loading, error, loadOlder, retry } = useHistory(filter, state)

  return (
    <section aria-labelledby="timeline-heading" className="flex min-h-0 flex-col">
      <div className="mb-2 flex flex-wrap items-end justify-between gap-x-4 gap-y-2 border-b-2 border-ink pb-1.5">
        <h2 id="timeline-heading" className="font-cond text-step-2 leading-tight font-bold">
          What happened
        </h2>
        <div role="group" aria-label="Show" className="flex flex-wrap gap-1.5">
          {FILTERS.map(({ id, label }) => (
            <button
              key={id}
              type="button"
              aria-pressed={filter === id}
              onClick={() => onFilter(id)}
              className="cursor-pointer rounded-panel border border-enamel-edge bg-enamel-raised px-2.5 py-0.5 text-step--1 font-medium hover:bg-enamel-hover aria-pressed:border-ink aria-pressed:bg-ink aria-pressed:text-enamel-hover"
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      {error && (
        <p role="alert" className="mb-2 border-l-4 border-fail bg-fail-wash px-2.5 py-2 text-step--1 text-fail-ink">
          Couldn't load the history: {error} <Retry onClick={retry} disabled={loading} />
        </p>
      )}
      <div className="min-h-0 flex-1 pr-1 min-[1101px]:overflow-y-auto">
        {events.length === 0 && !error && (
          <p className="py-2 text-ink-soft">
            {!state.connected ? 'Waiting for the server…' : loading ? 'Loading the history…' : filter === 'all' ? 'Nothing recorded yet.' : 'Nothing like this recorded yet.'}
          </p>
        )}
        <Days events={events} runId={runId} onSelectRun={onSelectRun} />
        {hasMore && (
          <button
            type="button"
            disabled={loading}
            onClick={loadOlder}
            className="mb-2 cursor-pointer rounded-panel border border-b-3 border-enamel-edge bg-enamel-raised px-4 py-1.5 font-medium hover:bg-enamel-hover disabled:cursor-wait disabled:text-ink-soft"
          >
            {loading ? 'Loading…' : 'Load older'}
          </button>
        )}
      </div>
    </section>
  )
}

// Test traffic updates the page ten times a second; only redraw the list when the list changes.
const Days = memo(function Days({
  events,
  runId,
  onSelectRun,
}: {
  events: HistoryEvent[]
  runId: string | null
  onSelectRun: (id: string) => void
}) {
  return groupByDay(events).map((day) => (
    <section key={day.key} aria-label={day.label}>
      <h3 className="sticky top-0 z-10 bg-enamel py-1.5 font-cond text-step-1 leading-tight font-semibold">
        {day.label}
      </h3>
      <ol className="mb-3">
        {day.events.map((event) => (
          <li key={event.id} className="border-b border-enamel-edge">
            <EventRow event={event} selected={runId !== null && event.run_id === runId} onSelectRun={onSelectRun} />
          </li>
        ))}
      </ol>
    </section>
  ))
})

function Retry({ onClick, disabled }: { onClick: () => void; disabled: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="cursor-pointer font-medium underline underline-offset-2 disabled:cursor-wait"
    >
      Try again
    </button>
  )
}

function EventRow({
  event,
  selected,
  onSelectRun,
}: {
  event: HistoryEvent
  selected: boolean
  onSelectRun: (id: string) => void
}) {
  const level = LEVEL[event.level]
  const runId = event.run_id
  const row = `grid w-full grid-cols-[4.75rem_1.125rem_minmax(0,1fr)] items-start gap-x-2.5 px-2 py-1.5 text-left ${
    event.category === 'version' ? 'bg-enamel-raised' : ''
  }`
  const content = (
    <>
      <time dateTime={new Date(event.ts * 1000).toISOString()} className="pt-[3px] text-step--1 text-ink-soft">
        {formatTime(event.ts)}
      </time>
      <span
        aria-hidden="true"
        className={`mt-[3px] grid size-[18px] place-items-center rounded-full text-[11px] leading-none font-bold text-enamel-hover ${level.lamp}`}
      >
        {level.mark}
      </span>
      <span className="flex min-w-0 flex-wrap items-baseline justify-between gap-x-3">
        <span className={`min-w-0 break-words ${event.category === 'version' ? 'font-semibold' : ''}`}>
          <span className="sr-only">{level.name}</span>
          {event.message}
        </span>
        <span className="text-step--1 text-ink-soft">
          {CATEGORY[event.category]}
          {/* Rows that open a run say so; the others keep the same space, so the labels line up. */}
          <span aria-hidden="true" className={`ml-1.5 font-bold ${runId === null ? 'invisible' : 'text-ink'}`}>
            ›
          </span>
        </span>
      </span>
    </>
  )
  if (runId === null) return <div className={row}>{content}</div>
  return (
    <button
      type="button"
      aria-pressed={selected}
      title="Show the run this belongs to"
      onClick={() => onSelectRun(runId)}
      className={`${row} cursor-pointer hover:bg-enamel-hover aria-pressed:bg-enamel-hover aria-pressed:shadow-[inset_4px_0_0_var(--color-ink)]`}
    >
      {content}
    </button>
  )
}

/** Every change of the live version: when, from what to what, and which run did it. */
function VersionHistory({ state, onSelectRun }: { state: AppState; onSelectRun: (id: string) => void }) {
  const { events, hasMore, loading, error, loadOlder, retry } = useHistory('version', state)

  return (
    <section aria-labelledby="versions-heading">
      <h2 id="versions-heading" className={PANEL_HEADING}>
        Version history
      </h2>
      {error && (
        <p className="text-step--1 text-fail-ink">
          Couldn't load the versions: {error} <Retry onClick={retry} disabled={loading} />
        </p>
      )}
      {events.length === 0 && !error && (
        <p className="text-step--1 text-ink-soft">
          {!state.connected
            ? 'Waiting for the server…'
            : loading
              ? 'Loading…'
              : "Traffic hasn't moved yet. Each change of the live version will be listed here."}
        </p>
      )}
      {groupByDay(events).map((day) => (
        <div key={day.key} className="mb-3">
          <h3 className="text-step--1 font-semibold text-ink-soft">{day.label}</h3>
          <ol>
            {day.events.map((event) => (
              <li key={event.id} className="grid grid-cols-[4.75rem_minmax(0,1fr)] gap-x-2.5 border-b border-enamel-edge py-1.5">
                <time dateTime={new Date(event.ts * 1000).toISOString()} className="pt-0.5 text-step--1 text-ink-soft">
                  {formatTime(event.ts)}
                </time>
                <div>
                  <p className="font-cond text-step-1 leading-tight font-bold">
                    <Release slot={event.data.from_slot} version={event.data.from_version} />
                    <span className="sr-only"> to </span>
                    <span aria-hidden="true"> → </span>
                    <Release slot={event.data.to_slot} version={event.data.to_version} />
                  </p>
                  <Cause event={event} onSelectRun={onSelectRun} />
                </div>
              </li>
            ))}
          </ol>
        </div>
      ))}
      {hasMore && (
        <button
          type="button"
          disabled={loading}
          onClick={loadOlder}
          className="cursor-pointer text-step--1 font-medium underline underline-offset-2 disabled:cursor-wait"
        >
          {loading ? 'Loading…' : 'Load older'}
        </button>
      )}
    </section>
  )
}

function Cause({ event, onSelectRun }: { event: HistoryEvent; onSelectRun: (id: string) => void }) {
  const runId = event.run_id
  if (runId === null) return <p className="text-step--1 text-ink-soft">Changed outside the dashboard</p>
  return (
    <button
      type="button"
      onClick={() => onSelectRun(runId)}
      className="cursor-pointer text-left text-step--1 text-ink-soft underline underline-offset-2 hover:text-ink"
    >
      {typeof event.data.run_title === 'string' ? event.data.run_title : 'Show the run'}
    </button>
  )
}

function Release({ slot, version }: { slot: unknown; version: unknown }) {
  if (slot !== 'blue' && slot !== 'green') return <span className="text-ink-soft">Nothing</span>
  return (
    <span className={slot === 'blue' ? 'text-slot-blue-ink' : 'text-slot-green-ink'}>
      {slot === 'blue' ? 'Blue' : 'Green'} {String(version ?? '')}
    </span>
  )
}
