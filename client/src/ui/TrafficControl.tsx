import { useRef, useState } from 'react'
import { setLoad } from '../net/api'
import { MAX_LOAD_RATE, type LoadSettings } from '../net/types'

const STEP = 10
const SEND_AFTER_MS = 250 // wait for the slider to settle, so a drag is one change and not fifty

/** Turns the test traffic on or off and sets how many requests per second the server sends. */
export function TrafficControl({ load, connected }: { load: LoadSettings; connected: boolean }) {
  const [draft, setDraft] = useState<number | null>(null) // what the slider shows until the server confirms it
  const [error, setError] = useState<string | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  if (draft !== null && draft === load.rate) setDraft(null)
  const rate = draft ?? load.rate

  const send = async (enabled: boolean, newRate: number) => {
    clearTimeout(timer.current)
    setError(null)
    try {
      await setLoad(enabled, newRate)
    } catch (e) {
      setDraft(null)
      setError(`Couldn't change the traffic: ${(e as Error).message}`)
    }
  }

  const slide = (newRate: number) => {
    setDraft(newRate)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => send(load.enabled, newRate), SEND_AFTER_MS)
  }

  return (
    <div className="flex min-w-72 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
      <button
        type="button"
        role="switch"
        aria-checked={load.enabled}
        aria-label="Test traffic"
        disabled={!connected}
        onClick={() => send(!load.enabled, rate)}
        title="Turn the test traffic on or off"
        className="group flex-none cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
      >
        <span
          aria-hidden="true"
          className="relative block h-6 w-11 rounded-full bg-lamp-off transition-colors group-aria-checked:bg-ink"
        >
          <span className="absolute top-[3px] left-[3px] size-[18px] rounded-full bg-enamel-hover transition-transform group-aria-checked:translate-x-5" />
        </span>
      </button>
      <input
        type="range"
        min={STEP}
        max={MAX_LOAD_RATE}
        step={STEP}
        value={rate}
        disabled={!connected || !load.enabled}
        onChange={(e) => slide(Number(e.target.value))}
        aria-label="Requests per second to send"
        aria-valuetext={`${rate} requests per second`}
        className="min-w-32 flex-1 cursor-pointer accent-ink disabled:cursor-not-allowed disabled:opacity-50"
      />
      <span className="w-24 flex-none text-right font-cond text-step-1 font-semibold">
        {load.enabled ? `Send ${rate}/s` : 'Traffic off'}
      </span>
      {error && (
        <span role="alert" className="basis-full text-step--1 text-fail-ink">
          {error}
        </span>
      )}
    </div>
  )
}
