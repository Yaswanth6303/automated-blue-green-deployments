import type { ReactNode } from 'react'
import { readyCount, type AppState } from '../net/reducer'
import type { SystemLevel, SystemStatus } from '../net/types'
import { ANN } from '../net/types'

const LEVEL: Record<SystemLevel, { label: string; lamp: string; text: string }> = {
  healthy: { label: 'Healthy', lamp: 'before:bg-slot-green', text: 'text-slot-green-ink' },
  degraded: { label: 'Degraded', lamp: 'before:bg-signal', text: 'text-signal-ink' },
  outage: { label: 'Outage', lamp: 'before:bg-fail', text: 'text-fail-ink' },
  offline: { label: 'Offline', lamp: 'before:bg-lamp-off', text: 'text-ink-soft' },
}

/** Header lamp: how the whole system is doing, or that we lost the server. */
export function SystemBadge({ connected, system }: { connected: boolean; system: SystemStatus | null }) {
  const level = system ? LEVEL[system.level] : null
  const lamp = !connected ? 'text-fail-ink before:bg-fail' : (level?.lamp ?? 'before:bg-lamp-off')
  return (
    <p
      role="status"
      className={`flex items-center gap-2 text-step--1 before:size-[9px] before:flex-none before:rounded-full before:content-[''] ${lamp}`}
    >
      {!connected ? (
        'Reconnecting to server…'
      ) : level && system ? (
        <span>
          <strong className={level.text}>{level.label}</strong>
          <span className="text-ink-soft"> · {system.reason}</span>
        </span>
      ) : (
        <span className="text-ink-soft">Connected to server</span>
      )}
    </p>
  )
}

const slotName = (slot: string) => slot.charAt(0).toUpperCase() + slot.slice(1)

/** The system at a glance, above the timeline. */
export function StatusStrip({ state }: { state: AppState }) {
  const { cluster, stats, run, connected } = state
  const reachable = connected && !!cluster?.reachable
  const slot = reachable ? cluster?.live?.slot : null
  const ready = readyCount(cluster, slot)
  const desired = slot ? (cluster?.replicas[slot] ?? 0) : 0
  const running = connected && run !== null && run.finished_at === null
  const level = connected && state.system ? LEVEL[state.system.level] : null
  const traffic = reachable && stats && stats.rps > 0 ? stats.success_pct : null

  return (
    <dl aria-label="System status" className="flex flex-wrap items-stretch gap-2">
      <Cell name="System" className={level?.text ?? 'text-ink-soft'}>
        {level?.label ?? 'Unknown'}
      </Cell>
      <Cell name="Cluster" className={reachable ? '' : connected ? 'text-fail-ink' : 'text-ink-soft'}>
        {!connected ? 'Unknown' : reachable ? 'Connected' : 'Not reachable'}
      </Cell>
      <Cell name="Live now" className={slot === 'blue' ? 'text-slot-blue-ink' : slot === 'green' ? 'text-slot-green-ink' : ''}>
        {slot ? `${slotName(slot)} ${cluster?.live?.annotations[`${ANN}/live-version`] ?? ''}` : '–'}
      </Cell>
      <Cell name="Live pods ready" className={slot && ready < desired ? 'text-fail-ink' : ''}>
        {slot ? `${ready} of ${desired}` : '–'}
      </Cell>
      <Cell name="Requests succeeding" className={traffic !== null && traffic < 90 ? 'text-fail-ink' : ''}>
        {!connected ? '–' : traffic === null ? 'No traffic' : `${traffic.toFixed(0)}%`}
      </Cell>
      <Cell name="Running now" className={running ? 'text-signal-ink' : ''} grow>
        {!connected ? '–' : running ? run.title : 'Nothing'}
      </Cell>
    </dl>
  )
}

function Cell({ name, className, grow, children }: { name: string; className: string; grow?: boolean; children: ReactNode }) {
  return (
    <div
      className={`flex min-w-28 flex-col-reverse justify-end rounded-panel border border-enamel-edge bg-enamel-deep px-3.5 py-1.5 max-[560px]:flex-1 max-[560px]:basis-[45%] ${grow ? 'flex-1' : ''}`}
    >
      <dt className="text-step--1 text-ink-soft">{name}</dt>
      <dd className={`font-cond text-step-2 leading-[1.1] font-bold ${className}`}>{children}</dd>
    </div>
  )
}
