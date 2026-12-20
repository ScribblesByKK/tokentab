import { contrast, ensureContrast } from './color'

export type ThemeName = 'light' | 'dark'
/** "standard" keeps familiar hues; "cvd" uses a set chosen to stay distinguishable with colour-vision deficiency. */
export type PaletteMode = 'standard' | 'cvd'

/** The surface charts are drawn on (the .card background). Colours are checked against these. */
export const SURFACE: Record<ThemeName, string> = { light: '#ffffff', dark: '#181614' }
export const PAGE: Record<ThemeName, string> = { light: '#fafaf9', dark: '#0d0c0b' }

/**
 * Categorical colours, in the order series are assigned. Every colour has at least 3:1 contrast against its surface
 * (WCAG 1.4.11, graphical objects) and the first six stay apart for deuteranopia, protanopia and tritanopia: see
 * tests/palette.test.ts for the measured numbers.
 */
export const CATEGORICAL: Record<PaletteMode, Record<ThemeName, string[]>> = {
  standard: {
    // Tailwind 600 on light, 400 on dark: amber, indigo, teal, rose, slate, sky, then pink, lime, violet, orange.
    light: ['#d97706', '#4f46e5', '#0d9488', '#e11d48', '#475569', '#0284c7', '#db2777', '#65a30d', '#7c3aed', '#ea580c'],
    dark: ['#fbbf24', '#818cf8', '#2dd4bf', '#fb7185', '#94a3b8', '#38bdf8', '#f472b6', '#a3e635', '#a78bfa', '#fb923c'],
  },
  cvd: {
    // Okabe & Ito (2008), with the lightness of each colour set so it clears 3:1 on its surface.
    light: ['#d55e00', '#0072b2', '#009e73', '#cc79a7', '#209ce2', '#8a8a8a'],
    dark: ['#e69f00', '#56b4e9', '#009e73', '#cc79a7', '#0072b2', '#d55e00'],
  },
}

export function categorical(theme: ThemeName, mode: PaletteMode): string[] {
  return CATEGORICAL[mode][theme]
}

/** Colour for the n-th series of a chart. Series past the end of the palette wrap around; names and tooltips disambiguate. */
export function seriesAt(index: number, theme: ThemeName, mode: PaletteMode): string {
  const set = categorical(theme, mode)
  return set[((index % set.length) + set.length) % set.length]
}

export interface Roles {
  theme: ThemeName
  mode: PaletteMode
  /** axis labels and tick text: 4.5:1 on the surface */
  axis: string
  grid: string
  /** the main series ("cost", bars in single-series charts) */
  accent: string
  /** a second line drawn over bars (cumulative share, trends) */
  secondary: string
  /** good / saved / actual */
  positive: string
  /** reference lines and last month */
  muted: string
  /** `positive`, darkened or lightened until it reads as text (4.5:1) */
  positiveText: string
  /** the "Other" bucket of stacked charts */
  other: string
  tokens: { cacheRead: string; cacheWrite: string; output: string; input: string }
  /** activity heatmap, from empty to busiest */
  heat: [string, string, string, string, string]
  /** text that sits on a bar or a filled badge of `accent` */
  onAccent: string
}

export function roles(theme: ThemeName, mode: PaletteMode): Roles {
  const c = categorical(theme, mode)
  const dark = theme === 'dark'
  const std = mode === 'standard'
  return {
    theme,
    mode,
    axis: dark ? '#b3ada6' : '#5f5a54',
    grid: dark ? '#2a2724' : '#ece9e6',
    accent: c[0],
    secondary: std ? c[5] : c[1],
    positive: c[2],
    positiveText: ensureContrast(c[2], SURFACE[theme], 4.5),
    muted: dark ? '#a8a29e' : '#6f6963',
    other: dark ? '#8d877f' : '#78726b',
    tokens: std
      ? { cacheRead: c[2], cacheWrite: c[0], output: c[5], input: c[1] }
      : { cacheRead: c[2], cacheWrite: c[0], output: c[1], input: c[3] },
    heat: dark
      ? ['#24201c', '#4a3510', '#7a5410', '#b87a0f', '#fbbf24']
      : ['#f2efec', '#fde7b0', '#f8c24a', '#d98a06', '#8f4a05'],
    onAccent: dark ? '#1c1917' : '#ffffff',
  }
}

/** A stable order for vendors so each keeps its colour when others appear: well-known agents first, then by id. */
const KNOWN_ORDER = ['claude', 'codex', 'copilot', 'gemini', 'opencode', 'antigravity', 'amp', 'droid', 'codebuff', 'hermes', 'pi', 'goose']

export function vendorOrder(ids: string[]): string[] {
  const rank = (id: string) => (KNOWN_ORDER.includes(id) ? KNOWN_ORDER.indexOf(id) : KNOWN_ORDER.length)
  return [...ids].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b))
}

/**
 * The colour to draw each vendor in. "standard" respects the colour set in config.json but lifts or darkens it until it
 * has 3:1 against the surface; "cvd" ignores the configured colours and assigns the colour-blind-safe set by vendor order.
 */
export function vendorColors(vendors: { id: string; color: string }[], theme: ThemeName, mode: PaletteMode): Map<string, string> {
  const out = new Map<string, string>()
  if (mode === 'cvd') {
    const order = vendorOrder(vendors.map(v => v.id))
    order.forEach((id, i) => out.set(id, seriesAt(i, theme, 'cvd')))
    return out
  }
  for (const v of vendors) out.set(v.id, ensureContrast(v.color || '#78716c', SURFACE[theme], 3))
  return out
}

export { contrast }
