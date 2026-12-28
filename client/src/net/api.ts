// REST calls to the control-panel server (proxied by Vite to 127.0.0.1:8000).

import type { EventCategory, HistoryPage, RunDetail } from './types'

async function request(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(path, init)
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`
    try {
      const data = await response.json()
      if (typeof data?.detail === 'string') detail = data.detail
    } catch {
      // keep the status text
    }
    throw new Error(detail)
  }
  return response
}

async function post(path: string, body?: unknown): Promise<void> {
  await request(path, {
    method: 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  return (await request(path, { signal })).json() as Promise<T>
}

export function runScenario(id: string): Promise<void> {
  return post(`/api/scenarios/${encodeURIComponent(id)}/run`)
}

export function setLoad(enabled: boolean, rate: number): Promise<void> {
  return post('/api/load', { enabled, rate })
}

/** Run the demo sequence on the cluster. */
export function startSimulation(): Promise<void> {
  return post('/api/simulate')
}

/** Stop the demo sequence once its current step has finished. */
export function stopSimulation(): Promise<void> {
  return post('/api/simulate/stop')
}

export interface HistoryQuery {
  category?: EventCategory
  problems?: boolean
  before?: number
  limit?: number
}

/** One page of past events, newest first. */
export function fetchHistory(query: HistoryQuery = {}, signal?: AbortSignal): Promise<HistoryPage> {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) if (value !== undefined) params.set(key, String(value))
  return get(`/api/history?${params}`, signal)
}

export function fetchRun(id: string, signal?: AbortSignal): Promise<RunDetail> {
  return get(`/api/history/runs/${encodeURIComponent(id)}`, signal)
}
