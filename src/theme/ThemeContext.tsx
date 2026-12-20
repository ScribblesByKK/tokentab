import { createContext, useContext, useMemo, type ReactNode } from 'react'
import { roles, seriesAt, type PaletteMode, type Roles, type ThemeName } from './palette'

interface ThemeValue {
  theme: ThemeName
  dark: boolean
  mode: PaletteMode
  roles: Roles
  /** colour of the n-th series of a stacked chart */
  series: (index: number) => string
}

const Ctx = createContext<ThemeValue>(makeValue('light', 'standard'))

function makeValue(theme: ThemeName, mode: PaletteMode): ThemeValue {
  return { theme, dark: theme === 'dark', mode, roles: roles(theme, mode), series: i => seriesAt(i, theme, mode) }
}

export function ThemeProvider({ theme, mode, children }: { theme: ThemeName; mode: PaletteMode; children: ReactNode }) {
  const value = useMemo(() => makeValue(theme, mode), [theme, mode])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useTheme = () => useContext(Ctx)
