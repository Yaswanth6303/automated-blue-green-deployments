import { lazy, Suspense, useState, useSyncExternalStore, type ReactNode } from 'react'
import { isOutage, type AppState } from './net/reducer'
import { useBackend } from './net/useBackend'
import { HistoryView } from './ui/HistoryView'
import { OutageBanner } from './ui/OutageBanner'
import { RouteLamp } from './ui/RouteLamp'
import { RunLog } from './ui/RunLog'
import { ScenarioPanel } from './ui/ScenarioPanel'
import { StatsBar } from './ui/StatsBar'
import { SystemBadge } from './ui/SystemStatus'

// three.js is large: load the 3D scene in its own chunk.
const Scene = lazy(() => import('./scene/Scene').then((m) => ({ default: m.Scene })))

type View = 'live' | 'history'

const readView = (): View => (window.location.hash === '#history' ? 'history' : 'live')
const onHashChange = (notify: () => void) => {
  window.addEventListener('hashchange', notify)
  return () => window.removeEventListener('hashchange', notify)
}

export default function App() {
  const state = useBackend()
  const cluster = state.cluster
  const clusterReady = !!cluster?.reachable && !!cluster.live?.slot
  const view = useSyncExternalStore(onHashChange, readView)

  // Everything that arrives while History is open has been seen.
  const [seen, setSeen] = useState(0)
  if (view === 'history' && seen !== state.eventCount) setSeen(state.eventCount)

  return (
    <div
      className="grid gap-4 p-4 max-[1100px]:grid-cols-1 min-[1101px]:h-screen min-[1101px]:grid-cols-[minmax(0,1fr)_400px] min-[1101px]:grid-rows-[auto_minmax(0,1fr)]"
    >
      <header className="col-span-full flex flex-wrap items-center gap-x-8 gap-y-3 border-b-2 border-enamel-edge pb-3">
        <div>
          <h1 className="font-cond text-step-3 leading-none font-bold">Blue-Green Live</h1>
          <p className="text-step--1 text-ink-soft">Kubernetes traffic switching, driven by Ansible</p>
        </div>
        <RouteLamp cluster={cluster} />
        <ViewSwitch view={view} unseen={state.eventCount - seen} />
        <SystemBadge connected={state.connected} system={state.system} />
      </header>

      {view === 'history' ? (
        <HistoryView state={state} clusterReady={clusterReady} />
      ) : (
        <LiveView state={state} clusterReady={clusterReady} />
      )}
    </div>
  )
}

function LiveView({ state, clusterReady }: { state: AppState; clusterReady: boolean }) {
  const cluster = state.cluster
  return (
    <>
      <main className="grid min-h-0 grid-rows-[minmax(0,1fr)_auto] gap-3">
        <div
          aria-label="Live traffic view"
          className="relative grid min-h-[360px] place-items-center overflow-hidden rounded-panel border-6 border-enamel-deep bg-stage text-stage-ink shadow-[inset_0_0_0_1px_var(--color-enamel-edge)]"
        >
          {isOutage(state) && <OutageBanner cluster={cluster} stats={state.stats} />}
          {state.connected && clusterReady && cluster ? (
            <Suspense fallback={<StageMessage>Loading the 3D view…</StageMessage>}>
              <Scene cluster={cluster} recent={state.recent} podRates={state.stats?.by_pod} />
            </Suspense>
          ) : (
            <StageMessage>
              {!state.connected
                ? "Can't reach the control-panel server on port 8000. Start it, and this page reconnects on its own."
                : 'The cluster isn\'t running. Press “Set up cluster” to create it.'}
            </StageMessage>
          )}
        </div>
        <StatsBar stats={state.stats} live={cluster?.live ?? null} load={state.load} connected={state.connected} />
      </main>

      {/* Scenarios scroll on their own; the Ansible log stays pinned in view during a run. */}
      <aside className="flex min-h-0 flex-col gap-4">
        <div className="min-h-0 flex-1 pr-1 min-[1101px]:overflow-y-auto">
          <ScenarioPanel
            scenarios={state.scenarios}
            run={state.run}
            simulation={state.simulation}
            connected={state.connected}
            clusterReady={clusterReady}
          />
        </div>
        <div className="flex-none border-t-2 border-enamel-edge pt-3 pr-1 min-[1101px]:max-h-[48%] min-[1101px]:overflow-y-auto">
          <RunLog run={state.run} steps={state.steps} log={state.log} />
        </div>
      </aside>
    </>
  )
}

function ViewSwitch({ view, unseen }: { view: View; unseen: number }) {
  const link =
    'flex items-center gap-2 rounded-panel px-3.5 py-1 font-cond text-step-1 font-semibold hover:bg-enamel-hover aria-[current]:bg-ink aria-[current]:text-enamel-hover'
  return (
    <nav aria-label="View" className="flex gap-1 rounded-panel border border-enamel-edge bg-enamel-deep p-1 min-[1101px]:ml-auto">
      <a href="#live" aria-current={view === 'live' ? 'page' : undefined} className={link}>
        Live
      </a>
      <a href="#history" aria-current={view === 'history' ? 'page' : undefined} className={link}>
        History
        {view === 'live' && unseen > 0 && (
          <span className="rounded-full bg-signal px-2 font-sans text-xs leading-5 font-semibold text-ink">
            {unseen > 99 ? '99+' : unseen} new
          </span>
        )}
      </a>
    </nav>
  )
}

function StageMessage({ children }: { children: ReactNode }) {
  return <p className="max-w-[44ch] p-6 text-center text-step-1 text-stage-dim">{children}</p>
}
