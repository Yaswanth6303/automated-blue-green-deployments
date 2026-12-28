import { useEffect, useRef } from 'react'
import { formatDuration } from '../net/history'
import type { Step } from '../net/reducer'
import type { RunView } from '../net/types'

// A lamp on the track line for each step. The line is drawn inside the list's own padding,
// so the scrolling list doesn't clip the lamps.
const DOT =
  "before:absolute before:top-[7px] before:-left-[21px] before:size-2.5 before:rounded-full before:border-2 before:content-['']"
const TRACK =
  'bg-[linear-gradient(var(--color-ink),var(--color-ink))] bg-[length:2px_100%] bg-[position:8px_0] bg-no-repeat'

const RESULT = {
  running: 'text-signal-ink',
  ok: 'text-slot-green-ink',
  failed: 'text-fail-ink',
}

/** "Running for 12 s", "Succeeded in 41 s" or "Failed after 30 s". */
export function RunResult({ run, now }: { run: RunView; now: number }) {
  const end = run.finished_at ?? now
  const secs = formatDuration(end - run.started_at)
  const kind = run.finished_at === null ? 'running' : run.ok ? 'ok' : 'failed'
  const label = { running: `Running for ${secs}`, ok: `Succeeded in ${secs}`, failed: `Failed after ${secs}` }[kind]
  return <span className={`text-step--1 font-semibold ${RESULT[kind]}`}>{label}</span>
}

interface Props {
  steps: Step[]
  running: boolean
  /** Shown when there are no steps. */
  empty: string
  /** Keep the list short and scrolled to the newest step (for a run being watched live). */
  follow?: boolean
}

/** The steps Ansible announced, plus the reason if it stopped. */
export function RunSteps({ steps, running, empty, follow = false }: Props) {
  const listRef = useRef<HTMLOListElement>(null)

  useEffect(() => {
    const list = listRef.current
    if (follow && list) list.scrollTop = list.scrollHeight
  }, [follow, steps.length])

  const visible = steps.filter((s) => s.kind !== 'task')
  const last = visible.length - 1

  return (
    <ol
      ref={listRef}
      aria-live={follow ? 'polite' : undefined}
      className={`relative pl-6 ${TRACK} ${follow ? 'max-h-64 overflow-y-auto' : ''}`}
    >
      {visible.map((step, i) =>
        step.kind === 'reason' ? (
          <li
            key={i}
            className={`relative my-1 border-l-4 border-fail bg-fail-wash px-2.5 py-2 text-step--1 leading-snug text-fail-ink ${DOT} before:top-3 before:-left-[25px] before:border-fail-ink before:bg-fail`}
          >
            <strong>Stopped: </strong>
            {step.text}
          </li>
        ) : (
          <li
            key={i}
            className={`relative pt-[3px] pb-[5px] text-step--1 leading-snug ${DOT} ${
              running && i === last
                ? 'before:border-signal-ink before:bg-signal before:shadow-[0_0_8px_var(--color-signal)]'
                : 'before:border-ink before:bg-enamel'
            }`}
          >
            {step.text}
          </li>
        ),
      )}
      {visible.length === 0 && <li className="py-1 text-step--1 text-ink-soft">{empty}</li>}
    </ol>
  )
}

export function RawOutput({ log, tall = false }: { log: string[]; tall?: boolean }) {
  return (
    <details className="mt-2.5 text-step--1">
      <summary className="cursor-pointer text-ink-soft">Show raw Ansible output ({log.length} lines)</summary>
      <pre
        className={`mt-2 overflow-auto rounded-panel bg-stage p-2.5 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap text-stage-ink ${
          tall ? 'max-h-[60vh]' : 'max-h-60'
        }`}
      >
        {log.join('\n')}
      </pre>
    </details>
  )
}
