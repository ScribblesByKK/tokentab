import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Check, ChevronDown, ChevronRight, Circle, Download, Loader2, Minus, Moon, RefreshCw, Server, Settings, Sun, Terminal } from 'lucide-react'
import type { LiveSync, MachineStatus, VendorMeta } from '../types'
import { relativeTime } from '../utils/format'
import { buildSyncView, describeLastSync, type StepView } from '../utils/syncSteps'

interface HeaderProps {
  generated: string
  timezone: string
  status: Record<string, MachineStatus>
  warnings?: string[]
  vendorMap: Map<string, VendorMeta>
  dark: boolean
  onToggleDark: () => void
  onOpenSettings: () => void
  onOpenSetup: () => void
  onExportCsv: () => void
  onReload: () => void
  refreshing?: boolean
  refreshNote?: string
  unpricedCount: number
  demo?: boolean
  /** progress of the sync that is running right now, if any */
  live?: LiveSync | null
}

function StepIcon({ status }: { status: StepView['status'] | 'pending' }) {
  const cls = 'w-3.5 h-3.5 shrink-0'
  if (status === 'running') return <Loader2 className={`${cls} text-amber-500 animate-spin`} aria-label="running" />
  if (status === 'done') return <Check className={`${cls} text-emerald-500`} aria-label="done" />
  if (status === 'warn' || status === 'error') return <AlertTriangle className={`${cls} text-amber-500`} aria-label={status} />
  if (status === 'skipped') return <Minus className={`${cls} text-stone-300 dark:text-stone-600`} aria-label="skipped" />
  return <Circle className={`${cls} text-stone-300 dark:text-stone-600`} aria-label="waiting" />
}

function StepRow({ step }: { step: StepView }) {
  const muted = step.status === 'pending' || step.status === 'skipped'
  return (
    <li className="flex items-start gap-1.5 leading-snug">
      <span className="mt-[1px]"><StepIcon status={step.status} /></span>
      <span className="min-w-0">
        <span className={muted ? 'text-stone-400' : 'text-stone-700 dark:text-stone-200'}>{step.label}</span>
        {step.detail && step.status !== 'pending' && (
          <span className="block text-[10px] text-stone-500 dark:text-stone-400 break-words">{step.detail}</span>
        )}
        {step.status === 'running' && step.fraction !== undefined && (
          <span className="block mt-0.5 h-0.5 w-24 rounded bg-stone-100 dark:bg-stone-800 overflow-hidden">
            <span className="block h-full bg-amber-500" style={{ width: `${Math.round(step.fraction * 100)}%` }} />
          </span>
        )}
      </span>
    </li>
  )
}

