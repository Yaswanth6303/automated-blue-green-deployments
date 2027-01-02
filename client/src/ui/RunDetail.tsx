import type { AppState } from '../net/reducer'
import { formatTime } from '../net/history'
import { useRunDetail } from '../net/useHistory'
import { RawOutput, RunResult, RunSteps } from './RunSteps'
import { PANEL_HEADING } from './ScenarioPanel'
import { useNow } from './useNow'

/** One recorded run: how it went, what was live before and after, its steps and raw output. */
export function RunDetail({ runId, state, onBack }: { runId: string; state: AppState; onBack: () => void }) {
  const { detail, loading, error } = useRunDetail(runId, state)
  const now = useNow()
  const run = detail?.run.id === runId ? detail.run : null

  return (
    <section aria-labelledby="run-heading">
      <button
        type="button"
        onClick={onBack}
        className="mb-2 cursor-pointer text-step--1 font-medium underline underline-offset-2 hover:text-ink-soft"
      >
        ← Version history
      </button>
      <h2 id="run-heading" className={PANEL_HEADING}>
        {run?.title ?? 'Run'}
      </h2>
      {error && (
        <p role="alert" className="mb-2.5 border-l-4 border-fail bg-fail-wash px-2.5 py-2 text-step--1 text-fail-ink">
          Couldn't load this run: {error}
        </p>
      )}
      {!run && loading && <p className="text-step--1 text-ink-soft">Loading the run…</p>}
      {detail && run && (
        <>
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <span className="text-step--1 text-ink-soft">Started at {formatTime(run.started_at)}</span>
            <RunResult run={run} now={now} />
          </div>
          <dl className="mb-3 grid grid-cols-2 gap-2">
            <Live name="Live before" value={run.live_before} />
            <Live name="Live after" value={run.finished_at === null ? 'Still running' : run.live_after} />
          </dl>
          <RunSteps
            steps={detail.steps}
            running={run.finished_at === null}
            empty={run.finished_at === null ? 'Starting Ansible…' : (run.reason ?? 'No steps were recorded.')}
          />
          <RawOutput log={detail.log} tall />
        </>
      )}
    </section>
  )
}

function Live({ name, value }: { name: string; value: string | null }) {
  const tone = value?.startsWith('Blue') ? 'text-slot-blue-ink' : value?.startsWith('Green') ? 'text-slot-green-ink' : ''
  return (
    <div className="flex flex-col-reverse justify-end rounded-panel border border-enamel-edge bg-enamel-deep px-3 py-1.5">
      <dt className="text-step--1 text-ink-soft">{name}</dt>
      <dd className={`font-cond text-step-1 leading-tight font-bold ${tone}`}>{value ?? 'Unknown'}</dd>
    </div>
  )
}
