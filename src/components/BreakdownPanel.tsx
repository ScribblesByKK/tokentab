import { useMemo, useState } from 'react'
import { Bar, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { GitBranch, Search } from 'lucide-react'
import type { DailyRow, MetricMode, SessionRow, VendorMeta } from '../types'
import { fmtPct, fmtTokens, fmtUsd, fmtUsdCompact, relativeTime } from '../utils/format'
import { hashIndex } from '../utils/pricing'
import { useTheme } from '../theme/ThemeContext'
import { ChartTooltip } from './ChartTooltip'

interface BreakdownPanelProps {
  rows: DailyRow[]
  sessions: SessionRow[]
  metric: MetricMode
  vendorMap: Map<string, VendorMeta>
  projectOrigins?: Record<string, string>
  projectWorktrees?: Record<string, string[]>
  onFilterProject: (p: string) => void
  onFilterModel: (m: string) => void
  onFilterMachine: (m: string) => void
  onFilterVendor: (v: string) => void
  dark: boolean
  compact?: boolean
}

interface AggRow {
  key: string
  label: string
  sublabel?: string
  badge?: string
  worktrees?: string[]
  cost: number
  tokens: number
  cacheRead: number
  prompt: number
  color?: string
  unpriced: boolean
}

function aggregate(
  rows: DailyRow[],
  keyFn: (r: DailyRow) => string,
  labelFn: (k: string) => string,
  colorFn?: (k: string) => string | undefined,
  sublabelFn?: (k: string) => string | undefined,
  badgeFn?: (k: string) => string | undefined,
  worktreesFn?: (k: string) => string[] | undefined,
): AggRow[] {
  const m = new Map<string, AggRow>()
  for (const r of rows) {
    const k = keyFn(r)
    const cur = m.get(k) ?? {
      key: k,
      label: labelFn(k),
      sublabel: sublabelFn?.(k),
      badge: badgeFn?.(k),
      worktrees: worktreesFn?.(k),
      cost: 0,
      tokens: 0,
      cacheRead: 0,
      prompt: 0,
      color: colorFn?.(k),
      unpriced: false,
    }
    cur.cost += r.cost
    cur.tokens += r.totalTokens
    cur.cacheRead += r.cacheReadTokens
    cur.prompt += r.inputTokens + r.cacheReadTokens + r.cacheWriteTokens
    cur.unpriced = cur.unpriced || r.unpriced
    m.set(k, cur)
  }
  return Array.from(m.values())
}

function BreakdownCard({
  title,
  items,
  metric,
  onSelect,
  maxItems,
  showTokenShare = false,
}: {
  title: string
  items: AggRow[]
  metric: MetricMode
  onSelect: (key: string) => void
  maxItems?: number
  showTokenShare?: boolean
}) {
  const sorted = [...items].sort((a, b) =>
    metric === 'cost' ? b.cost - a.cost || b.tokens - a.tokens : b.tokens - a.tokens || b.cost - a.cost,
  )
  const visible = maxItems ? sorted.slice(0, maxItems) : sorted
  const totalCost = sorted.reduce((s, x) => s + x.cost, 0)
  const totalTok = sorted.reduce((s, x) => s + x.tokens, 0)
  const total = metric === 'cost' ? totalCost : totalTok
  const maxVal = sorted.length ? (metric === 'cost' ? sorted[0].cost : sorted[0].tokens) : 1

  return (
    <div className="card p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold">{title}</h3>
        <span className="text-[11px] text-stone-400">
          {maxItems && sorted.length > maxItems ? `Top ${maxItems} of ${sorted.length}` : `${sorted.length} items`}
        </span>
      </div>
      <div className="space-y-2 max-h-[280px] overflow-y-auto subtle-scroll pr-1">
        {visible.length === 0 ? (
          <div className="text-xs text-stone-400 py-6 text-center">No usage</div>
        ) : (
          visible.map(item => {
            const val = metric === 'cost' ? item.cost : item.tokens
            const pct = maxVal > 0 ? (val / maxVal) * 100 : 0
            const share = total > 0 ? val / total : 0
            const tokShare = totalTok > 0 ? item.tokens / totalTok : 0
            return (
              <button
                key={item.key}
                title={[
                  item.sublabel ? `Origin: ${item.sublabel}` : item.label,
                  item.worktrees?.length ? `Worktrees (${item.worktrees.length}): ${item.worktrees.join(', ')}` : '',
                  `Tokens: ${fmtTokens(item.tokens)} (${fmtPct(tokShare)})`,
                ].filter(Boolean).join('\n')}
                onClick={() => onSelect(item.key)}
                className="w-full text-left group rounded-lg p-1.5 -mx-1.5 hover:bg-stone-50 dark:hover:bg-stone-800/60 transition cursor-pointer"
              >
                <div className="flex items-center justify-between gap-2 text-xs mb-1">
                  <span className="inline-flex items-center gap-1.5 min-w-0">
                    {item.color && <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: item.color }} />}
                    <span className="font-medium truncate">{item.label}</span>
                    {item.badge && (
                      <span className="px-1 py-0.2 rounded text-[9px] font-medium bg-stone-100 text-stone-500 dark:bg-stone-800 dark:text-stone-400 shrink-0">
                        {item.badge}
                      </span>
                    )}
                    {item.worktrees && item.worktrees.length > 0 && (
                      <span className="px-1 py-0.2 rounded text-[9px] font-medium bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300 shrink-0">
                        {item.worktrees.length} wt
                      </span>
                    )}
                    {item.unpriced && item.cost === 0 && (
                      <span className="px-1 py-0.2 rounded text-[9px] font-semibold bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300 shrink-0">
                        unpriced
                      </span>
                    )}
                  </span>
                  <span className="tabular-nums shrink-0 text-stone-700 dark:text-stone-200 font-medium">
                    {metric === 'cost' ? (item.unpriced && item.cost === 0 ? '—' : fmtUsd(item.cost)) : fmtTokens(item.tokens)}
                    <span className="text-[10px] text-stone-400 ml-1.5">
                      {showTokenShare && metric === 'cost' && item.unpriced && item.cost === 0
                        ? `${fmtTokens(item.tokens)} tok`
                        : fmtPct(share, 0)}
                    </span>
                  </span>
                </div>
                <div className="h-1.5 rounded-full bg-stone-100 dark:bg-stone-800 overflow-hidden">
                  <div
                    className="h-full rounded-full transition-all"
                    style={{
                      width: `${Math.max(val > 0 ? 2 : showTokenShare && item.tokens > 0 ? 2 : 0, pct || (showTokenShare ? tokShare * 100 : 0))}%`,
                      backgroundColor: item.color ?? 'var(--accent)',
                      opacity: item.unpriced && item.cost === 0 && metric === 'cost' ? 0.45 : 1,
                    }}
                  />
                </div>
              </button>
            )
          })
        )}
      </div>
    </div>
  )
}

