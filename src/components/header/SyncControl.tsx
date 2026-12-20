import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Check, ChevronDown, ChevronRight, Circle, Loader2, RefreshCw, Server, X } from 'lucide-react'
import type { LiveSync, MachineStatus, VendorMeta } from '../../types'
import { relativeTime } from '../../utils/format'
import { buildSyncView, describeLastSync, machineLine, summarizeRun, type MachineView, type StepView, type Tone } from '../../utils/syncSteps'
import { DESKTOP, Popover, useMediaQuery } from './Popover'

interface Props {
  generated: string
  timezone: string
  status: Record<string, MachineStatus>
  warnings?: string[]
  vendorMap: Map<string, VendorMeta>
  refreshing: boolean
  refreshNote: string
  live: LiveSync | null
  onSync: () => void
}

// Demo only: ?open=none keeps the panel closed when a sync starts, for clean captures. Read at load, before the app rewrites the URL.
const KEEP_CLOSED = __DEMO__ && new URLSearchParams(window.location.search).get('open') === 'none'

const TONE: Record<Tone, string> = {
  ok: 'text-stone-600 dark:text-stone-300',
  busy: 'text-amber-800 dark:text-amber-300',
  warn: 'text-amber-800 dark:text-amber-300',
  error: 'text-red-700 dark:text-red-300',
  muted: 'text-stone-500 dark:text-stone-400',
}

function StateIcon({ state }: { state: MachineView['state'] | 'idle' | 'idle-warn' }) {
  const cls = 'w-4 h-4 shrink-0'
  if (state === 'running') return <Loader2 className={`${cls} text-amber-700 dark:text-amber-400 animate-spin`} aria-label="working" />
  if (state === 'done' || state === 'idle') return <Check className={`${cls} text-emerald-700 dark:text-emerald-400`} aria-label="up to date" />
  if (state === 'warn' || state === 'idle-warn') return <AlertTriangle className={`${cls} text-amber-700 dark:text-amber-400`} aria-label="warning" />
  if (state === 'error') return <AlertTriangle className={`${cls} text-red-700 dark:text-red-400`} aria-label="failed" />
  return <Circle className={`${cls} text-stone-400 dark:text-stone-500`} aria-label="waiting" />
}

function StepLine({ step }: { step: StepView }) {
  const muted = step.status === 'pending' || step.status === 'skipped'
  const icon =
    step.status === 'running' ? <Loader2 className="w-3 h-3 text-amber-700 dark:text-amber-400 animate-spin" aria-label="working" /> :
    step.status === 'done' ? <Check className="w-3 h-3 text-emerald-700 dark:text-emerald-400" aria-label="done" /> :
    step.status === 'warn' || step.status === 'error' ? <AlertTriangle className="w-3 h-3 text-amber-700 dark:text-amber-400" aria-label={step.status} /> :
    <Circle className="w-3 h-3 text-stone-400 dark:text-stone-500" aria-label="waiting" />
  return (
    <li className="flex items-start gap-1.5 leading-snug">
      <span className="mt-0.5">{icon}</span>
      <span className="min-w-0">
        <span className={muted ? 'text-stone-500 dark:text-stone-400' : 'text-stone-800 dark:text-stone-100'}>{step.label}</span>
        {step.detail && !muted && <span className="block text-[11px] text-stone-500 dark:text-stone-400 break-words">{step.detail}</span>}
      </span>
    </li>
  )
}

