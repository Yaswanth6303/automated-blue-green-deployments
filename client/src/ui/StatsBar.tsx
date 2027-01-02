import type { LoadSettings, Stats } from '../net/types'
import { TrafficControl } from './TrafficControl'

interface Props {
  stats: Stats | null
  load: LoadSettings
  connected: boolean
}

const TONE: Record<string, string> = {
  blue: 'text-slot-blue-ink',
  green: 'text-slot-green-ink',
  bad: 'text-fail-ink',
}

export function StatsBar({ stats, load, connected }: Props) {
  const success = stats ? stats.success_pct : null

  return (
    <section
      aria-label="Traffic"
      className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-panel border border-enamel-edge bg-enamel-deep px-4 py-2"
    >
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <Meter value={stats ? stats.rps.toFixed(0) : '–'} unit="requests/s" />
        <Meter
          value={success === null ? '–' : `${success.toFixed(0)}%`}
          unit="succeeded"
          tone={success !== null && success < 90 ? 'bad' : undefined}
        />
        <Meter
          value={stats?.p95_ms == null ? '–' : `${stats.p95_ms.toFixed(0)} ms`}
          unit="p95 latency"
        />
        <Meter value={stats ? String(stats.by_slot.blue ?? 0) : '–'} unit="to Blue" tone="blue" />
        <Meter value={stats ? String(stats.by_slot.green ?? 0) : '–'} unit="to Green" tone="green" />
        <Meter
          value={stats ? String(stats.by_slot.error ?? 0) : '–'}
          unit="failed"
          tone={stats?.by_slot.error ? 'bad' : undefined}
        />
      </div>
      <TrafficControl load={load} connected={connected} />
    </section>
  )
}

function Meter({ value, unit, tone }: { value: string; unit: string; tone?: string }) {
  return (
    <div className="grid min-w-16">
      <span className={`font-cond text-step-3 leading-[1.05] font-bold ${tone ? TONE[tone] : ''}`}>{value}</span>
      <span className="text-step--1 text-ink-soft">{unit}</span>
    </div>
  )
}
