import type { HistoryQuery } from './api'
import type { HistoryEvent, HistoryPage } from './types'

export type HistoryFilter = 'all' | 'version' | 'pod' | 'run' | 'system' | 'problems'

export interface DayGroup {
  key: string // local date, YYYY-MM-DD
  label: string
  events: HistoryEvent[]
}

export function matchesFilter(event: HistoryEvent, filter: HistoryFilter): boolean {
  if (filter === 'all') return true
  if (filter === 'problems') return event.level === 'warning' || event.level === 'error'
  return event.category === filter
}

/** The same filter, as the server's query parameters. */
export function filterQuery(filter: HistoryFilter): Pick<HistoryQuery, 'category' | 'problems'> {
  if (filter === 'all') return {}
  if (filter === 'problems') return { problems: true }
  return { category: filter }
}

/** Both lists as one, newest first, each event once. */
export function mergeEvents(a: HistoryEvent[], b: HistoryEvent[]): HistoryEvent[] {
  const byId = new Map<number, HistoryEvent>()
  for (const event of a) byId.set(event.id, event)
  for (const event of b) byId.set(event.id, event)
  return [...byId.values()].sort((x, y) => y.id - x.id)
}

/**
 * Add a freshly fetched first page to what is already loaded. If so much happened since that the
 * two don't meet, start again from the page: older events can be paged in, a hole can't be seen.
 */
export function mergeLatestPage(known: HistoryEvent[], page: HistoryPage): HistoryEvent[] {
  if (page.has_more && known.length > 0) {
    const newestKnown = Math.max(...known.map((e) => e.id))
    const oldestInPage = Math.min(...page.events.map((e) => e.id))
    if (oldestInPage > newestKnown) return mergeEvents([], page.events)
  }
  return mergeEvents(known, page.events)
}

/** Whether anything older than `merged` (from mergeLatestPage) is left on the server. */
export function hasMoreAfterLatest(merged: HistoryEvent[], page: HistoryPage, hadMore: boolean): boolean {
  if (!page.has_more) return false
  const oldest = merged.at(-1)
  const keptOlder = !!oldest && page.events.every((e) => e.id > oldest.id)
  // Older pages were already loaded, so the end of the list is where it was before.
  return keptOlder ? hadMore : true
}

const pad = (n: number) => String(n).padStart(2, '0')
const dayKey = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`

function dayLabel(day: Date, now: Date): string {
  const key = dayKey(day)
  if (key === dayKey(now)) return 'Today'
  if (key === dayKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))) return 'Yesterday'
  return day.toLocaleDateString(undefined, {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: day.getFullYear() === now.getFullYear() ? undefined : 'numeric',
  })
}

/** Events by local calendar day, in the order given. */
export function groupByDay(events: HistoryEvent[], now: Date = new Date()): DayGroup[] {
  const days = new Map<string, DayGroup>()
  for (const event of events) {
    const day = new Date(event.ts * 1000)
    const key = dayKey(day)
    const group = days.get(key)
    if (group) group.events.push(event)
    else days.set(key, { key, label: dayLabel(day, now), events: [event] })
  }
  return [...days.values()]
}

/** Local time with seconds, e.g. "2:03:07 PM". `ts` is in seconds. */
export function formatTime(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString(undefined, {
    hour: 'numeric',
    minute: '2-digit',
    second: '2-digit',
  })
}

export function formatDuration(secs: number): string {
  const total = Math.max(0, Math.round(secs))
  return total < 60 ? `${total} s` : `${Math.floor(total / 60)} min ${total % 60} s`
}
