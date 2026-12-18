import type { DatePreset, DateRange } from '../types'

export function toIsoDate(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

export function parseIsoDate(s: string): Date {
  const [y, m, d] = s.split('-').map(Number)
  return new Date(y, (m || 1) - 1, d || 1)
}

export function addDays(iso: string, delta: number): string {
  const d = parseIsoDate(iso)
  d.setDate(d.getDate() + delta)
  return toIsoDate(d)
}

export function daysBetweenInclusive(start: string, end: string): number {
  const a = parseIsoDate(start).getTime()
  const b = parseIsoDate(end).getTime()
  return Math.max(1, Math.round((b - a) / 86_400_000) + 1)
}

export function daysInMonth(ym: string): number {
  const [y, m] = ym.split('-').map(Number)
  return new Date(y, m, 0).getDate()
}

export function monthLabel(ym: string): string {
  const [y, m] = ym.split('-').map(Number)
  return new Date(y, m - 1, 1).toLocaleDateString(undefined, { month: 'short', year: 'numeric' })
}

export function shiftMonth(ym: string, delta: number): string {
  const [y, m] = ym.split('-').map(Number)
  const d = new Date(y, m - 1 + delta, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

export function weekStartIso(iso: string): string {
  const d = parseIsoDate(iso)
  const dow = (d.getDay() + 6) % 7 // Mon=0
  d.setDate(d.getDate() - dow)
  return toIsoDate(d)
}

export const QUICK_PRESETS: { id: DatePreset; label: string }[] = [
  { id: 'today', label: 'Today' },
  { id: '7d', label: '7d' },
  { id: '30d', label: '30d' },
  { id: 'mtd', label: 'MTD' },
  { id: 'all', label: 'All' },
]

export const PRESET_OPTIONS: { id: DatePreset; label: string }[] = [
  { id: 'today', label: 'Today' },
  { id: 'yesterday', label: 'Yesterday' },
  { id: '7d', label: 'Last 7 days' },
  { id: '30d', label: 'Last 30 days' },
  { id: 'mtd', label: 'Month to date' },
  { id: '3m', label: 'Last 3 months' },
  { id: '6m', label: 'Last 6 months' },
  { id: 'this_year', label: 'This year' },
  { id: 'prev_year', label: 'Prev year' },
  { id: 'all', label: 'All time' },
]

export function formatRangeDisplay(range: DateRange): string {
  if (range.start === range.end) return shortDateLabel(range.start) + ', ' + range.start.slice(0, 4)
  const sy = range.start.slice(0, 4)
  const ey = range.end.slice(0, 4)
  if (sy === ey) {
    return `${shortDateLabel(range.start)} – ${shortDateLabel(range.end)}, ${ey}`
  }
  return `${shortDateLabel(range.start)} '${sy.slice(2)} – ${shortDateLabel(range.end)} '${ey.slice(2)}`
}

export function resolveDateRange(
  preset: DatePreset,
  selectedMonth: string,
  customStart: string,
  customEnd: string,
  minDataDate: string,
  maxDataDate: string,
): DateRange {
  const now = new Date()
  const today = toIsoDate(now)
  const y = now.getFullYear()

  switch (preset) {
    case 'today':
      return { start: today, end: today, label: 'Today' }
    case 'yesterday': {
      const yd = addDays(today, -1)
      return { start: yd, end: yd, label: 'Yesterday' }
    }
    case '7d':
      return { start: addDays(today, -6), end: today, label: 'Last 7 days' }
    case '30d':
      return { start: addDays(today, -29), end: today, label: 'Last 30 days' }
    case 'mtd':
      return { start: `${today.slice(0, 7)}-01`, end: today, label: 'Month to date' }
    case '3m': {
      const d = new Date(now)
      d.setMonth(d.getMonth() - 3)
      d.setDate(d.getDate() + 1)
      return { start: toIsoDate(d), end: today, label: 'Last 3 months' }
    }
    case '6m': {
      const d = new Date(now)
      d.setMonth(d.getMonth() - 6)
      d.setDate(d.getDate() + 1)
      return { start: toIsoDate(d), end: today, label: 'Last 6 months' }
    }
    case 'this_year':
      return { start: `${y}-01-01`, end: `${y}-12-31`, label: `${y}` }
    case 'prev_year':
      return { start: `${y - 1}-01-01`, end: `${y - 1}-12-31`, label: `${y - 1}` }
    case 'month': {
      const dim = daysInMonth(selectedMonth)
      return {
        start: `${selectedMonth}-01`,
        end: `${selectedMonth}-${String(dim).padStart(2, '0')}`,
        label: monthLabel(selectedMonth),
      }
    }
    case 'custom': {
      const s = customStart || minDataDate || today
      const e = customEnd || maxDataDate || today
      return s <= e ? { start: s, end: e, label: `${s} → ${e}` } : { start: e, end: s, label: `${e} → ${s}` }
    }
    case 'all':
    default:
      return {
        start: minDataDate || today,
        end: maxDataDate > today ? maxDataDate : today,
        label: 'All time',
      }
  }
}

export function previousRange(range: DateRange): DateRange {
  const len = daysBetweenInclusive(range.start, range.end)
  const prevEnd = addDays(range.start, -1)
  const prevStart = addDays(prevEnd, -(len - 1))
  return { start: prevStart, end: prevEnd, label: `prev ${len}d` }
}

export function eachDate(start: string, end: string): string[] {
  const out: string[] = []
  let cur = start
  let guard = 0
  while (cur <= end && guard < 1500) {
    out.push(cur)
    cur = addDays(cur, 1)
    guard++
  }
  return out
}

export function shortDateLabel(iso: string): string {
  const d = parseIsoDate(iso)
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}
