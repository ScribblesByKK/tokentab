// Synthetic data for the public demo and for screenshots. Everything here is invented: machines, projects, sessions
// and prices are made up, and nothing is read from any real log. Output is deterministic for a given "today", so
// screenshots are reproducible, and always ends today, so the demo never looks stale.
import type { DailyRow, HourlyRow, ModelRate, SessionRow, SpendPayload, VendorMeta } from '../types'
import { addDays, parseIsoDate, toIsoDate } from '../utils/date'

export const DEMO_DAYS = 240

function mulberry32(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

interface Machine { id: string; weight: number; vendors: string[]; weekendFactor: number }

const MACHINES: Machine[] = [
  { id: 'studio-mac', weight: 1.0, vendors: ['claude', 'codex', 'copilot'], weekendFactor: 0.35 },
  { id: 'dev-box', weight: 0.8, vendors: ['claude', 'opencode', 'gemini'], weekendFactor: 0.5 },
  { id: 'work-laptop', weight: 0.55, vendors: ['claude', 'copilot', 'codex'], weekendFactor: 0.08 },
  { id: 'travel-air', weight: 0.25, vendors: ['claude', 'gemini'], weekendFactor: 0.9 },
]

const VENDORS: VendorMeta[] = [
  { id: 'claude', label: 'Claude Code', color: '#d97706', plan: 'Max 5x', monthlyFee: 100, billing: 'subscription', enabled: true, detected: true },
  { id: 'codex', label: 'Codex CLI', color: '#10b981', plan: 'Plus', monthlyFee: 20, billing: 'subscription', enabled: true, detected: true },
  { id: 'copilot', label: 'GitHub Copilot', color: '#8b5cf6', plan: 'Pro', monthlyFee: 10, billing: 'subscription', enabled: true, detected: true },
  { id: 'gemini', label: 'Gemini CLI', color: '#6366f1', plan: 'Free tier', monthlyFee: 0, billing: 'subscription', enabled: true, detected: true },
  { id: 'opencode', label: 'OpenCode', color: '#14b8a6', plan: 'PAYG', monthlyFee: 0, billing: 'payg', enabled: true, detected: true },
]

// $ per million tokens (illustrative)
const RATES: Record<string, ModelRate> = {
  'opus-4-1': { input: 15, output: 75, cacheRead: 1.5, cacheWrite: 18.75 },
  'sonnet-4-5': { input: 3, output: 15, cacheRead: 0.3, cacheWrite: 3.75 },
  'haiku-4-5': { input: 1, output: 5, cacheRead: 0.1, cacheWrite: 1.25 },
  'gpt-5-codex': { input: 1.25, output: 10, cacheRead: 0.125, cacheWrite: 0 },
  'gpt-4.1': { input: 2, output: 8, cacheRead: 0.5, cacheWrite: 0 },
  'gemini-2.5-pro': { input: 1.25, output: 10, cacheRead: 0.31, cacheWrite: 0 },
  'deepseek-v3.2': { input: 0.28, output: 0.42, cacheRead: 0.028, cacheWrite: 0 },
  'qwen3-coder:30b': { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
}

const MODEL_MIX: Record<string, [string, number][]> = {
  claude: [['sonnet-4-5', 0.62], ['opus-4-1', 0.18], ['haiku-4-5', 0.2]],
  codex: [['gpt-5-codex', 1]],
  copilot: [['gpt-4.1', 1]],
  gemini: [['gemini-2.5-pro', 1]],
  opencode: [['deepseek-v3.2', 0.8], ['qwen3-coder:30b', 0.2]],
}

// "Output tokens per row" scale and cache behaviour per vendor
const PROFILE: Record<string, { out: number; inRatio: number; cacheRead: number; cacheWrite: number; p: number }> = {
  claude: { out: 260_000, inRatio: 0.03, cacheRead: 42, cacheWrite: 3.2, p: 0.92 },
  codex: { out: 700_000, inRatio: 0.35, cacheRead: 9, cacheWrite: 0, p: 0.7 },
  copilot: { out: 260_000, inRatio: 0.9, cacheRead: 14, cacheWrite: 0, p: 0.75 },
  gemini: { out: 520_000, inRatio: 0.6, cacheRead: 5, cacheWrite: 0, p: 0.5 },
  opencode: { out: 1_400_000, inRatio: 0.5, cacheRead: 18, cacheWrite: 0, p: 0.55 },
}

const PROJECTS = ['tidepool-api', 'lumen-web', 'ledgerline', 'pixel-forge', 'notes-sync', 'infra', 'dotfiles']
const PROJECT_WEIGHT = [0.26, 0.22, 0.16, 0.12, 0.1, 0.09, 0.05]

const TITLES: Record<string, string[]> = {
  'tidepool-api': ['Retry webhook deliveries with backoff', 'Paginate the events endpoint', 'Fix flaky rate-limit test', 'Add idempotency keys to POST /charges', 'Trace slow query in the usage rollup', 'Migrate sessions table to UUIDv7'],
  'lumen-web': ['Dark mode contrast pass', 'Virtualise the long activity list', 'Fix focus trap in the settings dialog', 'Add keyboard shortcuts for navigation', 'Replace moment with date-fns', 'Investigate hydration mismatch on /pricing'],
  ledgerline: ['Reconcile rounding between exports', 'Add multi-currency totals', 'Parse OFX files with odd encodings', 'Speed up the import preview', 'Document the CSV schema'],
  'pixel-forge': ['Port the blur shader to WebGPU', 'Reduce atlas packing time', 'Fix off-by-one in tile slicing', 'Add a CLI progress bar'],
  'notes-sync': ['Resolve merge conflicts in shared notes', 'Debug sync loop on flaky Wi-Fi', 'Encrypt attachments at rest', 'Write tests for the conflict resolver'],
  infra: ['Move the staging cluster to spot nodes', 'Terraform: split the networking module', 'Alert on certificate expiry', 'Cut CI time by caching toolchains'],
  dotfiles: ['Tidy the zsh startup time', 'Add a bootstrap script for new machines', 'Sort out the tmux plugin mess'],
}

const BRANCHES = ['main', 'main', 'feat/pagination', 'fix/flaky-test', 'chore/deps', 'feat/dark-mode', 'refactor/cleanup', 'feat/export']
const EFFORTS = ['low', 'medium', 'medium', 'high']

function pick<T>(rnd: () => number, items: T[], weights?: number[]): T {
  if (!weights) return items[Math.floor(rnd() * items.length)]
  const total = weights.reduce((a, b) => a + b, 0)
  let r = rnd() * total
  for (let i = 0; i < items.length; i++) {
    r -= weights[i]
    if (r <= 0) return items[i]
  }
  return items[items.length - 1]
}

function cost(rate: ModelRate, inp: number, out: number, cr: number, cw: number): number {
  return (inp * rate.input + out * rate.output + cr * rate.cacheRead + cw * rate.cacheWrite) / 1_000_000
}

function lognormal(rnd: () => number, median: number, spread: number): number {
  const u = Math.max(rnd(), 1e-9)
  const v = rnd()
  const z = Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v)
  return median * Math.exp(spread * z)
}

interface Row { date: string; machine: string; vendor: string; project: string; model: string; inp: number; out: number; cr: number; cw: number }

export function generateDemoPayload(now: Date = new Date()): SpendPayload {
  const rnd = mulberry32(20260101)
  const today = toIsoDate(now)
  const rows = new Map<string, Row>()
  const sessions: SessionRow[] = []
  const hourly = new Map<string, HourlyRow>()
  const unpriced = new Set<string>()

  const addRow = (date: string, machine: string, vendor: string, project: string, model: string, inp: number, out: number, cr: number, cw: number) => {
    const key = [date, machine, vendor, project, model].join('|')
    const r = rows.get(key) ?? { date, machine, vendor, project, model, inp: 0, out: 0, cr: 0, cw: 0 }
    r.inp += inp; r.out += out; r.cr += cr; r.cw += cw
    rows.set(key, r)
  }
  const addHour = (date: string, machine: string, hour: number, model: string, c: number, tokens: number, events: number) => {
    const dow = (parseIsoDate(date).getDay() + 6) % 7
    const key = `${date}|${hour}|${machine}|${model}`
    const h = hourly.get(key) ?? { date, dow, hour, machine, vendor: 'claude', model, cost: 0, tokens: 0, events: 0 }
    h.cost += c; h.tokens += tokens; h.events += events
    hourly.set(key, h)
  }

  // A quiet stretch (holiday) and a few spike days make the charts less uniform.
  const quietFrom = 120
  const spikes = new Set([9, 33, 61, 88, 150])
  let sid = 0

  for (let i = DEMO_DAYS - 1; i >= 0; i--) {
    const date = addDays(today, -i)
    const dow = (parseIsoDate(date).getDay() + 6) % 7
    const weekend = dow >= 5
    const growth = 0.42 + 0.58 * (1 - i / DEMO_DAYS)
    const quiet = i >= quietFrom && i < quietFrom + 9
    for (const m of MACHINES) {
      const dayFactor = (weekend ? m.weekendFactor : 1) * m.weight * growth * (quiet ? 0.04 : 1) * (spikes.has(i) ? 2.1 : 1)
      for (const vendor of m.vendors) {
        const prof = PROFILE[vendor]
        if (rnd() > prof.p * Math.min(1, dayFactor * 1.6)) continue
        const nRows = vendor === 'claude' ? 1 + Math.floor(rnd() * 3) : 1
        for (let k = 0; k < nRows; k++) {
          const model = pick(rnd, MODEL_MIX[vendor].map(x => x[0]), MODEL_MIX[vendor].map(x => x[1]))
          const out = Math.max(2_000, Math.round(lognormal(rnd, prof.out * dayFactor, 0.7)))
          const inp = Math.round(out * prof.inRatio * (0.6 + rnd() * 0.8))
          const cr = Math.round(out * prof.cacheRead * (0.7 + rnd() * 0.6))
          const cw = Math.round(out * prof.cacheWrite * (0.7 + rnd() * 0.6))
          if (vendor === 'claude') {
            const project = pick(rnd, PROJECTS, PROJECT_WEIGHT)
            addRow(date, m.id, vendor, project, model, inp, out, cr, cw)
            // one session per Claude row
            const rate = RATES[model]
            const startHour = pick(rnd, [8, 9, 10, 11, 13, 14, 15, 16, 17, 20, 21, 22], [2, 5, 6, 5, 3, 6, 6, 4, 2, 2, 2, 1])
            const lengthH = Math.min(6, 1 + Math.floor(rnd() * 4) + (model === 'opus-4-1' ? 1 : 0))
            const c = cost(rate, inp, out, cr, cw)
            const first = new Date(`${date}T${String(startHour).padStart(2, '0')}:${String(Math.floor(rnd() * 60)).padStart(2, '0')}:00`)
            const last = new Date(first.getTime() + lengthH * 3_600_000 - 60_000 * Math.floor(rnd() * 25))
            const hasWt = rnd() < 0.12
            sessions.push({
              id: `demo-${String(++sid).padStart(4, '0')}-${Math.floor(rnd() * 1e8).toString(16)}`,
              title: pick(rnd, TITLES[project]),
              machine: m.id,
              vendor,
              project,
              worktree: hasWt ? `wt-${Math.floor(rnd() * 90 + 10)}` : null,
              branch: pick(rnd, BRANCHES),
              effort: pick(rnd, EFFORTS),
              firstActivity: first.toISOString(),
              lastActivity: last.toISOString(),
              cost: Math.round(c * 1e6) / 1e6,
              inputTokens: inp,
              outputTokens: out,
              cacheReadTokens: cr,
              cacheWriteTokens: cw,
              totalTokens: inp + out + cr + cw,
              models: [model],
              unpriced: false,
            })
            // spread the session over its hours
            for (let h = 0; h < lengthH; h++) {
              const share = (0.6 + rnd() * 0.8) / lengthH
              addHour(date, m.id, (startHour + h) % 24, model, c * share, Math.round((inp + out + cr + cw) * share), 4 + Math.floor(rnd() * 30))
            }
          } else {
            addRow(date, m.id, vendor, `(${VENDORS.find(v => v.id === vendor)!.label})`, model, inp, out, cr, cw)
          }
        }
      }
    }
  }

  const daily: DailyRow[] = [...rows.values()]
    .map(r => {
      const rate = RATES[r.model]
      const isUnpriced = r.model === 'qwen3-coder:30b'
      if (isUnpriced) unpriced.add(r.model)
      return {
        date: r.date,
        machine: r.machine,
        vendor: r.vendor,
        project: r.project,
        model: r.model,
        cost: isUnpriced ? 0 : Math.round(cost(rate, r.inp, r.out, r.cr, r.cw) * 1e6) / 1e6,
        inputTokens: r.inp,
        outputTokens: r.out,
        cacheReadTokens: r.cr,
        cacheWriteTokens: r.cw,
        totalTokens: r.inp + r.out + r.cr + r.cw,
        unpriced: isUnpriced,
      }
    })
    .sort((a, b) => a.date.localeCompare(b.date) || a.vendor.localeCompare(b.vendor) || a.machine.localeCompare(b.machine) || a.project.localeCompare(b.project) || a.model.localeCompare(b.model))

  const projectOrigins: Record<string, string> = {}
  for (const p of PROJECTS) projectOrigins[p] = `https://github.com/example-org/${p}.git`
  const projectWorktrees: Record<string, string[]> = {}
  for (const s of sessions) {
    if (s.worktree) (projectWorktrees[s.project] ??= []).push(s.worktree)
  }
  for (const k of Object.keys(projectWorktrees)) projectWorktrees[k] = [...new Set(projectWorktrees[k])].sort()

  const status: SpendPayload['status'] = {}
  for (const m of MACHINES) status[m.id] = { state: 'ok', fresh: true, vendors: m.vendors, warnings: [] }

  return {
    generated: new Date(now.getTime() - 4 * 60_000).toISOString(),
    timezone: 'UTC',
    status,
    warnings: [],
    machines: MACHINES.map(m => m.id).sort(),
    vendors: VENDORS,
    projectOrigins,
    projectWorktrees,
    daily,
    sessions: sessions.sort((a, b) => b.cost - a.cost).slice(0, 500),
    hourly: [...hourly.values()]
      .map(h => ({ ...h, cost: Math.round(h.cost * 1e6) / 1e6 }))
      .sort((a, b) => a.date.localeCompare(b.date) || a.hour - b.hour || a.machine.localeCompare(b.machine)),
    unpricedModels: [...unpriced].sort(),
    customPricing: { models: {} },
  }
}