export function SyncControl({ generated, timezone, status, warnings = [], vendorMap, refreshing, refreshNote, live, onSync }: Props) {
  const desktop = useMediaQuery(DESKTOP)
  const [open, setOpen] = useState(false)
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const anchorRef = useRef<HTMLButtonElement>(null)

  const entries = Object.entries(status)
  const okCount = entries.filter(([, s]) => s.state === 'ok').length
  const warningCount = warnings.length || entries.reduce((n, [, s]) => n + (s.warnings?.length ?? 0), 0)
  const hasIssue = okCount < entries.length || warningCount > 0

  // The panel opens when a sync starts and then stays until it is dismissed, so the result can be read.
  useEffect(() => {
    if (refreshing && !KEEP_CLOSED) setOpen(true)
  }, [refreshing])

  const view = live ? buildSyncView(live, Object.keys(status)) : null
  const finished = !!view && !refreshing
  const summary = view && finished ? summarizeRun(view, status) : null
  const current = view?.machines.find(m => m.state === 'running')

  const chipText = view && refreshing
    ? `Syncing ${Math.min(view.done + 1, Math.max(view.total, 1))}/${Math.max(view.total, 1)} · ${Math.round(view.fraction * 100)}%`
    : summary && summary.tone === 'error'
      ? 'Sync failed'
      : hasIssue
        ? `${okCount}/${entries.length} hosts · ${relativeTime(generated)}`
        : `${okCount}/${entries.length} hosts · ${relativeTime(generated)}`
  const compactText = refreshing && view ? `${Math.round(view.fraction * 100)}%` : relativeTime(generated)
  const trouble = !refreshing && (hasIssue || summary?.tone === 'error' || summary?.tone === 'warn')

  const dot = refreshing
    ? <Loader2 className="w-3.5 h-3.5 text-amber-700 dark:text-amber-400 animate-spin" aria-hidden="true" />
    : trouble
      ? <AlertTriangle className="w-3.5 h-3.5 text-amber-700 dark:text-amber-400" aria-hidden="true" />
      : <span className="w-2 h-2 rounded-full bg-emerald-600 dark:bg-emerald-400" aria-hidden="true" />

  const btn = 'inline-flex items-center gap-1.5 text-xs font-medium text-stone-700 dark:text-stone-200 transition cursor-pointer'
  const edge = 'border border-stone-300 dark:border-stone-700 bg-white dark:bg-stone-900'

  const trigger = desktop ? (
    <div className={`inline-flex items-stretch rounded-lg overflow-hidden ${edge}`}>
      <button
        type="button"
        onClick={onSync}
        disabled={refreshing}
        title="Sync all machines now"
        className={`${btn} px-2.5 py-1.5 hover:bg-stone-100 dark:hover:bg-stone-800 disabled:cursor-wait`}
      >
        <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin text-amber-700 dark:text-amber-400' : ''}`} aria-hidden="true" />
        <span>{refreshing ? 'Syncing' : 'Sync'}</span>
      </button>
      <button
        ref={anchorRef}
        type="button"
        onClick={() => setOpen(o => !o)}
        aria-haspopup="dialog"
        aria-expanded={open}
        title="Machines and sync details"
        className={`${btn} px-2.5 py-1.5 border-l border-stone-300 dark:border-stone-700 ${trouble ? 'bg-amber-50 dark:bg-amber-950/40' : ''} hover:bg-stone-100 dark:hover:bg-stone-800`}
      >
        {dot}
        <span className="tabular-nums">{chipText}</span>
        <ChevronDown className={`w-3 h-3 text-stone-500 dark:text-stone-400 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
      </button>
    </div>
  ) : (
    <button
      ref={anchorRef}
      type="button"
      onClick={() => setOpen(o => !o)}
      aria-haspopup="dialog"
      aria-expanded={open}
      aria-label={refreshing ? `Syncing, ${compactText}` : `Sync status, last synced ${compactText}`}
      className={`${btn} ${edge} rounded-lg h-10 px-2.5 ${trouble ? 'bg-amber-50 dark:bg-amber-950/40' : ''}`}
    >
      {refreshing ? dot : <RefreshCw className="w-4 h-4" aria-hidden="true" />}
      <span className="tabular-nums">{compactText}</span>
      {!refreshing && trouble && dot}
    </button>
  )

  const names = view ? view.machines.map(m => m.machine) : entries.map(([m]) => m)

  return (
    <>
      {trigger}
      <Popover open={open} onClose={() => setOpen(false)} anchorRef={anchorRef} label="Sync status" width={400}>
        <div className="p-3 text-xs">
          <div className="flex items-center gap-2 pb-2 mb-2 border-b border-stone-200 dark:border-stone-700">
            <Server className="w-4 h-4 text-stone-500 dark:text-stone-400" aria-hidden="true" />
            <h2 className="text-sm font-semibold">Sync</h2>
            <span className="text-[11px] text-stone-500 dark:text-stone-400">{timezone}</span>
            <button
              type="button"
              onClick={onSync}
              disabled={refreshing}
              className="ml-auto inline-flex items-center gap-1.5 min-h-9 px-3 rounded-lg bg-amber-500 hover:bg-amber-400 text-stone-950 text-xs font-semibold cursor-pointer disabled:opacity-70 disabled:cursor-wait"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} aria-hidden="true" />
              {refreshing ? 'Syncing…' : 'Sync now'}
            </button>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Close"
              className="inline-flex items-center justify-center w-9 h-9 rounded-lg text-stone-600 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800 cursor-pointer"
            >
              <X className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>

          <div aria-live="polite" className="mb-2">
            {view && refreshing && (
              <div>
                <div className="h-1.5 rounded-full bg-stone-200 dark:bg-stone-800 overflow-hidden">
                  <div className="h-full rounded-full bg-amber-500 transition-all duration-500" style={{ width: `${Math.max(4, Math.round(view.fraction * 100))}%` }} />
                </div>
                <div className="mt-1 text-[11px] text-stone-600 dark:text-stone-300">
                  {view.done} of {view.total} machines{current ? ` · ${current.machine}` : ''}
                </div>
              </div>
            )}
            {summary && (
              <div className={`flex items-start gap-1.5 text-[12px] font-medium ${TONE[summary.tone === 'ok' ? 'ok' : summary.tone]}`}>
                <StateIcon state={summary.tone === 'error' ? 'error' : summary.tone === 'warn' ? 'warn' : 'done'} />
                <span>{summary.headline}</span>
              </div>
            )}
            {!view && (
              <div className="text-[12px] text-stone-600 dark:text-stone-300">
                {entries.length === 0 ? 'No machines yet.' : `Last sync ${relativeTime(generated)}${hasIssue ? ' · needs attention' : ''}`}
              </div>
            )}
          </div>

          <ul className="divide-y divide-stone-100 dark:divide-stone-800">
            {names.map(machine => {
              const info = status[machine]
              const mv = view?.machines.find(m => m.machine === machine)
              const line = mv
                ? machineLine(mv, info)
                : { text: describeLastSync(info) || (info?.state === 'ok' ? 'Up to date' : info?.state || ''), tone: (info?.state === 'ok' ? 'ok' : 'warn') as Tone }
              const state = mv ? mv.state : info?.state === 'ok' ? (info.warnings?.length ? 'idle-warn' : 'idle') : 'idle-warn'
              const problem = mv ? mv.state === 'warn' || mv.state === 'error' : state === 'idle-warn'
              const open = expanded[machine] ?? problem
              const canOpen = !mv || mv.state !== 'queued'
              return (
                <li key={machine}>
                  <button
                    type="button"
                    disabled={!canOpen}
                    aria-expanded={canOpen ? open : undefined}
                    onClick={() => setExpanded(e => ({ ...e, [machine]: !open }))}
                    className="w-full flex items-start gap-2 text-left py-2 min-h-11 cursor-pointer disabled:cursor-default"
                  >
                    <span className="mt-0.5"><StateIcon state={state} /></span>
                    <span className="min-w-0 flex-1">
                      <span className="block font-medium text-[13px] text-stone-900 dark:text-stone-100 truncate">{machine}</span>
                      <span className={`block text-[11px] leading-snug ${TONE[line.tone]}`}>{line.text}</span>
                      {mv?.state === 'running' && (
                        <span className="block mt-1 h-1 w-full rounded-full bg-stone-200 dark:bg-stone-800 overflow-hidden">
                          <span className="block h-full bg-amber-500 transition-all duration-500" style={{ width: `${Math.max(6, Math.round(mv.fraction * 100))}%` }} />
                        </span>
                      )}
                    </span>
                    {canOpen && (open
                      ? <ChevronDown className="w-4 h-4 mt-0.5 text-stone-500 dark:text-stone-400" aria-hidden="true" />
                      : <ChevronRight className="w-4 h-4 mt-0.5 text-stone-500 dark:text-stone-400" aria-hidden="true" />)}
                  </button>
                  {open && canOpen && (
                    <div className="ml-6 pb-2 space-y-2">
                      {mv && (
                        <ul className="space-y-1 pl-3 border-l border-stone-200 dark:border-stone-700">
                          {mv.steps.map(st => <StepLine key={st.key} step={st} />)}
                        </ul>
                      )}
                      {(info?.warnings ?? []).map((w, i) => (
                        <div key={i} className="text-[11px] leading-snug text-amber-800 dark:text-amber-300">{w}</div>
                      ))}
                      {info && info.vendors.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {info.vendors.map(vid => {
                            const vm = vendorMap.get(vid)
                            return (
                              <span key={vid} className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-stone-100 dark:bg-stone-800 text-[11px] text-stone-700 dark:text-stone-200">
                                <span className="w-2 h-2 rounded-full" style={{ backgroundColor: vm?.color ?? '#78716c' }} aria-hidden="true" />
                                {vm?.label ?? vid}
                              </span>
                            )
                          })}
                        </div>
                      )}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>

          {refreshNote && !refreshing && view && (
            <p className="mt-2 text-[11px] text-stone-500 dark:text-stone-400">{refreshNote}</p>
          )}
          <p className="mt-2 pt-2 border-t border-stone-100 dark:border-stone-800 text-[11px] text-stone-500 dark:text-stone-400">
            Snapshot generated {new Date(generated).toLocaleString()}
          </p>
        </div>
      </Popover>
    </>
  )
}
