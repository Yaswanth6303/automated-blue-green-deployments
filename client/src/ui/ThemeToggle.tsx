import { useSyncExternalStore } from 'react'

type Theme = 'light' | 'dark'

const KEY = 'bluegreen.theme' // index.html reads it too, before the first paint
const root = document.documentElement
const system = window.matchMedia('(prefers-color-scheme: dark)')

const readTheme = (): Theme => (root.dataset.theme === 'dark' ? 'dark' : 'light')

function storedTheme(): string | null {
  try {
    return localStorage.getItem(KEY)
  } catch {
    return null // storage is blocked
  }
}

function subscribe(notify: () => void) {
  const observer = new MutationObserver(notify)
  observer.observe(root, { attributeFilter: ['data-theme'] })
  // Follow the system until the user picks a theme.
  const onSystemChange = () => {
    if (!storedTheme()) root.dataset.theme = system.matches ? 'dark' : 'light'
  }
  system.addEventListener('change', onSystemChange)
  return () => {
    observer.disconnect()
    system.removeEventListener('change', onSystemChange)
  }
}

export function ThemeToggle() {
  const theme = useSyncExternalStore(subscribe, readTheme)
  const next = theme === 'dark' ? 'light' : 'dark'

  const toggle = () => {
    root.dataset.theme = next
    try {
      localStorage.setItem(KEY, next)
    } catch {
      // the choice lasts until the page is closed
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={`Switch to ${next} mode`}
      title={`Switch to ${next} mode`}
      className="grid size-9 flex-none cursor-pointer place-items-center rounded-panel border border-enamel-edge bg-enamel-raised hover:bg-enamel-hover"
    >
      <svg aria-hidden="true" viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        {theme === 'dark' ? (
          <>
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
          </>
        ) : (
          <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z" />
        )}
      </svg>
    </button>
  )
}
