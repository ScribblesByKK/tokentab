import type { LiveSync, MachineStatus, StepState, StepStatus } from '../types'
import { formatBytes } from './format'

/** The steps a machine goes through, in order. Local machines skip "list" and "fetch". */
export const STEP_ORDER = ['list', 'fetch', 'index', 'origins', 'price'] as const
export type StepKey = (typeof STEP_ORDER)[number]

export const STEP_LABELS: Record<StepKey, string> = {
  list: 'Connect & list files',
  fetch: 'Fetch new files',
  index: 'Read new log data',
  origins: 'Match git repositories',
  price: 'Price usage',
}

export type RowState = 'queued' | 'running' | 'done' | 'warn' | 'error'

export interface StepView {
  key: StepKey
  label: string
  status: StepStatus | 'pending'
  detail: string
  /** 0..1 when the step reports how far along it is */
  fraction?: number
}

export interface MachineView {
  machine: string
  state: RowState
  steps: StepView[]
  /** 0..1 over this machine's steps */
  fraction: number
}

export interface SyncView {
  machines: MachineView[]
  /** 0..1 over every machine */
  fraction: number
  done: number
  total: number
  report?: StepState
}

const FINISHED: ReadonlySet<string> = new Set(['done', 'warn', 'error', 'skipped'])

function stepFraction(s: StepState | undefined): number {
  if (!s) return 0
  if (FINISHED.has(s.status)) return 1
  if (s.of && s.of > 0 && typeof s.n === 'number') return Math.min(0.95, s.n / s.of)
  return 0.15
}

/** Turn the raw /api/status progress into rows for the machines flyout. Pure, so it can be tested. */
export function buildSyncView(live: LiveSync | null | undefined, knownMachines: string[] = []): SyncView {
  const steps = live?.steps ?? {}
  const order = [...(live?.machines ?? [])]
  for (const m of Object.keys(steps)) if (m !== '*' && !order.includes(m)) order.push(m)
  if (order.length === 0) for (const m of knownMachines) order.push(m)

  const machines: MachineView[] = order.map(machine => {
    const mine = steps[machine] ?? {}
    const present = STEP_ORDER.filter(k => mine[k])
    const remote = !!(mine.list || mine.fetch)   // the local machine has nothing to fetch
    const views: StepView[] = STEP_ORDER.filter(k => remote || (k !== 'list' && k !== 'fetch')).map(key => {
      const st = mine[key]
      return {
        key,
        label: STEP_LABELS[key],
        status: st ? st.status : 'pending',
        detail: st?.detail ?? '',
        fraction: st && st.status === 'running' && st.of ? Math.min(1, (st.n ?? 0) / st.of) : undefined,
      } satisfies StepView
    })
    const priced = mine.price
    let state: RowState = 'queued'
    if (present.length > 0) state = 'running'
    if (priced && FINISHED.has(priced.status)) state = 'done'
    if (Object.values(mine).some(s => s.status === 'error')) state = 'error'
    else if (state === 'done' && Object.values(mine).some(s => s.status === 'warn')) state = 'warn'
    const expected = views.length || 1
    const fraction = views.reduce((a, v) => a + stepFraction(mine[v.key]), 0) / expected
    return { machine, state, steps: views, fraction: state === 'done' || state === 'warn' || state === 'error' ? 1 : Math.min(0.97, fraction) }
  })
  const total = machines.length
  const done = machines.filter(m => m.state === 'done' || m.state === 'warn' || m.state === 'error').length
  const fraction = total === 0 ? 0 : machines.reduce((a, m) => a + m.fraction, 0) / total
  return { machines, fraction, done, total, report: steps['*']?.write }
}

export function formatDuration(seconds: number): string {
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`
  if (seconds < 60) return `${seconds.toFixed(1)} s`
  return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`
}

/** The one line shown under a machine once a sync has finished, from the summary saved in data.json. */
export function describeLastSync(status: MachineStatus | undefined): string {
  const sync = status?.sync
  if (!sync) return ''
  const moved = sync.new + sync.changed + sync.extended
  const head = moved === 0
    ? `Nothing new (${sync.listed.toLocaleString()} files checked)`
    : [sync.new && `${sync.new.toLocaleString()} new`, sync.changed && `${sync.changed.toLocaleString()} changed`, sync.extended && `${sync.extended.toLocaleString()} extended`]
        .filter(Boolean).join(', ') + ` · ${formatBytes(sync.bytes)}`
  return `${head} · ${formatDuration(sync.seconds)}`
}

/** Short names for the step a machine is on right now, for the one-line view. */
export const STEP_SHORT: Record<StepKey, string> = {
  list: 'Listing files',
  fetch: 'Fetching new files',
  index: 'Reading logs',
  origins: 'Matching repositories',
  price: 'Pricing usage',
}

export type Tone = 'ok' | 'busy' | 'warn' | 'error' | 'muted'

/** One line per machine for the sync panel: what it is doing, or what the last sync did. */
export function machineLine(view: MachineView, status?: MachineStatus): { text: string; tone: Tone } {
  switch (view.state) {
    case 'queued':
      return { text: 'Waiting', tone: 'muted' }
    case 'running': {
      const active = view.steps.find(s => s.status === 'running') ?? view.steps.find(s => s.status === 'pending')
      const base = active ? STEP_SHORT[active.key] : 'Working'
      const frac = active?.fraction !== undefined ? ` ${Math.round(active.fraction * 100)}%` : ''
      return { text: `${base}${frac}`, tone: 'busy' }
    }
    case 'error':
    case 'warn': {
      const bad = view.steps.find(s => s.status === 'error') ?? view.steps.find(s => s.status === 'warn')
      return { text: bad?.detail || (view.state === 'error' ? 'Failed' : 'Finished with a warning'), tone: view.state }
    }
    default: {
      const line = describeLastSync(status)
      if (line) return { text: line, tone: 'ok' }
      const fetched = view.steps.find(s => s.key === 'fetch')?.detail || view.steps.find(s => s.key === 'index')?.detail
      return { text: fetched || 'Up to date', tone: 'ok' }
    }
  }
}

export interface RunSummary {
  headline: string
  tone: Tone
}

/** The sentence at the top of the panel once a run is over: how many machines, what moved, any trouble. */
export function summarizeRun(view: SyncView, status: Record<string, MachineStatus>): RunSummary {
  const bad = view.machines.filter(m => m.state === 'error')
  const warn = view.machines.filter(m => m.state === 'warn')
  let files = 0
  let bytes = 0
  let seconds = 0
  for (const m of view.machines) {
    const s = status[m.machine]?.sync
    if (!s) continue
    files += s.new + s.changed + s.extended
    bytes += s.bytes
    seconds = Math.max(seconds, s.seconds)
  }
  const machines = `${view.total} machine${view.total === 1 ? '' : 's'}`
  const moved = files === 0 ? 'nothing new' : `${files.toLocaleString()} file${files === 1 ? '' : 's'} · ${formatBytes(bytes)}`
  const took = seconds > 0 ? ` · ${formatDuration(seconds)}` : ''
  if (bad.length > 0) return { headline: `${bad.length} of ${machines} failed: ${bad.map(m => m.machine).join(', ')}`, tone: 'error' }
  if (warn.length > 0) return { headline: `Synced ${machines} with ${warn.length} warning${warn.length === 1 ? '' : 's'} · ${moved}${took}`, tone: 'warn' }
  return { headline: `Synced ${machines} · ${moved}${took}`, tone: 'ok' }
}
