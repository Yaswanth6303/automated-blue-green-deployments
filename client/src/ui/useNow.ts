import { useEffect, useState } from 'react'

/** Current time in seconds, ticking once a second (keeps "Running for N s" live). */
export function useNow(): number {
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000)
    return () => clearInterval(timer)
  }, [])
  return now
}