export function BreakdownPanel({
  rows,
  sessions,
  metric,
  vendorMap,
  projectOrigins,
  projectWorktrees,
  onFilterProject,
  onFilterModel,
  onFilterMachine,
  onFilterVendor,
  dark,
  compact = false,
}: BreakdownPanelProps) {
  const [search, setSearch] = useState('')

  const { roles: R, series } = useTheme()
  const byVendor = useMemo(
    () => aggregate(rows, r => r.vendor, k => vendorMap.get(k)?.label ?? k, k => vendorMap.get(k)?.color),
    [rows, vendorMap],
  )
  const byProject = useMemo(
    () =>
      aggregate(
        rows,
        r => r.project,
        k => k,
        undefined,
        k => projectOrigins?.[k],
        k => (projectOrigins?.[k] ? 'git' : undefined),
        k => projectWorktrees?.[k],
      ),
    [rows, projectOrigins, projectWorktrees],
  )
  const byModel = useMemo(
    () => aggregate(rows, r => r.model, k => k, k => series(hashIndex(k))),
    [rows, series],
  )
  const byMachine = useMemo(
    () => aggregate(rows, r => r.machine, k => k, k => series(hashIndex(k))),
    [rows, series],
  )

  const paretoData = useMemo(() => {
    const sorted = [...byProject].sort((a, b) => (metric === 'cost' ? b.cost - a.cost : b.tokens - a.tokens))
    const total = sorted.reduce((s, r) => s + (metric === 'cost' ? r.cost : r.tokens), 0)
    let cum = 0
    return sorted.slice(0, 10).map(r => {
      const val = metric === 'cost' ? r.cost : r.tokens
      cum += val
      return {
        name: r.label.length > 16 ? r.label.slice(0, 15) + '…' : r.label,
        value: Number(val.toFixed(metric === 'cost' ? 2 : 0)),
        cumPct: total > 0 ? Number(((cum / total) * 100).toFixed(1)) : 0,
      }
    })
  }, [byProject, metric])

  const filteredSessions = useMemo(() => {
    const q = search.trim().toLowerCase()
    const base = q
      ? sessions.filter(
          s =>
            s.title.toLowerCase().includes(q) ||
            s.project.toLowerCase().includes(q) ||
            (s.branch ?? '').toLowerCase().includes(q) ||
            (s.worktree ?? '').toLowerCase().includes(q) ||
            s.machine.toLowerCase().includes(q) ||
            s.vendor.toLowerCase().includes(q) ||
            s.models.some(m => m.toLowerCase().includes(q)),
        )
      : sessions
    return [...base]
      .sort((a, b) => (metric === 'cost' ? b.cost - a.cost || b.totalTokens - a.totalTokens : b.totalTokens - a.totalTokens))
      .slice(0, compact ? 8 : 40)
  }, [sessions, search, metric, compact])

  const gridColor = R.grid
  const axisColor = R.axis

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <BreakdownCard title="By Vendor" items={byVendor} metric={metric} onSelect={onFilterVendor} showTokenShare />
        <BreakdownCard title="By Project" items={byProject} metric={metric} onSelect={onFilterProject} maxItems={compact ? 6 : undefined} />
        {!compact && <BreakdownCard title="By Model" items={byModel} metric={metric} onSelect={onFilterModel} />}
        {!compact && <BreakdownCard title="By Machine" items={byMachine} metric={metric} onSelect={onFilterMachine} />}
      </div>

      {!compact && paretoData.length > 1 && (
        <div className="card p-4 sm:p-5">
          <h3 className="text-sm font-semibold mb-1">Cost Concentration (Pareto)</h3>
          <p className="text-xs text-stone-500 dark:text-stone-400 mb-3">
            How much of your {metric === 'cost' ? 'spend' : 'token volume'} comes from the top projects
          </p>
          <div className="h-[240px]">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={paretoData} margin={{ top: 8, right: 16, left: 0, bottom: 16 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                <XAxis dataKey="name" tick={{ fill: axisColor, fontSize: 10 }} axisLine={false} tickLine={false} angle={-20} textAnchor="end" height={45} />
                <YAxis
                  yAxisId="left"
                  tick={{ fill: axisColor, fontSize: 11 }}
                  tickFormatter={v => (metric === 'cost' ? fmtUsdCompact(v) : fmtTokens(v))}
                  width={54}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  yAxisId="right"
                  orientation="right"
                  domain={[0, 100]}
                  tick={{ fill: axisColor, fontSize: 11 }}
                  tickFormatter={v => `${v}%`}
                  width={42}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip
                  cursor={{ fill: dark ? 'rgba(255,255,255,0.04)' : 'rgba(0,0,0,0.04)' }}
                  content={({ active, payload, label }) => (
                    <ChartTooltip
                      active={active}
                      payload={payload}
                      label={label}
                      valueFormatter={(v, name) =>
                        name === 'Cumulative %' ? `${v}%` : metric === 'cost' ? fmtUsd(v) : fmtTokens(v)
                      }
                    />
                  )}
                />
                <Bar yAxisId="left" dataKey="value" name={metric === 'cost' ? 'Cost' : 'Tokens'} fill={R.accent} radius={[4, 4, 0, 0]} maxBarSize={42} />
                <Line yAxisId="right" type="monotone" dataKey="cumPct" name="Cumulative %" stroke={R.secondary} strokeWidth={2} strokeDasharray="5 3" dot={{ r: 3 }} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {!compact && (
        <div className="card p-4 sm:p-5 overflow-x-auto">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3">
            <div>
              <h3 className="text-sm font-semibold">Top Sessions & Outliers</h3>
              <p className="text-xs text-stone-500 dark:text-stone-400">
                Showing top {filteredSessions.length} sessions across filtered vendors, machines, and dates
              </p>
            </div>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-stone-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                placeholder="Search title, repo, branch..."
                value={search}
                onChange={e => setSearch(e.target.value)}
                className="pl-8 pr-3 py-1.5 rounded-lg border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 text-xs outline-none w-full sm:w-[240px] focus:border-amber-500"
              />
            </div>
          </div>

          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-stone-500 dark:text-stone-400 border-b border-stone-200 dark:border-stone-800">
                <th className="py-2 pr-3 font-medium">Session</th>
                <th className="py-2 pr-3 font-medium">Vendor</th>
                <th className="py-2 pr-3 font-medium">Project</th>
                <th className="py-2 pr-3 font-medium">Machine</th>
                <th className="py-2 pr-3 font-medium">Models</th>
                <th className="py-2 pr-3 font-medium text-right">Tokens</th>
                <th className="py-2 pr-3 font-medium text-right">Cost</th>
                <th className="py-2 font-medium text-right">Last Active</th>
              </tr>
            </thead>
            <tbody>
              {filteredSessions.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-8 text-center text-stone-400">
                    No sessions match your filters.
                  </td>
                </tr>
              ) : (
                filteredSessions.map(s => {
                  const vm = vendorMap.get(s.vendor)
                  return (
                    <tr key={`${s.vendor}-${s.id}`} className="border-b border-stone-100 dark:border-stone-800/70 last:border-0 hover:bg-stone-50 dark:hover:bg-stone-800/40">
                      <td className="py-2.5 pr-3 max-w-[260px]">
                        <div className="font-medium truncate" title={`${s.title} (${s.id})`}>
                          {s.title}
                        </div>
                        {(s.branch || s.effort) && (
                          <div className="flex items-center gap-1.5 mt-0.5 text-[10px] text-stone-400">
                            {s.branch && (
                              <span className="inline-flex items-center gap-0.5 truncate max-w-[150px]" title={s.branch}>
                                <GitBranch className="w-2.5 h-2.5 shrink-0" />
                                {s.branch}
                              </span>
                            )}
                            {s.effort && (
                              <span className="px-1 py-0.2 rounded bg-stone-100 dark:bg-stone-800 text-stone-500 dark:text-stone-400">
                                {s.effort}
                              </span>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap">
                        <span className="inline-flex items-center gap-1.5">
                          <span className="w-2 h-2 rounded-full" style={{ backgroundColor: vm?.color ?? R.other }} />
                          {vm?.label ?? s.vendor}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap text-stone-600 dark:text-stone-300">
                        <span className="inline-flex items-center gap-1.5">
                          {s.project}
                          {s.worktree && (
                            <span
                              title={`Worktree: ${s.worktree}`}
                              className="px-1 py-0.2 rounded text-[9px] font-medium bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300"
                            >
                              {s.worktree.length > 14 ? s.worktree.slice(0, 12) + '…' : s.worktree}
                            </span>
                          )}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap text-stone-500 dark:text-stone-400">{s.machine}</td>
                      <td className="py-2.5 pr-3 max-w-[150px] truncate text-stone-500 dark:text-stone-400" title={s.models.join(', ')}>
                        {s.models.join(', ')}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums">{fmtTokens(s.totalTokens)}</td>
                      <td className="py-2.5 pr-3 text-right tabular-nums font-semibold">
                        {s.unpriced && s.cost === 0 ? (
                          <span className="px-1.5 py-0.5 rounded text-[10px] bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300">
                            unpriced
                          </span>
                        ) : (
                          fmtUsd(s.cost)
                        )}
                      </td>
                      <td className="py-2.5 text-right whitespace-nowrap text-stone-400">{relativeTime(s.lastActivity)}</td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
