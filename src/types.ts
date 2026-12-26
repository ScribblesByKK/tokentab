export type BillingType = 'subscription' | 'payg'

export interface VendorMeta {
  id: string
  label: string
  color: string
  plan: string
  monthlyFee: number
  billing: BillingType
  enabled: boolean
  detected: boolean
}

export interface ModelRate {
  input: number
  output: number
  cacheRead: number
  cacheWrite: number
}

export interface SyncSummary {
  listed: number
  unchanged: number
  new: number
  changed: number
  extended: number
  bytes: number
  seconds: number
  at: string
}

export interface IndexSummary {
  files: number
  parsed: number
  appended: number
  unreadable: number
  bytes: number
}

export interface MachineStatus {
  state: string
  fresh: boolean
  vendors: string[]
  warnings?: string[]
  sync?: SyncSummary
  index?: IndexSummary
}

export type StepStatus = 'running' | 'done' | 'warn' | 'error' | 'skipped'

export interface StepState {
  status: StepStatus
  detail: string
  n?: number
  of?: number
  bytes?: number
  startedAt?: string
  finishedAt?: string
}

/** What GET /api/status reports while (and just after) a sync runs. */
export interface LiveSync {
  running: boolean
  machines: string[]
  steps: Record<string, Record<string, StepState>>
}

export interface DailyRow {
  date: string
  machine: string
  vendor: string
  project: string
  model: string
  cost: number
  inputTokens: number
  outputTokens: number
  cacheReadTokens: number
  cacheWriteTokens: number
  totalTokens: number
  unpriced: boolean
}

export interface SessionRow {
  id: string
  title: string
  machine: string
  vendor: string
  project: string
  worktree?: string | null
  branch?: string | null
  effort?: string | null
  firstActivity: string
  lastActivity: string
  cost: number
  inputTokens: number
  outputTokens: number
  cacheReadTokens: number
  cacheWriteTokens: number
  totalTokens: number
  models: string[]
  unpriced: boolean
}

export interface HourlyRow {
  date: string
  dow: number // 0=Mon..6=Sun
  hour: number // 0..23
  machine: string
  vendor: string
  model?: string
  cost: number
  tokens: number
  events: number
}

export interface SpendPayload {
  generated: string
  timezone: string
  status: Record<string, MachineStatus>
  warnings?: string[]
  machines: string[]
  vendors: VendorMeta[]
  projectOrigins?: Record<string, string>
  projectWorktrees?: Record<string, string[]>
  daily: DailyRow[]
  sessions: SessionRow[]
  hourly: HourlyRow[]
  unpricedModels: string[]
  customPricing: {
    models?: Record<string, ModelRate>
  }
}

export type DatePreset =
  | 'today'
  | 'yesterday'
  | '7d'
  | '30d'
  | 'mtd'
  | '3m'
  | '6m'
  | 'this_year'
  | 'prev_year'
  | 'all'
  | 'month'
  | 'custom'

export type MetricMode = 'cost' | 'tokens'
export type Granularity = 'daily' | 'weekly' | 'monthly'
export type StackBy = 'vendor' | 'model' | 'machine'
export type TabId = 'overview' | 'projections' | 'activity' | 'breakdowns'

export interface UserOverrides {
  vendorOverrides: Record<string, Partial<Pick<VendorMeta, 'plan' | 'monthlyFee' | 'billing'>>>
  modelRates: Record<string, ModelRate>
}

export interface DateRange {
  start: string // YYYY-MM-DD
  end: string   // YYYY-MM-DD
  label: string
}
