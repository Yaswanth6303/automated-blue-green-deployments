import { useState } from 'react'
import { runScenario } from '../net/api'
import type { RunView, ScenarioView, SimulationView } from '../net/types'
import { SimulateControl } from './SimulateControl'

export const PANEL_HEADING = 'mb-2.5 border-b-2 border-ink pb-1.5 font-cond text-step-2 leading-tight font-bold'

const LAMP: Record<string, string> = {
  running: 'bg-signal shadow-[0_0_10px_var(--color-signal)] animate-lamp-pulse',
  off: 'bg-lamp-off shadow-[inset_0_-2px_0_rgb(0_0_0/0.2)]',
  blue: 'bg-slot-blue shadow-[inset_0_-2px_0_rgb(0_0_0/0.2)]',
  green: 'bg-slot-green shadow-[inset_0_-2px_0_rgb(0_0_0/0.2)]',
  neutral: 'bg-ink shadow-[inset_0_-2px_0_rgb(0_0_0/0.2)]',
}

const NOTE: Record<string, string> = {
  running: 'font-semibold text-signal-ink',
  warning: 'font-semibold text-signal-ink',
  reason: 'font-medium italic text-ink-soft',
}

interface Group {
  name: string
  ids: string[]
  /** Starts closed, so the everyday buttons stay in view. */
  folded?: boolean
}

// Grouped by what the button is for. Within a group the order follows the plan.
const GROUPS: Group[] = [
  { name: 'Release', ids: ['release'] },
  { name: 'Recover', ids: ['rollback', 'reset'] },
  { name: 'Disrupt', ids: ['kill-pod', 'decommission'] },
  {
    name: 'Releases that go wrong',
    ids: ['release-crash', 'release-bad-image', 'release-smoke-fail', 'release-post-switch-fail', 'release-no-fallback'],
    folded: true,
  },
  { name: 'Cluster setup', ids: ['setup'], folded: true },
]

interface Props {
  scenarios: ScenarioView[]
  run: RunView | null
  simulation: SimulationView | null
  connected: boolean
  clusterReady: boolean
}

export function ScenarioPanel({ scenarios, run, simulation, connected, clusterReady }: Props) {
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState<string | null>(null)
  const byId = new Map(scenarios.map((s) => [s.id, s]))
  const running = run && run.finished_at === null ? run.scenario_id : null
  // Before setup, the only useful button is Set up: show its group first.
  const groups = clusterReady ? GROUPS : [{ ...GROUPS[4], folded: false }, ...GROUPS.slice(0, 4)]

  const start = async (scenario: ScenarioView) => {
    setError(null)
    setPending(scenario.id)
    try {
      await runScenario(scenario.id)
    } catch (e) {
      setError(`Couldn't start “${scenario.title}”: ${(e as Error).message}`)
    } finally {
      setPending(null)
    }
  }

  return (
    <section aria-labelledby="scenarios-heading">
      <h2 id="scenarios-heading" className={PANEL_HEADING}>
        Scenarios
      </h2>
      <div className="mb-3.5">
        <SimulateControl simulation={simulation} run={run} connected={connected} clusterReady={clusterReady} />
      </div>
      {error && (
        <p role="alert" className="mb-2.5 border-l-4 border-fail bg-fail-wash px-2.5 py-2 text-step--1 text-fail-ink">
          {error}
        </p>
      )}
      {scenarios.length === 0 && <p className="text-ink-soft">Waiting for the server…</p>}
      {groups.map((group) => {
        const items = group.ids.map((id) => byId.get(id)).filter((s): s is ScenarioView => !!s)
        if (items.length === 0) return null
        const buttons = (
          <ul className="mt-1.5 grid gap-1.5">
            {items.map((s) => (
              <li key={s.id}>
                <ScenarioButton
                  // While running, show what was started (the computed title moves on once traffic switches).
                  scenario={running === s.id && run ? { ...s, title: run.title } : s}
                  running={running === s.id}
                  pending={pending === s.id}
                  onStart={() => start(s)}
                />
              </li>
            ))}
          </ul>
        )
        const name = <h3 className="inline font-cond text-step-1 leading-tight font-semibold">{group.name}</h3>
        return group.folded ? (
          <details key={group.name} className="mt-3.5">
            <summary className="cursor-pointer">{name}</summary>
            {buttons}
          </details>
        ) : (
          <div key={group.name} className="mt-3.5">
            {name}
            {buttons}
          </div>
        )
      })}
    </section>
  )
}

function ScenarioButton({
  scenario,
  running,
  pending,
  onStart,
}: {
  scenario: ScenarioView
  running: boolean
  pending: boolean
  onStart: () => void
}) {
  const lamp = running ? 'running' : !scenario.available ? 'off' : (scenario.target_slot ?? 'neutral')
  // While any run is going, the log says so; don't repeat it on every button.
  const busy = scenario.reason === 'another run in progress'
  const note = running ? 'Running now' : scenario.available ? scenario.warning : busy ? null : scenario.reason
  const noteKind = running ? 'running' : scenario.available ? 'warning' : 'reason'
  return (
    <button
      type="button"
      disabled={!scenario.available || pending}
      onClick={onStart}
      title={scenario.description}
      aria-describedby={`desc-${scenario.id}`}
      className="group flex w-full cursor-pointer items-start gap-3 rounded-panel border border-b-3 border-enamel-edge bg-enamel-raised px-3 py-1.5 text-left transition-transform duration-75 hover:bg-enamel-hover active:translate-y-0.5 active:border-b active:mb-0.5 disabled:cursor-not-allowed disabled:border-b disabled:border-dashed disabled:bg-transparent disabled:active:translate-y-0 disabled:active:mb-0"
    >
      <span aria-hidden="true" className={`mt-1 size-3.5 flex-none rounded-full ${LAMP[lamp]}`} />
      <span className="grid gap-px">
        <span className="font-cond text-step-1 leading-[1.15] font-semibold group-disabled:text-ink-soft">
          {scenario.title}
        </span>
        <span id={`desc-${scenario.id}`} className="sr-only">
          {scenario.description}
        </span>
        {note && <span className={`mt-0.5 text-step--1 ${NOTE[noteKind]}`}>{note}</span>}
      </span>
    </button>
  )
}
