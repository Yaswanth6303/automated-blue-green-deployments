import type { LoadSettings, ServiceView, Stats } from '../net/types'
import { ANN } from '../net/types'
import { TrafficControl } from './TrafficControl'

interface Props {
  stats: Stats | null
  live: ServiceView | null
  load: LoadSettings
  connected: boolean
}

const TONE: Record<string, string> = {
  blue: 'text-slot-blue-ink',
  green: 'text-slot-green-ink',
  bad: 'text-fail-ink',
}

const label = (slot?: string) => (slot ? slot.charAt(0).toUpperCase() + slot.slice(1) : '')

export function StatsBar({ stats, live, load, connected }: Props) {
  const ann = live?.annotations ?? {}
  const previousSlot = ann[`${ANN}/previous-slot`]
  const previousVersion = ann[`${ANN}/previous-version`]
  const success = stats ? stats.success_pct : null

  return (
    <section aria-label="Traffic" className="flex flex-wrap items-stretch gap-2">
      <Meter value={stats ? stats.rps.toFixed(0) : '–'} unit="requests/s" />
      <Meter
        value={success === null ? '–' : `${success.toFixed(0)}%`}
        unit="succeeded"
        tone={success !== null && success < 90 ? 'bad' : undefined}
      />
      <Meter
        value={stats?.p95_ms == null ? '–' : `${stats.p95_ms.toFixed(0)} ms`}
        unit="95% faster than"
      />
      <Meter value={stats ? String(stats.by_slot.blue ?? 0) : '–'} unit="to Blue" tone="blue" />
      <Meter value={stats ? String(stats.by_slot.green ?? 0) : '–'} unit="to Green" tone="green" />
      <Meter
        value={stats ? String(stats.by_slot.error ?? 0) : '–'}
        unit="failed"
        tone={stats?.by_slot.error ? 'bad' : undefined}
      />
      <p className="flex items-center gap-1.5 px-3.5 py-1.5 text-step--1 text-ink-soft">
        Previous release
        <strong className="font-cond text-step-1 text-ink">
          {previousSlot ? `${label(previousSlot)} ${previousVersion}` : 'none'}
        </strong>
      </p>
      <TrafficControl load={load} connected={connected} />
    </section>
  )
}

function Meter({ value, unit, tone }: { value: string; unit: string; tone?: string }) {
  return (
    <div className="grid min-w-24 rounded-panel border border-enamel-edge bg-enamel-deep px-3.5 py-1.5">
      <span className={`font-cond text-step-3 leading-[1.05] font-bold ${tone ? TONE[tone] : ''}`}>{value}</span>
      <span className="text-step--1 text-ink-soft">{unit}</span>
    </div>
  )
}
