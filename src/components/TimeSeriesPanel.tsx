import { useMemo } from 'react'
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { DailyRow, DateRange, Granularity, HourlyRow, MetricMode, StackBy, VendorMeta } from '../types'
import { daysBetweenInclusive, eachDate, previousRange, shortDateLabel, weekStartIso } from '../utils/date'
import { fmtTokens, fmtUsd, fmtUsdCompact } from '../utils/format'
import { useTheme } from '../theme/ThemeContext'
import { ChartTooltip } from './ChartTooltip'
import { usePersistedState } from '../utils/storage'

interface TimeSeriesPanelProps {
  rows: DailyRow[]
  prevRows: DailyRow[]
  hourlyRows: HourlyRow[]
  range: DateRange
  metric: MetricMode
  vendorMap: Map<string, VendorMeta>
  dark: boolean
}

export function TimeSeriesPanel({
  rows,
  prevRows,
  hourlyRows,
  range,
  metric,
  vendorMap,
  dark,
}: TimeSeriesPanelProps) {
  const [granularity, setGranularity] = usePersistedState<Granularity>('tokentab_ts_granularity', 'daily', ['daily', 'weekly', 'monthly'])
  const [stackBy, setStackBy] = usePersistedState<StackBy>('tokentab_ts_stack', 'vendor', ['vendor', 'model', 'machine'])
  const [cumulative, setCumulative] = usePersistedState<boolean>('tokentab_ts_cumulative', false)
  const [comparePrev, setComparePrev] = usePersistedState<boolean>('tokentab_ts_compare', false)

  const rangeDays = useMemo(() => daysBetweenInclusive(range.start, range.end), [range])
  const useHourly = rangeDays <= 2 && granularity === 'daily' && hourlyRows.length > 0
  const hourlyHasModels = useMemo(() => hourlyRows.some(hr => Boolean(hr.model)), [hourlyRows])

  const { chartData, seriesKeys } = useMemo(() => {
    const totalsByKey = new Map<string, number>()

    // Auto-hourly mode for Today / Yesterday so single-day ranges aren't a single lonely bar
    if (useHourly) {
      const bucketMap = new Map<string, Record<string, number>>()
      for (let h = 0; h < 24; h++) {
        bucketMap.set(`${String(h).padStart(2, '0')}:00`, {})
      }
      for (const hr of hourlyRows) {
        const bk = `${String(hr.hour).padStart(2, '0')}:00`
        const sk =
          stackBy === 'machine'
            ? hr.machine
            : stackBy === 'model' && hourlyHasModels
              ? (hr.model || 'unknown')
              : hr.vendor
        const val = metric === 'cost' ? hr.cost : hr.tokens
        if (!bucketMap.has(bk)) bucketMap.set(bk, {})
        const rec = bucketMap.get(bk)!
        rec[sk] = (rec[sk] ?? 0) + val
        totalsByKey.set(sk, (totalsByKey.get(sk) ?? 0) + val)
      }
      const keys = Array.from(totalsByKey.entries()).sort((a, b) => b[1] - a[1]).map(([k]) => k)
      const running: Record<string, number> = {}
      keys.forEach(k => (running[k] = 0))
      const data = Array.from(bucketMap.entries())
        .sort((a, b) => (a[0] < b[0] ? -1 : 1))
        .map(([bk, rec]) => {
          const entry: Record<string, string | number> = { bucket: bk, label: bk }
          keys.forEach(k => {
            const v = rec[k] ?? 0
            entry[k] = Number((cumulative ? (running[k] += v) : v).toFixed(metric === 'cost' ? 4 : 0))
          })
          return entry
        })
      return { chartData: data, seriesKeys: keys }
    }

    const bucketMap = new Map<string, Record<string, number>>()
    const bucketKey = (date: string) => {
      if (granularity === 'weekly') return weekStartIso(date)
      if (granularity === 'monthly') return date.slice(0, 7)
      return date
    }

    if (granularity === 'daily') {
      const span = eachDate(range.start, range.end)
      if (span.length <= 180) span.forEach(d => bucketMap.set(d, {}))
    }

    for (const r of rows) {
      const bk = bucketKey(r.date)
      const sk = r[stackBy] || 'unknown'
      const val = metric === 'cost' ? r.cost : r.totalTokens
      if (!bucketMap.has(bk)) bucketMap.set(bk, {})
      const rec = bucketMap.get(bk)!
      rec[sk] = (rec[sk] ?? 0) + val
      totalsByKey.set(sk, (totalsByKey.get(sk) ?? 0) + val)
    }

    // Optional previous period overlay aligned by bucket index
    const prevSeries: number[] = []
    if (comparePrev && prevRows.length > 0) {
      const pMap = new Map<string, number>()
      if (granularity === 'daily') {
        const curSpan = eachDate(range.start, range.end)
        if (curSpan.length <= 180) {
          const prevRange = previousRange(range)
          const prevSpan = eachDate(prevRange.start, prevRange.end)
          prevRows.forEach(r => pMap.set(r.date, (pMap.get(r.date) ?? 0) + (metric === 'cost' ? r.cost : r.totalTokens)))
          let run = 0
          for (let i = 0; i < prevSpan.length; i++) {
            const v = pMap.get(prevSpan[i]) ?? 0
            run += v
            prevSeries.push(cumulative ? run : v)
          }
        }
      }
      if (prevSeries.length === 0) {
        for (const r of prevRows) {
          const bk = bucketKey(r.date)
          pMap.set(bk, (pMap.get(bk) ?? 0) + (metric === 'cost' ? r.cost : r.totalTokens))
        }
        let run = 0
        Array.from(pMap.entries())
          .sort((a, b) => (a[0] < b[0] ? -1 : 1))
          .forEach(([, v]) => {
            run += v
            prevSeries.push(cumulative ? run : v)
          })
      }
    }

    const sortedKeys = Array.from(totalsByKey.entries()).sort((a, b) => b[1] - a[1]).map(([k]) => k)
    const topKeys = sortedKeys.slice(0, 8)
    const hasOther = sortedKeys.length > 8
    const finalKeys = hasOther ? [...topKeys, 'Other'] : topKeys

    const running: Record<string, number> = {}
    finalKeys.forEach(k => (running[k] = 0))

    const ordered = Array.from(bucketMap.entries())
      .sort((a, b) => (a[0] < b[0] ? -1 : 1))
      .map(([bk, rec], idx) => {
        const entry: Record<string, string | number> = {
          bucket: bk,
          label:
            granularity === 'monthly'
              ? bk
              : granularity === 'weekly'
                ? `Wk ${shortDateLabel(bk)}`
                : shortDateLabel(bk),
        }
        let otherVal = 0
        Object.entries(rec).forEach(([k, v]) => {
          if (topKeys.includes(k)) {
            const next = cumulative ? (running[k] += v) : v
            entry[k] = Number(next.toFixed(metric === 'cost' ? 4 : 0))
          } else {
            otherVal += v
          }
        })
        topKeys.forEach(k => {
          if (!(k in entry)) entry[k] = cumulative ? Number(running[k].toFixed(metric === 'cost' ? 4 : 0)) : 0
        })
        if (hasOther) {
          entry['Other'] = Number((cumulative ? (running['Other'] += otherVal) : otherVal).toFixed(metric === 'cost' ? 4 : 0))
        }
        if (comparePrev && idx < prevSeries.length) {
          entry['__prev__'] = Number(prevSeries[idx].toFixed(metric === 'cost' ? 4 : 0))
        }
        return entry
      })

    return { chartData: ordered, seriesKeys: finalKeys }
  }, [rows, prevRows, hourlyRows, range, metric, granularity, stackBy, cumulative, comparePrev, useHourly, hourlyHasModels])

  const labelFor = (k: string) => {
    if (k === '__prev__') return 'Prev period'
    return stackBy === 'vendor' ? (vendorMap.get(k)?.label ?? k) : k
  }
  const formatVal = (v: number) => (metric === 'cost' ? fmtUsd(v) : fmtTokens(v))
  const { roles: R, series } = useTheme()
  const axisColor = R.axis
  const gridColor = R.grid

  return (
    <div className="card p-4 sm:p-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
        <div>
          <h2 className="text-sm font-semibold">
            {cumulative ? 'Cumulative ' : ''}
            {metric === 'cost' ? 'API-Equivalent Spend' : 'Token Volume'}
            {useHourly ? ' (Hourly)' : ' over time'}
          </h2>
          <p className="text-xs text-stone-500 dark:text-stone-400">
            Stacked by {useHourly && stackBy === 'model' && !hourlyHasModels ? 'vendor' : stackBy} ·{' '}
            {useHourly ? 'auto-hourly for short range' : `${granularity} rollup`}
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap text-xs">
          <div className="inline-flex h-8 rounded-lg border border-stone-200 dark:border-stone-700 overflow-hidden">
            {(['daily', 'weekly', 'monthly'] as Granularity[]).map(g => (
              <button
                key={g}
                onClick={() => setGranularity(g)}
                className={`px-2.5 capitalize cursor-pointer transition ${
                  granularity === g
                    ? 'bg-stone-900 text-white dark:bg-stone-100 dark:text-stone-900 font-medium'
                    : 'text-stone-600 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800'
                }`}
              >
                {g === 'daily' && useHourly ? 'hourly' : g}
              </button>
            ))}
          </div>

          <div className="inline-flex h-8 rounded-lg border border-stone-200 dark:border-stone-700 overflow-hidden">
            {(['vendor', 'model', 'machine'] as StackBy[]).map(s => (
              <button
                key={s}
                onClick={() => setStackBy(s)}
                disabled={useHourly && s === 'model' && !hourlyHasModels}
                className={`px-2.5 capitalize cursor-pointer transition disabled:opacity-35 ${
                  stackBy === s
                    ? 'bg-stone-900 text-white dark:bg-stone-100 dark:text-stone-900 font-medium'
                    : 'text-stone-600 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800'
                }`}
              >
                {s}
              </button>
            ))}
          </div>

          {!useHourly && prevRows.length > 0 && (
            <button
              onClick={() => setComparePrev(c => !c)}
              className={`h-8 px-2.5 rounded-lg border cursor-pointer transition ${
                comparePrev
                  ? 'border-blue-500 bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300 font-medium'
                  : 'border-stone-200 dark:border-stone-700 text-stone-600 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800'
              }`}
            >
              vs prev
            </button>
          )}

          <button
            onClick={() => setCumulative(c => !c)}
            className={`h-8 px-2.5 rounded-lg border cursor-pointer transition ${
              cumulative
                ? 'border-amber-500 bg-amber-50 dark:bg-amber-950/40 text-amber-800 dark:text-amber-300 font-medium'
                : 'border-stone-200 dark:border-stone-700 text-stone-600 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800'
            }`}
          >
            Cumulative
          </button>
        </div>
      </div>

      {chartData.length === 0 || seriesKeys.length === 0 ? (
        <div className="h-[290px] flex items-center justify-center text-sm text-stone-400">
          No usage recorded for this selection.
        </div>
      ) : (
        <div className="h-[300px] w-full">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
              <XAxis dataKey="label" tick={{ fill: axisColor, fontSize: 11 }} axisLine={false} tickLine={false} minTickGap={18} />
              <YAxis
                tick={{ fill: axisColor, fontSize: 11 }}
                axisLine={false}
                tickLine={false}
                width={56}
                tickFormatter={v => (metric === 'cost' ? fmtUsdCompact(v) : fmtTokens(v))}
              />
              <Tooltip
                cursor={{ fill: dark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)' }}
                content={({ active, payload, label }) => (
                  <ChartTooltip
                    active={active}
                    payload={payload ? [...payload].reverse() : []}
                    label={label}
                    showTotal={!comparePrev}
                    valueFormatter={v => formatVal(v)}
                    labelFormatter={labelFor}
                  />
                )}
              />
              <Legend formatter={val => <span className="text-xs text-stone-700 dark:text-stone-200">{labelFor(String(val))}</span>} />
              {seriesKeys.map((k, i) => {
                const col = k === 'Other' ? R.other : (vendorMap.get(k)?.color ?? series(i))
                return cumulative ? (
                  <Area
                    key={k}
                    type="monotone"
                    dataKey={k}
                    stackId="1"
                    stroke={col}
                    fill={col}
                    fillOpacity={0.28}
                    strokeWidth={2}
                  />
                ) : (
                  <Bar
                    key={k}
                    dataKey={k}
                    stackId="1"
                    fill={col}
                    radius={i === seriesKeys.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]}
                    maxBarSize={42}
                  />
                )
              })}
              {comparePrev && !useHourly && (
                <Line
                  type="monotone"
                  dataKey="__prev__"
                  stroke={R.secondary}
                  strokeWidth={2}
                  strokeDasharray="4 4"
                  dot={false}
                  name="__prev__"
                />
              )}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}
