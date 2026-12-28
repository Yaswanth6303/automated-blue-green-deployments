import { useState } from 'react'
import { startSimulation, stopSimulation } from '../net/api'
import type { RunView, SimulationView } from '../net/types'

interface Props {
  simulation: SimulationView | null
  run: RunView | null
  connected: boolean
  clusterReady: boolean
}

const BUTTON =
  'cursor-pointer rounded-panel border border-b-3 px-4 py-1.5 font-cond text-step-1 leading-tight font-semibold transition-transform duration-75 active:translate-y-0.5 active:border-b active:mb-0.5 disabled:cursor-not-allowed disabled:border-b disabled:border-dashed disabled:border-enamel-edge disabled:bg-transparent disabled:text-ink-soft disabled:active:translate-y-0 disabled:active:mb-0'

/** Runs the demo sequence: several real scenarios, one after another. */
export function SimulateControl({ simulation, run, connected, clusterReady }: Props) {
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const active = simulation?.active ?? false
  const otherRun = !active && run !== null && run.finished_at === null
  const blocked = !connected
    ? 'Waiting for the server.'
    : !clusterReady
      ? 'Needs a running cluster.'
      : otherRun
        ? 'Waiting for the current run to finish.'
        : null

  const press = async (action: () => Promise<void>, what: string) => {
    setError(null)
    setPending(true)
    try {
      await action()
    } catch (e) {
      setError(`Couldn't ${what} the simulation: ${(e as Error).message}`)
    } finally {
      setPending(false)
    }
  }

  return (
    <section aria-label="Simulation" className="rounded-panel border border-enamel-edge bg-enamel-deep px-3 py-2.5">
      {active && simulation ? (
        <>
          <p role="status" className="font-cond text-step-1 leading-tight font-semibold">
            Step {simulation.step} of {simulation.total}: {simulation.title ?? 'getting ready…'}
          </p>
          <StepLamps step={simulation.step} total={simulation.total} />
          {simulation.stopping ? (
            <p className="text-step--1 font-semibold text-signal-ink">Stopping after this step…</p>
          ) : (
            <button
              type="button"
              disabled={pending || !connected}
              onClick={() => press(stopSimulation, 'stop')}
              className={`${BUTTON} border-enamel-edge bg-enamel-raised hover:bg-enamel-hover`}
            >
              Stop after this step
            </button>
          )}
        </>
      ) : (
        <>
          <div className="flex items-start gap-3">
            <button
              type="button"
              disabled={pending || blocked !== null || simulation === null}
              onClick={() => press(startSimulation, 'start')}
              className={`${BUTTON} flex-none border-ink bg-ink text-enamel-hover hover:bg-stage`}
            >
              Simulate
            </button>
            <p className="text-step--1 leading-snug text-ink-soft">
              Runs {simulation?.total || 5} real scenarios on the cluster, starting with a reset to Blue v1. Takes a few
              minutes.
              {blocked && <span className="block font-medium italic">{blocked}</span>}
            </p>
          </div>
          {simulation?.message && (
            <p
              role="status"
              className={`mt-2 border-l-4 pl-2.5 text-step--1 leading-snug ${
                simulation.ok ? 'border-slot-green text-slot-green-ink' : 'border-signal text-signal-ink'
              }`}
            >
              {simulation.message}
            </p>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="mt-2 border-l-4 border-fail bg-fail-wash px-2.5 py-2 text-step--1 text-fail-ink">
          {error}
        </p>
      )}
    </section>
  )
}

/** One lamp per step: done, running, still to come. The text above says the same. */
function StepLamps({ step, total }: { step: number; total: number }) {
  return (
    <div aria-hidden="true" className="my-2 flex items-center">
      {Array.from({ length: total }, (_, i) => (
        <span key={i} className="flex items-center not-first:flex-1">
          {i > 0 && <span className={`h-0.5 flex-1 ${i < step ? 'bg-ink' : 'bg-enamel-edge'}`} />}
          <span
            className={`size-3 rounded-full ${
              i + 1 < step
                ? 'bg-ink'
                : i + 1 === step
                  ? 'animate-lamp-pulse bg-signal shadow-[0_0_10px_var(--color-signal)]'
                  : 'bg-lamp-off'
            }`}
          />
        </span>
      ))}
    </div>
  )
}
