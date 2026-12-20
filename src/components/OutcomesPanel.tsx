import { useMemo } from 'react'
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { CheckCircle2, TrendingUp } from 'lucide-react'
import type { DailyRow, VendorMeta } from '../types'
import { daysInMonth, monthLabel, shiftMonth, toIsoDate } from '../utils/date'
import { fmtUsd, fmtUsdCompact } from '../utils/format'
import { ChartTooltip, percentile, type TooltipItem } from './ChartTooltip'
import { usePersistedState } from '../utils/storage'
import { useTheme } from '../theme/ThemeContext'

interface OutcomesPanelProps {
  allRows: DailyRow[]
  filteredRows: DailyRow[]
  activeVendors: VendorMeta[]
  rangeDays: number
  focusMonth: string
  dark: boolean
  compact?: boolean
}

export function OutcomesPanel({
  allRows,
  filteredRows,
  activeVendors,
  rangeDays,
  focusMonth,
  dark,
  compact = false,
}: OutcomesPanelProps) {
  const [model, setModel] = usePersistedState<'percentile' | 'linear'>('tokentab_outcomes_model', 'percentile', ['percentile', 'linear'])

  const today = toIsoDate(new Date())
  const currentYm = today.slice(0, 7)
  const targetYm = focusMonth || currentYm
  const prevYm = shiftMonth(targetYm, -1)
  const dim = daysInMonth(targetYm)
  const prevDim = daysInMonth(prevYm)
  const elapsedDays =
    targetYm === currentYm ? Math.min(new Date().getDate(), dim) : targetYm < currentYm ? dim : 0

  const totalMonthlySub = activeVendors
    .filter(v => v.billing === 'subscription')
    .reduce((s, v) => s + v.monthlyFee, 0)

  const { coneData, mtdActual, lowProj, expectedProj, highProj, prevTotal, avgDaily, pLabel } = useMemo(() => {
    const curByDay = new Array(dim + 1).fill(0)
    const prevByDay = new Array(prevDim + 1).fill(0)

    for (const r of allRows) {
      if (r.date.startsWith(targetYm)) {
        const d = Number(r.date.slice(8, 10))
        if (d >= 1 && d <= dim) curByDay[d] += r.cost
      } else if (r.date.startsWith(prevYm)) {
        const d = Number(r.date.slice(8, 10))
        if (d >= 1 && d <= prevDim) prevByDay[d] += r.cost
      }
    }

    const sampleDays = curByDay.slice(1, elapsedDays + 1)
    const actualSoFar = sampleDays.reduce((s, v) => s + v, 0)
    const avgPace = elapsedDays > 0 ? actualSoFar / elapsedDays : 0

    let lowPace = avgPace * 0.75
    let midPace = avgPace
    let highPace = avgPace * 1.35
    let label: [string, string, string] = ['Low (−25%)', 'Expected', 'High (+35%)']

    if (model === 'percentile' && sampleDays.length >= 4) {
      const p25 = percentile(sampleDays, 0.25)
      const p50 = percentile(sampleDays, 0.5)
      const p75 = percentile(sampleDays, 0.75)
      if (p75 > 0) {
        lowPace = p25
        midPace = p50
        highPace = p75
        label = ['P25 / day', 'P50 median', 'P75 / day']
      }
    }

    let cumCur = 0
    let cumPrev = 0
    const rows: Record<string, number | string | null>[] = []
    for (let d = 1; d <= dim; d++) {
      if (d <= elapsedDays) cumCur += curByDay[d]
      if (d <= prevDim) cumPrev += prevByDay[d]
      const daysAhead = d - elapsedDays
      const isFuture = d > elapsedDays && targetYm === currentYm
      const anchor = d === elapsedDays && targetYm === currentYm
      rows.push({
        day: `${d}`,
        actual: d <= elapsedDays ? Number(cumCur.toFixed(2)) : null,
        lastMonth: d <= prevDim ? Number(cumPrev.toFixed(2)) : null,
        expected: isFuture || anchor ? Number((actualSoFar + Math.max(0, daysAhead) * midPace).toFixed(2)) : null,
        low: isFuture || anchor ? Number((actualSoFar + Math.max(0, daysAhead) * lowPace).toFixed(2)) : null,
        high: isFuture || anchor ? Number((actualSoFar + Math.max(0, daysAhead) * highPace).toFixed(2)) : null,
        bandBase: isFuture || anchor ? Number((actualSoFar + Math.max(0, daysAhead) * lowPace).toFixed(2)) : null,
        bandRange: isFuture || anchor ? Number((Math.max(0, daysAhead) * (highPace - lowPace)).toFixed(2)) : null,
      })
    }

    const remaining = Math.max(0, dim - elapsedDays)
    return {
      coneData: rows,
      mtdActual: actualSoFar,
      avgDaily: midPace,
      lowProj: actualSoFar + remaining * lowPace,
      expectedProj: actualSoFar + remaining * midPace,
      highProj: actualSoFar + remaining * highPace,
      prevTotal: prevByDay.reduce((s, v) => s + v, 0),
      pLabel: label,
    }
  }, [allRows, targetYm, prevYm, dim, prevDim, elapsedDays, currentYm, model])

  const vendorComparison = useMemo(() => {
    const byVendor = new Map<string, { cost: number; tokens: number; unpriced: boolean }>()
    for (const r of filteredRows) {
      const cur = byVendor.get(r.vendor) ?? { cost: 0, tokens: 0, unpriced: false }
      cur.cost += r.cost
      cur.tokens += r.totalTokens
      cur.unpriced = cur.unpriced || r.unpriced
      byVendor.set(r.vendor, cur)
    }

    return activeVendors
      .filter(v => v.detected || byVendor.has(v.id))
      .map(v => {
        const stats = byVendor.get(v.id) ?? { cost: 0, tokens: 0, unpriced: false }
        const billed = v.billing === 'subscription' ? (v.monthlyFee / 30) * rangeDays : stats.cost
        const savings = stats.cost - billed
        const multiple = billed > 0 ? stats.cost / billed : 0
        return {
          ...v,
          apiValue: Number(stats.cost.toFixed(2)),
          billed: Number(billed.toFixed(2)),
          savings: Number(savings.toFixed(2)),
          multiple,
          tokens: stats.tokens,
          unpriced: stats.unpriced,
        }
      })
      .sort((a, b) => b.apiValue - a.apiValue || b.tokens - a.tokens)
  }, [activeVendors, filteredRows, rangeDays])

  const { roles: R } = useTheme()
  const axisColor = R.axis
  const gridColor = R.grid

  return (
    <div className="flex flex-col gap-4">
      <div className="card p-4 sm:p-5">
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-4 mb-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="text-sm font-semibold flex items-center gap-1.5">
                <TrendingUp className="w-4 h-4 text-amber-500" />
                Possible outcomes — {monthLabel(targetYm)}
              </h2>
              <div className="inline-flex rounded-md border border-stone-200 dark:border-stone-700 overflow-hidden text-[10px]">
                <button
                  onClick={() => setModel('percentile')}
                  className={`px-2 py-0.5 cursor-pointer transition ${
                    model === 'percentile'
                      ? 'bg-stone-900 text-white dark:bg-stone-100 dark:text-stone-900 font-medium'
                      : 'text-stone-500 hover:bg-stone-100 dark:hover:bg-stone-800'
                  }`}
                >
                  P25/P50/P75
                </button>
                <button
                  onClick={() => setModel('linear')}
                  className={`px-2 py-0.5 cursor-pointer transition ${
                    model === 'linear'
                      ? 'bg-stone-900 text-white dark:bg-stone-100 dark:text-stone-900 font-medium'
                      : 'text-stone-500 hover:bg-stone-100 dark:hover:bg-stone-800'
                  }`}
                >
                  Linear ±
                </button>
              </div>
            </div>
            <p className="text-xs text-stone-500 dark:text-stone-400 mt-0.5">
              Actual cumulative spend vs {monthLabel(prevYm)} with scenario band to month-end
            </p>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs shrink-0">
            <div className="px-2.5 py-1.5 rounded-lg bg-stone-50 dark:bg-stone-900 border border-stone-200 dark:border-stone-800">
              <div className="text-[10px] text-stone-500 uppercase">{pLabel[0]}</div>
              <div className="font-semibold tabular-nums">{fmtUsd(lowProj, 0)}</div>
            </div>
            <div className="px-2.5 py-1.5 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800">
              <div className="text-[10px] text-amber-700 dark:text-amber-400 uppercase">{pLabel[1]}</div>
              <div className="font-bold tabular-nums text-amber-900 dark:text-amber-200">{fmtUsd(expectedProj, 0)}</div>
            </div>
            <div className="px-2.5 py-1.5 rounded-lg bg-stone-50 dark:bg-stone-900 border border-stone-200 dark:border-stone-800">
              <div className="text-[10px] text-stone-500 uppercase">{pLabel[2]}</div>
              <div className="font-semibold tabular-nums">{fmtUsd(highProj, 0)}</div>
            </div>
            <div className="px-2.5 py-1.5 rounded-lg bg-stone-50 dark:bg-stone-900 border border-stone-200 dark:border-stone-800">
              <div className="text-[10px] text-stone-500 uppercase">Pace / day</div>
              <div className="font-semibold tabular-nums">{fmtUsd(avgDaily, 1)}</div>
            </div>
          </div>
        </div>

        <div className={compact ? 'h-[235px] w-full' : 'h-[290px] w-full'}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={coneData} margin={{ top: 10, right: 16, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
              <XAxis dataKey="day" tick={{ fill: axisColor, fontSize: 11 }} axisLine={false} tickLine={false} />
              <YAxis
                tick={{ fill: axisColor, fontSize: 11 }}
                axisLine={false}
                tickLine={false}
                width={56}
                tickFormatter={v => fmtUsdCompact(v)}
              />
              <Tooltip
                content={({ active, payload, label }) => {
                  if (!active || !payload?.length) return null
                  const row = payload[0]?.payload
                  const items: TooltipItem[] = []
                  if (row.actual != null) items.push({ name: `${monthLabel(targetYm)} actual`, value: row.actual, color: R.accent })
                  if (row.expected != null) {
                    items.push({ name: pLabel[1], value: row.expected, color: R.secondary })
                    items.push({ name: `${pLabel[0]}–${pLabel[2]}`, value: `${fmtUsd(row.low, 0)}–${fmtUsd(row.high, 0)}`, color: R.secondary })
                  }
                  if (row.lastMonth != null) items.push({ name: monthLabel(prevYm), value: row.lastMonth, color: R.muted })
                  return (
                    <ChartTooltip
                      active={active}
                      payload={items}
                      label={`${monthLabel(targetYm)} day ${label}`}
                      valueFormatter={(v, name) => (name.includes('–') ? String(items.find(i => i.name === name)?.value ?? '') : fmtUsd(v))}
                    />
                  )
                }}
              />
              <Legend formatter={v => <span className="text-xs text-stone-700 dark:text-stone-200">{String(v)}</span>} />
              {totalMonthlySub > 0 && (
                <ReferenceLine
                  y={totalMonthlySub}
                  stroke={R.positive}
                  strokeDasharray="8 4"
                  label={{
                    value: `Sub break-even ${fmtUsd(totalMonthlySub, 0)}`,
                    position: 'insideTopRight',
                    fill: R.positiveText,
                    fontSize: 10,
                  }}
                />
              )}
              <Area dataKey="bandBase" stackId="cone" stroke="none" fill="transparent" legendType="none" isAnimationActive={false} />
              <Area
                dataKey="bandRange"
                stackId="cone"
                stroke="none"
                fill={R.secondary}
                fillOpacity={0.16}
                name="Scenario band"
                isAnimationActive={false}
              />
              <Line
                type="monotone"
                dataKey="lastMonth"
                stroke={R.muted}
                strokeWidth={1.75}
                strokeDasharray="2 4"
                dot={false}
                name={monthLabel(prevYm)}
                connectNulls
              />
              <Line
                type="monotone"
                dataKey="expected"
                stroke={R.secondary}
                strokeWidth={2}
                strokeDasharray="6 3"
                dot={false}
                name={pLabel[1]}
                connectNulls
              />
              <Line
                type="monotone"
                dataKey="actual"
                stroke={R.accent}
                strokeWidth={2.5}
                dot={false}
                name={`${monthLabel(targetYm)} actual`}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>

        <div className="mt-3 pt-3 border-t border-stone-100 dark:border-stone-800 flex flex-wrap items-center justify-between gap-2 text-xs text-stone-500 dark:text-stone-400">
          <span>
            {monthLabel(targetYm)} actual: <strong className="text-stone-800 dark:text-stone-200 tabular-nums">{fmtUsd(mtdActual)}</strong>
            {' · '}
            {monthLabel(prevYm)} total: <strong className="text-stone-800 dark:text-stone-200 tabular-nums">{fmtUsd(prevTotal)}</strong>
          </span>
          {totalMonthlySub > 0 && expectedProj > totalMonthlySub && (
            <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400 font-medium">
              <CheckCircle2 className="w-3.5 h-3.5" />
              Projected {(expectedProj / totalMonthlySub).toFixed(1)}× value over {fmtUsd(totalMonthlySub, 0)}/mo plans
            </span>
          )}
        </div>
      </div>

      {!compact && (
        <div className="grid grid-cols-1 lg:grid-cols-5 gap-4">
          <div className="card p-4 sm:p-5 lg:col-span-2">
            <h3 className="text-sm font-semibold mb-1">Billed vs. API-Equivalent</h3>
            <p className="text-xs text-stone-500 dark:text-stone-400 mb-3">
              Pro-rated for {rangeDays} day{rangeDays === 1 ? '' : 's'}
            </p>
            <div className="h-[220px]">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={vendorComparison} layout="vertical" margin={{ left: 10, right: 16 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke={gridColor} horizontal={false} />
                  <XAxis type="number" tick={{ fill: axisColor, fontSize: 11 }} tickFormatter={v => fmtUsdCompact(v)} axisLine={false} tickLine={false} />
                  <YAxis type="category" dataKey="label" tick={{ fill: axisColor, fontSize: 11 }} width={95} axisLine={false} tickLine={false} />
                  <Tooltip
                    cursor={{ fill: dark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)' }}
                    content={({ active, payload, label }) => (
                      <ChartTooltip active={active} payload={payload} label={label} valueFormatter={v => fmtUsd(v)} />
                    )}
                  />
                  <Legend formatter={v => <span className="text-xs text-stone-700 dark:text-stone-200">{String(v)}</span>} />
                  <Bar dataKey="billed" name="Est. Billed" fill={R.positive} radius={[0, 4, 4, 0]} barSize={14} />
                  <Bar dataKey="apiValue" name="API Value" fill={R.accent} radius={[0, 4, 4, 0]} barSize={14} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="card p-4 sm:p-5 lg:col-span-3 overflow-x-auto">
            <h3 className="text-sm font-semibold mb-1">Plan Economics by Vendor</h3>
            <p className="text-xs text-stone-500 dark:text-stone-400 mb-3">
              Compare actual subscription fees against pay-as-you-go API value
            </p>
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-stone-500 dark:text-stone-400 border-b border-stone-200 dark:border-stone-800">
                  <th className="py-2 pr-3 font-medium">Vendor</th>
                  <th className="py-2 pr-3 font-medium">Plan</th>
                  <th className="py-2 pr-3 font-medium text-right">Monthly</th>
                  <th className="py-2 pr-3 font-medium text-right">Pro-rated</th>
                  <th className="py-2 pr-3 font-medium text-right">API Value</th>
                  <th className="py-2 pr-3 font-medium text-right">Savings</th>
                  <th className="py-2 font-medium text-right">ROI</th>
                </tr>
              </thead>
              <tbody>
                {vendorComparison.map(v => (
                  <tr key={v.id} className="border-b border-stone-100 dark:border-stone-800/70 last:border-0">
                    <td className="py-2.5 pr-3">
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <span className="w-2 h-2 rounded-full" style={{ backgroundColor: v.color }} />
                        {v.label}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-stone-500 dark:text-stone-400">
                      {v.plan} <span className="text-[10px] uppercase">({v.billing})</span>
                    </td>
                    <td className="py-2.5 pr-3 text-right tabular-nums">
                      {v.billing === 'subscription' ? fmtUsd(v.monthlyFee, 0) : 'PAYG'}
                    </td>
                    <td className="py-2.5 pr-3 text-right tabular-nums">{fmtUsd(v.billed)}</td>
                    <td className="py-2.5 pr-3 text-right tabular-nums font-medium">
                      {v.apiValue > 0 ? fmtUsd(v.apiValue) : v.unpriced ? 'Unpriced' : '$0.00'}
                    </td>
                    <td
                      className={`py-2.5 pr-3 text-right tabular-nums font-medium ${
                        v.savings > 0 ? 'text-emerald-700 dark:text-emerald-400' : v.savings < 0 ? 'text-rose-700 dark:text-rose-400' : 'text-stone-400'
                      }`}
                    >
                      {v.unpriced && v.apiValue === 0 ? '—' : `${v.savings >= 0 ? '+' : ''}${fmtUsd(v.savings)}`}
                    </td>
                    <td className="py-2.5 text-right tabular-nums">
                      {v.multiple > 0 ? (
                        <span className="px-1.5 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 font-semibold">
                          {v.multiple.toFixed(1)}×
                        </span>
                      ) : (
                        <span className="text-stone-400">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
