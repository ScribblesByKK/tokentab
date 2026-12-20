import { AlertCircle, Flame, Layers, Sparkles, TrendingUp, Wallet } from 'lucide-react'
import type { DailyRow, VendorMeta } from '../types'
import { eachDate } from '../utils/date'
import { fmtDelta, fmtPct, fmtTokens, fmtUsd } from '../utils/format'
import { useTheme } from '../theme/ThemeContext'

interface KpiGridProps {
  rows: DailyRow[]
  prevRows: DailyRow[]
  rangeStart: string
  rangeEnd: string
  activeVendors: VendorMeta[]
  rangeDays: number
  currentMonthSpend: number
  currentMonthProjected: number
  lastMonthSpend: number
  daysRemainingInMonth: number
  onOpenSettings: () => void
}

function Sparkline({ values, color }: { values: number[]; color: string }) {
  if (values.length < 2) return null
  const max = Math.max(...values, 0.0001)
  const w = 72
  const h = 24
  const step = w / (values.length - 1)
  const pts = values.map((v, i) => `${(i * step).toFixed(1)},${(h - 2 - (v / max) * (h - 4)).toFixed(1)}`).join(' ')
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="overflow-visible shrink-0 opacity-85" aria-hidden="true">
      <polyline fill="none" stroke={color} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" points={pts} />
    </svg>
  )
}

