import { useMemo } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { AlertCircle, Zap } from 'lucide-react'
import type { DailyRow, VendorMeta } from '../types'
import { fmtPct, fmtTokens, fmtUsd } from '../utils/format'
import { ChartTooltip, stackedTopRoundedBar } from './ChartTooltip'
import { useTheme } from '../theme/ThemeContext'

const TOKEN_STACK_KEYS = ['cr', 'cw', 'out', 'inp'] as const

interface TokensPanelProps {
  rows: DailyRow[]
  vendorMap: Map<string, VendorMeta>
  unpricedModels: string[]
  onOpenSettings: () => void
  dark: boolean
}

export function TokensPanel({ rows, vendorMap, unpricedModels, onOpenSettings }: TokensPanelProps) {
  const { roles: R, dark } = useTheme()
  const stats = useMemo(() => {
    let inp = 0
    let out = 0
    let cr = 0
    let cw = 0
    const byVendor = new Map<string, { label: string; inp: number; out: number; cr: number; cw: number }>()
    const unpricedToks = new Map<string, number>()

    for (const r of rows) {
      inp += r.inputTokens
      out += r.outputTokens
      cr += r.cacheReadTokens
      cw += r.cacheWriteTokens
      const label = vendorMap.get(r.vendor)?.label ?? r.vendor
      const cur = byVendor.get(r.vendor) ?? { label, inp: 0, out: 0, cr: 0, cw: 0 }
      cur.inp += r.inputTokens
      cur.out += r.outputTokens
      cur.cr += r.cacheReadTokens
      cur.cw += r.cacheWriteTokens
      byVendor.set(r.vendor, cur)
      if (r.unpriced) {
        unpricedToks.set(r.model, (unpricedToks.get(r.model) ?? 0) + r.totalTokens)
      }
    }

    const total = inp + out + cr + cw
    const prompt = inp + cr + cw
    const hitRate = prompt > 0 ? cr / prompt : 0
    const pie = [
      { name: 'Cache Read', value: cr, color: R.tokens.cacheRead },
      { name: 'Cache Write', value: cw, color: R.tokens.cacheWrite },
      { name: 'Output', value: out, color: R.tokens.output },
      { name: 'Input', value: inp, color: R.tokens.input },
    ].filter(x => x.value > 0)

    return {
      inp,
      out,
      cr,
      cw,
      total,
      hitRate,
      pie,
      vendorRows: Array.from(byVendor.values()),
      unpricedList: Array.from(unpricedToks.entries()).sort((a, b) => b[1] - a[1]),
      // Rough heuristic: cache read is ~90% cheaper than standard input ($3/1M baseline)
      estCacheSavings: (cr / 1_000_000) * 2.7,
    }
  }, [rows, vendorMap, R.tokens])

  const axisColor = R.axis
  const gridColor = R.grid

  return (
    <div className="flex flex-col gap-4">
      {stats.unpricedList.length > 0 && (
        <div className="rounded-xl border border-amber-300 dark:border-amber-800 bg-amber-50/70 dark:bg-amber-950/30 p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5 text-xs">
            <AlertCircle className="w-4 h-4 text-amber-700 dark:text-amber-400 shrink-0 mt-0.5" />
            <div>
              <div className="font-semibold text-amber-900 dark:text-amber-200">
                Unpriced models detected ({unpricedModels.length})
              </div>
              <div className="text-amber-900 dark:text-amber-200 mt-0.5">
                {stats.unpricedList.map(([m, t]) => `${m} (${fmtTokens(t)} tokens)`).join(' · ')}
                {' — '}tokens are tracked accurately, cost excluded until custom $/1M rates are added.
              </div>
            </div>
          </div>
          <button
            onClick={onOpenSettings}
            className="shrink-0 px-3 py-1.5 rounded-lg bg-amber-700 hover:bg-amber-800 text-white text-xs font-medium cursor-pointer"
          >
            Add custom rates
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Composition Pie */}
        <div className="card p-4 sm:p-5">
          <div className="flex items-start justify-between gap-2 mb-3">
            <div>
              <h2 className="text-sm font-semibold">Token Composition</h2>
              <p className="text-xs text-stone-500 dark:text-stone-400">
                {fmtTokens(stats.total)} total tokens in selection
              </p>
            </div>
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 text-xs font-semibold">
              <Zap className="w-3 h-3" />
              {fmtPct(stats.hitRate)} cache hit
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 items-center">
            <div className="h-[200px]">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={stats.pie} dataKey="value" nameKey="name" innerRadius={50} outerRadius={80} paddingAngle={2}>
                    {stats.pie.map(entry => (
                      <Cell key={entry.name} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip
                    content={({ active, payload }) => (
                      <ChartTooltip active={active} payload={payload} valueFormatter={v => fmtTokens(v)} />
                    )}
                  />
                </PieChart>
              </ResponsiveContainer>
            </div>
            <div className="space-y-2.5 text-xs">
              {stats.pie.map(item => (
                <div key={item.name} className="flex items-center justify-between gap-3">
                  <span className="inline-flex items-center gap-2">
                    <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: item.color }} />
                    <span className="text-stone-600 dark:text-stone-300">{item.name}</span>
                  </span>
                  <div className="text-right tabular-nums">
                    <div className="font-semibold">{fmtTokens(item.value)}</div>
                    <div className="text-[10px] text-stone-400">{fmtPct(stats.total > 0 ? item.value / stats.total : 0)}</div>
                  </div>
                </div>
              ))}
              {stats.estCacheSavings > 1 && (
                <div className="pt-2 border-t border-stone-100 dark:border-stone-800 text-[11px] text-emerald-700 dark:text-emerald-400">
                  Prompt caching saved ~<strong>{fmtUsd(stats.estCacheSavings, 0)}</strong> vs uncached input (est. @ $3/1M)
                </div>
              )}
            </div>
          </div>
        </div>

        {/* By Vendor Token Mix */}
        <div className="card p-4 sm:p-5">
          <h2 className="text-sm font-semibold mb-1">Token Mix by Vendor</h2>
          <p className="text-xs text-stone-500 dark:text-stone-400 mb-3">
            Compare prompt caching efficiency across agents
          </p>
          <div className="h-[220px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={stats.vendorRows} margin={{ left: 0, right: 12 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                <XAxis dataKey="label" tick={{ fill: axisColor, fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fill: axisColor, fontSize: 11 }} tickFormatter={v => fmtTokens(v)} width={56} axisLine={false} tickLine={false} />
                <Tooltip
                  cursor={{ fill: dark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)' }}
                  content={({ active, payload, label }) => (
                    <ChartTooltip active={active} payload={payload} label={label} showTotal valueFormatter={v => fmtTokens(v)} />
                  )}
                />
                <Legend formatter={v => <span className="text-xs text-stone-700 dark:text-stone-200">{String(v)}</span>} />
                <Bar dataKey="cr" name="Cache Read" stackId="a" fill={R.tokens.cacheRead} shape={stackedTopRoundedBar(TOKEN_STACK_KEYS, 'cr')} maxBarSize={56} />
                <Bar dataKey="cw" name="Cache Write" stackId="a" fill={R.tokens.cacheWrite} shape={stackedTopRoundedBar(TOKEN_STACK_KEYS, 'cw')} maxBarSize={56} />
                <Bar dataKey="out" name="Output" stackId="a" fill={R.tokens.output} shape={stackedTopRoundedBar(TOKEN_STACK_KEYS, 'out')} maxBarSize={56} />
                <Bar dataKey="inp" name="Input" stackId="a" fill={R.tokens.input} shape={stackedTopRoundedBar(TOKEN_STACK_KEYS, 'inp')} maxBarSize={56} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </div>
  )
}
