import { describe, expect, test } from 'vitest'
import {
  filterQuery,
  formatDuration,
  formatTime,
  groupByDay,
  hasMoreAfterLatest,
  matchesFilter,
  mergeEvents,
  mergeLatestPage,
  type HistoryFilter,
} from '../../src/net/history'
import type { HistoryEvent } from '../../src/net/types'

const event = (id: number, over: Partial<HistoryEvent> = {}): HistoryEvent => ({
  id, ts: id, level: 'info', category: 'pod', message: `event ${id}`, data: {}, run_id: null, ...over,
})
const events = (...ids: number[]) => ids.map((id) => event(id))
const ids = (list: HistoryEvent[]) => list.map((e) => e.id)
const at = (...local: [number, number, number, number?, number?, number?]) => new Date(...local).getTime() / 1000

describe('filters', () => {
  test('match by category, or by level for problems', () => {
    const crash = event(1, { level: 'error' })
    const warning = event(2, { level: 'warning', category: 'system' })
    const ready = event(3, { level: 'success' })
    const matching = (filter: HistoryFilter) => ids([crash, warning, ready].filter((e) => matchesFilter(e, filter)))

    expect(matching('all')).toEqual([1, 2, 3])
    expect(matching('pod')).toEqual([1, 3])
    expect(matching('system')).toEqual([2])
    expect(matching('version')).toEqual([])
    expect(matching('problems')).toEqual([1, 2])
  })

  test('ask the server for the same thing', () => {
    expect(filterQuery('all')).toEqual({})
    expect(filterQuery('version')).toEqual({ category: 'version' })
    expect(filterQuery('problems')).toEqual({ problems: true })
  })
})

describe('merging', () => {
  test('mergeEvents: newest first, each event once, whatever the order', () => {
    expect(ids(mergeEvents(events(5, 4, 3), events(4, 5, 6, 7)))).toEqual([7, 6, 5, 4, 3])
    expect(mergeEvents([], [])).toEqual([])
  })

  test('mergeLatestPage keeps older pages when the new page meets them', () => {
    const merged = mergeLatestPage(events(5, 4, 3, 2), { events: events(7, 6, 5), has_more: true })

    expect(ids(merged)).toEqual([7, 6, 5, 4, 3, 2])
  })

  test('mergeLatestPage starts again rather than leave a hole', () => {
    const page = { events: events(20, 19, 18), has_more: true }

    expect(ids(mergeLatestPage(events(5, 4, 3), page))).toEqual([20, 19, 18])
    expect(ids(mergeLatestPage(events(5, 4, 3), { ...page, has_more: false }))).toEqual([20, 19, 18, 5, 4, 3])
    expect(ids(mergeLatestPage([], page))).toEqual([20, 19, 18])
  })

  test('hasMoreAfterLatest follows the end of the merged list', () => {
    const page = { events: events(7, 6, 5), has_more: true }
    const after = (known: HistoryEvent[], hadMore: boolean) =>
      hasMoreAfterLatest(mergeLatestPage(known, page), page, hadMore)

    expect(after([], false)).toBe(true)
    expect(after(events(5, 4, 3), false)).toBe(false) // everything older was already loaded
    expect(after(events(5, 4, 3), true)).toBe(true)
    expect(after(events(2, 1), false)).toBe(true) // didn't meet: 4 and 3 are still on the server
    expect(hasMoreAfterLatest(events(7, 6, 5), { ...page, has_more: false }, true)).toBe(false)
    expect(hasMoreAfterLatest([], { events: [], has_more: false }, false)).toBe(false)
  })
})

describe('days and times', () => {
  test('groups by local day with readable labels', () => {
    const now = new Date(2026, 11, 28, 14, 0)
    const groups = groupByDay(
      [
        event(5, { ts: at(2026, 11, 28, 0, 0, 1) }),
        event(4, { ts: at(2026, 11, 27, 23, 59, 59) }),
        event(3, { ts: at(2026, 11, 27, 9) }),
        event(2, { ts: at(2026, 11, 1, 9) }),
        event(1, { ts: at(2025, 11, 28, 9) }),
      ],
      now,
    )

    expect(groups.map((g) => ids(g.events))).toEqual([[5], [4, 3], [2], [1]])
    expect(groups.map((g) => g.key)).toEqual(['2026-12-28', '2026-12-27', '2026-12-01', '2025-12-28'])
    expect(groups.slice(0, 2).map((g) => g.label)).toEqual(['Today', 'Yesterday'])
    expect(groups[2].label).not.toContain('2026')
    expect(groups[3].label).toContain('2025')
  })

  test('yesterday works across a month and year boundary', () => {
    expect(groupByDay([event(1, { ts: at(2026, 11, 31, 12) })], new Date(2027, 0, 1, 8))[0].label).toBe('Yesterday')
  })

  test('formatTime shows seconds; formatDuration switches to minutes', () => {
    expect(formatTime(at(2026, 11, 28, 14, 3, 7))).toMatch(/03.07/)
    expect([0, 41.4, 59.6, 125, -1].map(formatDuration)).toEqual(['0 s', '41 s', '1 min 0 s', '2 min 5 s', '0 s'])
  })
})
