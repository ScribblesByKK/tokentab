import { useMemo } from 'react'
import type { DailyRow, HourlyRow, MetricMode } from '../types'
import { addDays, parseIsoDate, toIsoDate } from '../utils/date'
import { fmtTokens, fmtUsd } from '../utils/format'

interface ActivityPanelProps {
  allRows: DailyRow[]
  hourlyRows: HourlyRow[]
  metric: MetricMode
  dark: boolean
}

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function heatColor(ratio: number, dark: boolean): string {
  if (ratio <= 0) return dark ? '#24201c' : '#f5f5f4'
  if (ratio < 0.2) return dark ? '#452c11' : '#fef3c7'
  if (ratio < 0.45) return dark ? '#78350f' : '#fcd34d'
  if (ratio < 0.72) return dark ? '#b45309' : '#f59e0b'
  return dark ? '#f59e0b' : '#b45309'
}

export function ActivityPanel({ allRows, hourlyRows, metric, dark }: ActivityPanelProps) {
  // 1. Daily calendar heatmap covering last 26 weeks (182 days) ending today (or full range if newer)
  const { weeks, maxDayVal, activeStreak } = useMemo(() => {
    const valMap = new Map<string, number>()
    for (const r of allRows) {
      valMap.set(r.date, (valMap.get(r.date) ?? 0) + (metric === 'cost' ? r.cost : r.totalTokens))
    }
    const today = toIsoDate(new Date())
    const todayDow = (parseIsoDate(today).getDay() + 6) % 7 // Mon=0
    const endSunday = addDays(today, 6 - todayDow)
    const startMonday = addDays(endSunday, -26 * 7 + 1)

    const wks: { date: string; val: number; isFuture: boolean }[][] = []
    let cur = startMonday
    let mx = 0
    for (let w = 0; w < 26; w++) {
      const col: { date: string; val: number; isFuture: boolean }[] = []
      for (let d = 0; d < 7; d++) {
        const val = valMap.get(cur) ?? 0
        if (val > mx) mx = val
        col.push({ date: cur, val, isFuture: cur > today })
        cur = addDays(cur, 1)
      }
      wks.push(col)
    }

    // Current streak
    let streak = 0
    let sDate = today
    if ((valMap.get(sDate) ?? 0) === 0) sDate = addDays(today, -1)
    while ((valMap.get(sDate) ?? 0) > 0) {
      streak++
      sDate = addDays(sDate, -1)
    }

    return { weeks: wks, maxDayVal: mx, activeStreak: streak }
  }, [allRows, metric])

  // 2. 7x24 Weekday x Hour matrix
  const { matrix, maxCell, peakLabel, busiestDow } = useMemo(() => {
    const grid: number[][] = Array.from({ length: 7 }, () => Array(24).fill(0))
    const dowTotals = Array(7).fill(0)
    for (const h of hourlyRows) {
      const val = metric === 'cost' ? h.cost : h.tokens
      if (h.dow >= 0 && h.dow < 7 && h.hour >= 0 && h.hour < 24) {
        grid[h.dow][h.hour] += val
        dowTotals[h.dow] += val
      }
    }
    let mx = 0
    let pDow = 0
    let pHour = 0
    for (let d = 0; d < 7; d++) {
      for (let hr = 0; hr < 24; hr++) {
        if (grid[d][hr] > mx) {
          mx = grid[d][hr]
          pDow = d
          pHour = hr
        }
      }
    }
    const maxDowIdx = dowTotals.indexOf(Math.max(...dowTotals))
    return {
      matrix: grid,
      maxCell: mx,
      peakLabel: mx > 0 ? `${WEEKDAYS[pDow]} ${String(pHour).padStart(2, '0')}:00` : '—',
      busiestDow: Math.max(...dowTotals) > 0 ? WEEKDAYS[maxDowIdx] : '—',
    }
  }, [hourlyRows, metric])

  const formatVal = (v: number) => (metric === 'cost' ? fmtUsd(v) : fmtTokens(v))

  return (
    <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
      {/* Daily Activity Heatmap */}
      <div className="card p-4 sm:p-5">
        <div className="flex items-start justify-between gap-2 mb-4">
          <div>
            <h2 className="text-sm font-semibold">Daily Activity Heatmap</h2>
            <p className="text-xs text-stone-500 dark:text-stone-400">
              Last 26 weeks intensity by {metric === 'cost' ? 'API-equivalent cost' : 'tokens'}
            </p>
          </div>
          <div className="text-right text-xs">
            <div className="text-stone-500 dark:text-stone-400">Streak</div>
            <div className="font-bold text-amber-600 dark:text-amber-400 tabular-nums">{activeStreak} day{activeStreak === 1 ? '' : 's'}</div>
          </div>
        </div>

        <div className="overflow-x-auto subtle-scroll pb-1">
          <div className="inline-flex gap-[3px]">
            <div className="flex flex-col justify-between text-[9px] text-stone-400 pr-1.5 py-0.5 h-[108px]">
              <span>Mon</span>
              <span>Wed</span>
              <span>Fri</span>
              <span>Sun</span>
            </div>
            {weeks.map((col, wi) => (
              <div key={wi} className="flex flex-col gap-[3px]">
                {col.map(cell => (
                  <div
                    key={cell.date}
                    title={cell.isFuture ? cell.date : `${cell.date}: ${formatVal(cell.val)}`}
                    className="w-[12.5px] h-[12.5px] rounded-[3px] transition-transform hover:scale-125"
                    style={{
                      backgroundColor: cell.isFuture ? 'transparent' : heatColor(maxDayVal > 0 ? cell.val / maxDayVal : 0, dark),
                    }}
                  />
                ))}
              </div>
            ))}
          </div>
        </div>

        <div className="mt-3 flex items-center justify-between text-[11px] text-stone-500 dark:text-stone-400">
          <span>Peak day: <strong className="text-stone-700 dark:text-stone-200 tabular-nums">{formatVal(maxDayVal)}</strong></span>
          <div className="flex items-center gap-1">
            <span>Less</span>
            {[0, 0.15, 0.35, 0.6, 0.9].map(r => (
              <span key={r} className="w-2.5 h-2.5 rounded-[2px]" style={{ backgroundColor: heatColor(r, dark) }} />
            ))}
            <span>More</span>
          </div>
        </div>
      </div>

      {/* Busiest Days & Hours */}
      <div className="card p-4 sm:p-5">
        <div className="flex items-start justify-between gap-2 mb-4">
          <div>
            <h2 className="text-sm font-semibold">Busiest Days & Hours</h2>
            <p className="text-xs text-stone-500 dark:text-stone-400">
              Local time activity for selected period
            </p>
          </div>
          <div className="text-right text-xs">
            <div className="text-stone-500 dark:text-stone-400">Peak slot</div>
            <div className="font-bold text-stone-800 dark:text-stone-100">{peakLabel}</div>
          </div>
        </div>

        <div className="overflow-x-auto subtle-scroll pb-1">
          <div className="min-w-[440px]">
            <div className="grid grid-cols-[34px_repeat(24,minmax(0,1fr))] gap-[2px] text-[9px] text-stone-400 mb-1">
              <div />
              {Array.from({ length: 24 }, (_, h) => (
                <div key={h} className="text-center">
                  {h % 3 === 0 ? h : ''}
                </div>
              ))}
            </div>
            {matrix.map((row, d) => (
              <div key={d} className="grid grid-cols-[34px_repeat(24,minmax(0,1fr))] gap-[2px] mb-[2px] items-center">
                <div className="text-[10px] text-stone-500 dark:text-stone-400">{WEEKDAYS[d]}</div>
                {row.map((val, hr) => (
                  <div
                    key={hr}
                    title={`${WEEKDAYS[d]} ${String(hr).padStart(2, '0')}:00 — ${formatVal(val)}`}
                    className="h-[18px] rounded-[3px] transition-opacity hover:opacity-80"
                    style={{
                      backgroundColor: heatColor(maxCell > 0 ? val / maxCell : 0, dark),
                    }}
                  />
                ))}
              </div>
            ))}
          </div>
        </div>

        <div className="mt-3 text-[11px] text-stone-500 dark:text-stone-400 flex items-center justify-between">
          <span>Busiest weekday: <strong className="text-stone-700 dark:text-stone-200">{busiestDow}</strong></span>
          <span>Local timestamps parsed directly from session logs</span>
        </div>
      </div>
    </div>
  )
}
