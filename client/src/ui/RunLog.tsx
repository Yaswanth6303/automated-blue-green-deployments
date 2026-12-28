import type { Step } from '../net/reducer'
import type { RunView } from '../net/types'
import { RawOutput, RunResult, RunSteps } from './RunSteps'
import { PANEL_HEADING } from './ScenarioPanel'
import { useNow } from './useNow'

interface Props {
  run: RunView | null
  steps: Step[]
  log: string[]
}

export function RunLog({ run, steps, log }: Props) {
  const now = useNow()

  const heading = (
    <h2 id="runlog-heading" className={PANEL_HEADING}>
      Ansible
    </h2>
  )

  if (!run) {
    return (
      <section aria-labelledby="runlog-heading">
        {heading}
        <p className="text-step--1 text-ink-soft">
          Pick a scenario. Each step Ansible takes will appear here as it happens.
        </p>
      </section>
    )
  }

  const running = run.finished_at === null
  const empty = !running
    ? 'This run finished before the page opened.'
    : now - run.started_at > 3
      ? 'This page opened partway through the run. New steps will appear here as they happen.'
      : 'Starting Ansible…'

  return (
    <section aria-labelledby="runlog-heading">
      {heading}
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <span className="font-cond text-step-1 font-semibold">{run.title}</span>
        <RunResult run={run} now={now} />
      </div>
      <RunSteps steps={steps} running={running} empty={empty} follow />
      <RawOutput log={log} />
    </section>
  )
}