export function Header({
  generated,
  timezone,
  status,
  warnings = [],
  vendorMap,
  dark,
  onToggleDark,
  onOpenSettings,
  onOpenSetup,
  onExportCsv,
  onReload,
  refreshing = false,
  refreshNote = '',
  unpricedCount,
  demo = false,
  live = null,
}: HeaderProps) {
  const [hostOpen, setHostOpen] = useState(false)
  const [expandOverride, setExpandOverride] = useState<Record<string, boolean>>({})
  const popRef = useRef<HTMLDivElement>(null)

  const entries = Object.entries(status)
  const okCount = entries.filter(([, s]) => s.state === 'ok').length
  const warningCount = warnings.length || entries.reduce((sum, [, s]) => sum + (s.warnings?.length ?? 0), 0)
  const hasIssue = okCount < entries.length || warningCount > 0

  // Open the flyout when a sync starts so its steps are visible without hunting for them.
  useEffect(() => {
    if (refreshing) setHostOpen(true)
  }, [refreshing])

  const syncView = refreshing ? buildSyncView(live, Object.keys(status)) : null

  useEffect(() => {
    if (!hostOpen) return
    const onDoc = (e: MouseEvent) => {
      if (popRef.current && !popRef.current.contains(e.target as Node)) setHostOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setHostOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [hostOpen])

  return (
    <header className="border-b border-stone-200 dark:border-stone-800 bg-white/85 dark:bg-stone-950/85 backdrop-blur sticky top-0 z-30">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-amber-500 to-orange-600 flex items-center justify-center text-white font-bold text-xs shadow-sm shrink-0">
            $
          </div>
          <div className="flex items-center gap-2.5 min-w-0">
            <h1 className="text-[15px] font-semibold tracking-tight truncate">Agent Spending</h1>
            {demo && (
              <span
                title="Everything on this page is invented. Install Tokentab to see your own spend."
                className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wide bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300"
              >
                Demo · invented data
              </span>
            )}

            {/* Compact host sync status popover */}
            <div className="relative" ref={popRef}>
              <button
                onClick={() => setHostOpen(o => !o)}
                title="View machine & vendor sync status"
                className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] border transition cursor-pointer ${
                  hasIssue
                    ? 'border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 text-amber-800 dark:text-amber-300'
                    : 'border-stone-200 dark:border-stone-800 bg-stone-50 dark:bg-stone-900 text-stone-600 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800'
                }`}
              >
                {syncView ? (
                  <Loader2 className="w-3 h-3 text-amber-500 animate-spin" />
                ) : hasIssue ? (
                  <AlertTriangle className="w-3 h-3 text-amber-500" />
                ) : (
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                )}
                <span className="hidden sm:inline font-medium">
                  {syncView
                    ? `Syncing ${Math.min(syncView.done + 1, Math.max(syncView.total, 1))}/${Math.max(syncView.total, 1)}`
                    : `${okCount}/${entries.length} hosts${warningCount > 0 ? ` · ${warningCount} warn` : ''}`}
                </span>
                <span className="text-stone-400">·</span>
                <span className="text-stone-500 dark:text-stone-400">{syncView ? `${Math.round(syncView.fraction * 100)}%` : relativeTime(generated)}</span>
              </button>

              {hostOpen && (
                <div className="absolute left-0 mt-2 w-[22rem] max-w-[92vw] rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 shadow-2xl p-3 z-50 text-xs">
                  <div className="flex items-center justify-between pb-2 mb-2 border-b border-stone-100 dark:border-stone-800">
                    <span className="inline-flex items-center gap-1.5 font-semibold">
                      <Server className="w-3.5 h-3.5 text-stone-400" />
                      Sync Status
                    </span>
                    <span className="text-[10px] text-stone-400">{timezone}</span>
                  </div>
                  {syncView && (
                    <div className="space-y-3" data-testid="sync-live">
                      <div>
                        <div className="h-1.5 rounded-full bg-stone-100 dark:bg-stone-800 overflow-hidden">
                          <div
                            className="h-full rounded-full bg-gradient-to-r from-amber-500 to-orange-500 transition-all duration-500"
                            style={{ width: `${Math.max(4, Math.round(syncView.fraction * 100))}%` }}
                          />
                        </div>
                        <div className="mt-1 text-[10px] text-stone-400">
                          {syncView.done}/{syncView.total} machines · {refreshNote || 'working…'}
                        </div>
                      </div>
                      {syncView.machines.map(m => {
                        // Running and troubled machines show their steps; finished ones fold to a one-line summary (click to open).
                        const expanded = expandOverride[m.machine] ?? (m.state === 'running' || m.state === 'warn' || m.state === 'error')
                        const summary = m.steps.find(x => x.key === 'fetch' && x.detail)?.detail || m.steps.find(x => x.key === 'index' && x.detail)?.detail || ''
                        return (
                          <div key={m.machine}>
                            <button
                              type="button"
                              disabled={m.state === 'queued'}
                              onClick={() => setExpandOverride(o => ({ ...o, [m.machine]: !expanded }))}
                              aria-expanded={expanded}
                              className="w-full flex items-center gap-1.5 font-medium text-left cursor-pointer disabled:cursor-default"
                            >
                              <StepIcon status={m.state === 'queued' ? 'pending' : m.state === 'running' ? 'running' : m.state} />
                              <span className="truncate">{m.machine}</span>
                              {m.state === 'queued' && <span className="text-[10px] font-normal text-stone-400">waiting</span>}
                              {m.state !== 'queued' && (expanded ? <ChevronDown className="w-3 h-3 ml-auto text-stone-400" /> : <ChevronRight className="w-3 h-3 ml-auto text-stone-400" />)}
                            </button>
                            {m.state !== 'queued' && !expanded && summary && (
                              <div className="ml-5 text-[10px] text-stone-500 dark:text-stone-400 leading-snug">{summary}</div>
                            )}
                            {m.state !== 'queued' && expanded && (
                              <ul className="mt-1 ml-1 pl-3 border-l border-stone-100 dark:border-stone-800 space-y-1">
                                {m.steps.map(st => (
                                  <StepRow key={st.key} step={st} />
                                ))}
                              </ul>
                            )}
                          </div>
                        )
                      })}
                      {syncView.report && (
                        <div className="flex items-center gap-1.5 text-[11px] text-stone-500 dark:text-stone-400">
                          <StepIcon status={syncView.report.status} />
                          {syncView.report.detail}
                        </div>
                      )}
                    </div>
                  )}
                  <div className={`space-y-2 ${syncView ? 'hidden' : ''}`}>
                    {entries.map(([machine, info]) => {
                      const ok = info.state === 'ok'
                      return (
                        <div key={machine} className="flex items-start justify-between gap-2">
                          <div>
                            <div className="inline-flex items-center gap-1.5 font-medium">
                              <span className={`w-1.5 h-1.5 rounded-full ${ok ? 'bg-emerald-500' : 'bg-amber-500'}`} />
                              {machine}
                            </div>
                            {!ok && <div className="text-[10px] text-amber-600 dark:text-amber-400 pl-3">{info.state}</div>}
                            {describeLastSync(info) && (
                              <div className="text-[10px] text-stone-400 pl-3 leading-snug">{describeLastSync(info)}</div>
                            )}
                            {(info.warnings ?? []).map((w, idx) => (
                              <div key={idx} className="text-[10px] text-amber-600 dark:text-amber-400 pl-3 leading-snug">
                                {w}
                              </div>
                            ))}
                          </div>
                          <div className="flex items-center gap-1 flex-wrap justify-end">
                            {info.vendors.length === 0 ? (
                              <span className="text-[10px] text-stone-400">none</span>
                            ) : (
                              info.vendors.map(vid => {
                                const vm = vendorMap.get(vid)
                                return (
                                  <span
                                    key={vid}
                                    className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-stone-100 dark:bg-stone-800 text-[10px]"
                                  >
                                    <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: vm?.color ?? '#78716c' }} />
                                    {vm?.label ?? vid}
                                  </span>
                                )
                              })
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                  <div className="mt-2.5 pt-2 border-t border-stone-100 dark:border-stone-800 text-[10px] text-stone-400">
                    Snapshot generated {new Date(generated).toLocaleString()}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            onClick={onReload}
            disabled={refreshing}
            title={refreshNote || 'Sync all machines now (runs collect.py) and reload data'}
            aria-label="Sync and reload data"
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-stone-200 dark:border-stone-800 bg-white dark:bg-stone-900 hover:bg-stone-100 dark:hover:bg-stone-800 text-xs font-medium text-stone-700 dark:text-stone-200 transition cursor-pointer disabled:opacity-75 disabled:cursor-wait max-w-[260px]"
          >
            <RefreshCw className={`w-3.5 h-3.5 shrink-0 ${refreshing ? 'animate-spin text-amber-500' : ''}`} />
            <span className="hidden md:inline truncate">
              {refreshing ? (refreshNote || 'Syncing…') : 'Sync'}
            </span>
          </button>
          <button
            onClick={onExportCsv}
            title="Export filtered rows as CSV"
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-stone-200 dark:border-stone-800 bg-white dark:bg-stone-900 hover:bg-stone-100 dark:hover:bg-stone-800 text-xs font-medium text-stone-700 dark:text-stone-200 transition cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">CSV</span>
          </button>
          <button
            onClick={onOpenSetup}
            title="Host discovery & cross-platform setup guide"
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-stone-200 dark:border-stone-800 bg-white dark:bg-stone-900 hover:bg-stone-100 dark:hover:bg-stone-800 text-xs font-medium text-stone-700 dark:text-stone-200 transition cursor-pointer"
          >
            <Terminal className="w-3.5 h-3.5" />
            <span className="hidden lg:inline">Setup</span>
          </button>
          <button
            onClick={onOpenSettings}
            className={`relative inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition cursor-pointer ${
              unpricedCount > 0
                ? 'border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-300 hover:bg-amber-100 dark:hover:bg-amber-950/50'
                : 'border-stone-200 dark:border-stone-800 bg-white dark:bg-stone-900 hover:bg-stone-100 dark:hover:bg-stone-800 text-stone-700 dark:text-stone-200'
            }`}
          >
            <Settings className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Plans</span>
            {unpricedCount > 0 && (
              <span className="px-1 py-0.2 rounded-full text-[10px] font-bold bg-amber-500 text-white leading-tight">
                {unpricedCount}
              </span>
            )}
          </button>
          <button
            onClick={onToggleDark}
            title={dark ? 'Switch to light mode' : 'Switch to dark mode'}
            aria-label="Toggle theme"
            className="p-1.5 rounded-lg border border-stone-200 dark:border-stone-800 bg-white dark:bg-stone-900 hover:bg-stone-100 dark:hover:bg-stone-800 text-stone-600 dark:text-stone-300 transition cursor-pointer"
          >
            {dark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
          </button>
        </div>
      </div>
    </header>
  )
}
