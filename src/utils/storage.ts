import { useEffect, useState } from 'react'

export function usePersistedState<T>(key: string, defaultValue: T, allowed?: readonly T[]): [T, (next: T | ((prev: T) => T)) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(key)
      if (raw === null) return defaultValue
      const parsed = JSON.parse(raw) as T
      if (allowed && !allowed.includes(parsed)) return defaultValue
      return parsed
    } catch {
      return defaultValue
    }
  })

  useEffect(() => {
    try {
      localStorage.setItem(key, JSON.stringify(value))
    } catch {
      // ignore storage errors
    }
  }, [key, value])

  return [value, setValue]
}

const LEGACY_PREFIX = 'agent_spending_'
const PREFIX = 'tokentab_'

/** Settings were saved under "agent_spending_*" before the app was called Tokentab. Copy them over once and drop the old keys. */
export function migrateLegacyStorage(storage: Pick<Storage, 'length' | 'key' | 'getItem' | 'setItem' | 'removeItem'>): number {
  const legacy: string[] = []
  for (let i = 0; i < storage.length; i++) {
    const k = storage.key(i)
    if (k && k.startsWith(LEGACY_PREFIX)) legacy.push(k)
  }
  let moved = 0
  for (const k of legacy) {
    const next = PREFIX + k.slice(LEGACY_PREFIX.length)
    const value = storage.getItem(k)
    if (value !== null && storage.getItem(next) === null) {
      storage.setItem(next, value)
      moved++
    }
    storage.removeItem(k)
  }
  return moved
}

export type ThemePref = 'light' | 'dark' | 'system'

/** The saved theme: "light" / "dark" as before, or "system" (follow the device). Without a saved choice, follow the device. */
export function readThemePref(storage: Pick<Storage, 'getItem'>, forced?: string | null): ThemePref {
  if (forced === 'light' || forced === 'dark' || forced === 'system') return forced
  const saved = storage.getItem('tokentab_theme')
  return saved === 'light' || saved === 'dark' || saved === 'system' ? saved : 'system'
}

export function resolveDark(pref: ThemePref, systemDark: boolean): boolean {
  return pref === 'dark' || (pref === 'system' && systemDark)
}

export type PaletteChoice = 'standard' | 'cvd'

export function readPalette(storage: Pick<Storage, 'getItem'>, forced?: string | null): PaletteChoice {
  if (forced === 'cvd' || forced === 'standard') return forced
  return storage.getItem('tokentab_palette') === 'cvd' ? 'cvd' : 'standard'
}
