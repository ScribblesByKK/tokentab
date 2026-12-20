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