export function KpiGrid({
  rows,
  prevRows,
  rangeStart,
  rangeEnd,
  activeVendors,
  rangeDays,
  currentMonthSpend,
  currentMonthProjected,
  lastMonthSpend,
  daysRemainingInMonth,
  onOpenSettings,
}: KpiGridProps) {
  const { roles: R } = useTheme()
  const totalCost = rows.reduce((s, r) => s + r.cost, 0)
  const prevCost = prevRows.reduce((s, r) => s + r.cost, 0)
  const totalTokens = rows.reduce((s, r) => s + r.totalTokens, 0)
  const prevTokens = prevRows.reduce((s, r) => s + r.totalTokens, 0)
  const inputTokens = rows.reduce((s, r) => s + r.inputTokens, 0)
  const outputTokens = rows.reduce((s, r) => s + r.outputTokens, 0)
  const cacheRead = rows.reduce((s, r) => s + r.cacheReadTokens, 0)
  const cacheWrite = rows.reduce((s, r) => s + r.cacheWriteTokens, 0)
  const promptTokens = inputTokens + cacheRead + cacheWrite
  const cacheHitRate = promptTokens > 0 ? cacheRead / promptTokens : 0

  const unpricedCount = new Set(rows.filter(r => r.unpriced).map(r => r.model)).size
  const costDelta = fmtDelta(totalCost, prevCost)
  const tokDelta = fmtDelta(totalTokens, prevTokens)

  // Sparkline series (capped to last 30 points for visual cleanliness)
  const byDayCost = new Map<string, number>()
  const byDayTok = new Map<string, number>()
  rows.forEach(r => {
    byDayCost.set(r.date, (byDayCost.get(r.date) ?? 0) + r.cost)
    byDayTok.set(r.date, (byDayTok.get(r.date) ?? 0) + r.totalTokens)
  })
  const allDates = eachDate(rangeStart, rangeEnd)
  const sparkDates = allDates.length > 30 ? allDates.slice(-30) : allDates
  const costSpark = sparkDates.map(d => byDayCost.get(d) ?? 0)
  const tokSpark = sparkDates.map(d => byDayTok.get(d) ?? 0)

  // Subscription billing (explicitly show monthly total & amortized daily when range < 25d)
  const monthlySubTotal = activeVendors
    .filter(v => v.billing === 'subscription')
    .reduce((s, v) => s + v.monthlyFee, 0)
  const dailyAmortized = monthlySubTotal / 30
  const proratedSub = dailyAmortized * rangeDays
  const paygSpend = rows
    .filter(r => activeVendors.find(v => v.id === r.vendor)?.billing === 'payg')
    .reduce((s, r) => s + r.cost, 0)
  const actualBilled = proratedSub + paygSpend
  const netSavings = totalCost - actualBilled
  const multiplier = actualBilled > 0 ? totalCost / actualBilled : 0
  const isShortRange = rangeDays <= 7 && paygSpend === 0

  // Active days, peak day, top project
  const activeDays = byDayCost.size
  let peakDay = ''
  let peakCost = 0
  byDayCost.forEach((v, d) => {
    if (v > peakCost) {
      peakCost = v
      peakDay = d
    }
  })

  const byProj = new Map<string, number>()
  rows.forEach(r => byProj.set(r.project, (byProj.get(r.project) ?? 0) + r.cost))
  const topProj = Array.from(byProj.entries()).sort((a, b) => b[1] - a[1])[0]

  const projDelta = fmtDelta(currentMonthProjected, lastMonthSpend)
  const estCacheSavings = (cacheRead / 1_000_000) * 2.7

  return (
    <section className="flex flex-col gap-2.5">
      {/* 4 spacious primary KPI cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        {/* 1. API-Equivalent Spend */}
        <div className="card p-4 flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between text-xs text-stone-500 dark:text-stone-400">
            <span className="inline-flex items-center gap-1.5 font-medium">
              <Sparkles className="w-3.5 h-3.5 text-amber-500" />
              API-Equivalent
            </span>
            {unpricedCount > 0 && (
              <button
                onClick={onOpenSettings}
                className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300 text-[10px] font-medium cursor-pointer hover:bg-amber-200 dark:hover:bg-amber-900/60"
              >
                <AlertCircle className="w-3 h-3" />
                {unpricedCount} unpriced
              </button>
            )}
          </div>
          <div className="flex items-end justify-between gap-3">
            <div>
              <div className="text-2xl sm:text-[26px] font-bold tracking-tight tabular-nums leading-none">
                {fmtUsd(totalCost)}
              </div>
              <div className="text-[11px] mt-1.5 text-stone-500 dark:text-stone-400 tabular-nums">
                {costDelta ? (
                  <>
                    <span className="font-medium text-stone-700 dark:text-stone-200">{costDelta.text}</span> vs prev period
                  </>
                ) : (
                  'No prior period data'
                )}
              </div>
            </div>
            <Sparkline values={costSpark} color={R.accent} />
          </div>
        </div>

        {/* 2. Plan Value & Savings */}
        <div className="card p-4 flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between text-xs text-stone-500 dark:text-stone-400">
            <span className="inline-flex items-center gap-1.5 font-medium">
              <Wallet className="w-3.5 h-3.5 text-emerald-500" />
              Plan Value
            </span>
            {multiplier > 0 && (
              <span
                className={`px-1.5 py-0.5 rounded-full text-[10px] font-semibold ${
                  netSavings >= 0
                    ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300'
                    : 'bg-rose-50 text-rose-700 dark:bg-rose-950/50 dark:text-rose-300'
                }`}
              >
                {multiplier.toFixed(1)}× ROI
              </span>
            )}
          </div>
          <div>
            <div className="text-2xl sm:text-[26px] font-bold tracking-tight tabular-nums leading-none">
              {netSavings >= 0 ? `+${fmtUsd(netSavings, 0)}` : fmtUsd(netSavings, 0)}
              <span className="text-xs font-normal text-stone-400 ml-1.5">
                {netSavings >= 0 ? 'saved' : 'over'}
              </span>
            </div>
            <div className="text-[11px] mt-1.5 text-stone-500 dark:text-stone-400 tabular-nums">
              {isShortRange
                ? `${fmtUsd(monthlySubTotal, 0)}/mo plans (${fmtUsd(dailyAmortized, 2)}/d amortized)`
                : `Est. billed ${fmtUsd(actualBilled)} over ${rangeDays}d`}
            </div>
          </div>
        </div>

        {/* 3. Month-End Projection */}
        <div className="card p-4 flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between text-xs text-stone-500 dark:text-stone-400">
            <span className="inline-flex items-center gap-1.5 font-medium">
              <TrendingUp className="w-3.5 h-3.5 text-blue-500" />
              Month Projection
            </span>
            <span className="text-[10px] text-stone-400">{daysRemainingInMonth}d left</span>
          </div>
          <div>
            <div className="text-2xl sm:text-[26px] font-bold tracking-tight tabular-nums leading-none">
              {fmtUsd(currentMonthProjected, 0)}
            </div>
            <div className="text-[11px] mt-1.5 text-stone-500 dark:text-stone-400 tabular-nums">
              MTD <strong className="text-stone-700 dark:text-stone-200">{fmtUsd(currentMonthSpend, 0)}</strong>
              {projDelta && (
                <>
                  {' · '}
                  <span className="font-medium text-stone-700 dark:text-stone-200">{projDelta.text}</span> vs last mo
                </>
              )}
            </div>
          </div>
        </div>

        {/* 4. Tokens & Cache Hit */}
        <div className="card p-4 flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between text-xs text-stone-500 dark:text-stone-400">
            <span className="inline-flex items-center gap-1.5 font-medium">
              <Layers className="w-3.5 h-3.5 text-violet-500" />
              Tokens & Cache
            </span>
            <span className="text-[10px] font-semibold text-emerald-700 dark:text-emerald-400 tabular-nums">
              {fmtPct(cacheHitRate)} hit
            </span>
          </div>
          <div className="flex items-end justify-between gap-3">
            <div>
              <div className="text-2xl sm:text-[26px] font-bold tracking-tight tabular-nums leading-none">
                {fmtTokens(totalTokens)}
              </div>
              <div className="text-[11px] mt-1.5 text-stone-500 dark:text-stone-400 tabular-nums">
                Out {fmtTokens(outputTokens)}
                {tokDelta ? ` · ${tokDelta.text} vs prev` : ''}
              </div>
            </div>
            <Sparkline values={tokSpark} color={R.secondary} />
          </div>
        </div>
      </div>

      {/* Compact 1-line Insights Strip */}
      {rows.length > 0 && (
        <div className="px-3 py-1.5 rounded-lg bg-stone-100/70 dark:bg-stone-900/60 border border-stone-200/70 dark:border-stone-800/70 text-[11px] text-stone-600 dark:text-stone-400 flex items-center gap-x-3 gap-y-1 flex-wrap">
          <span className="inline-flex items-center gap-1 font-medium text-stone-700 dark:text-stone-300">
            <Flame className="w-3 h-3 text-orange-500" />
            {activeDays}/{rangeDays}d active
          </span>
          <span>
            Avg <strong className="text-stone-800 dark:text-stone-200 tabular-nums">{fmtUsd(activeDays > 0 ? totalCost / activeDays : 0)}</strong>/active day
          </span>
          {peakDay && (
            <span>
              Peak <strong className="text-stone-800 dark:text-stone-200 tabular-nums">{fmtUsd(peakCost, 0)}</strong> ({peakDay})
            </span>
          )}
          {topProj && (
            <span className="truncate max-w-[260px]">
              Top driver <strong className="text-stone-800 dark:text-stone-200">{topProj[0]}</strong> ({fmtPct(totalCost > 0 ? topProj[1] / totalCost : 0, 0)})
            </span>
          )}
          {estCacheSavings > 1 && (
            <span>
              Cache saved ~<strong className="text-emerald-700 dark:text-emerald-400 tabular-nums">{fmtUsd(estCacheSavings, 0)}</strong>
            </span>
          )}
        </div>
      )}
    </section>
  )
}
