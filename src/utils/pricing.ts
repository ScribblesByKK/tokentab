import type { DailyRow, ModelRate, SessionRow, SpendPayload, UserOverrides, VendorMeta } from '../types'

const STORAGE_KEY = 'agent_spending_overrides_v1'

export function loadOverrides(): UserOverrides {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return { vendorOverrides: {}, modelRates: {} }
    const parsed = JSON.parse(raw)
    return {
      vendorOverrides: parsed.vendorOverrides ?? {},
      modelRates: parsed.modelRates ?? {},
    }
  } catch {
    return { vendorOverrides: {}, modelRates: {} }
  }
}

export function saveOverrides(ov: UserOverrides): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(ov))
  } catch {
    // ignore storage errors
  }
}

export function clearOverrides(): void {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // ignore
  }
}

function findRate(model: string, rates: Record<string, ModelRate>): ModelRate | undefined {
  if (rates[model]) return rates[model]
  const key = Object.keys(rates).find(k => k && (model.includes(k) || k.includes(model)))
  return key ? rates[key] : undefined
}

export function computeRateCost(
  rate: ModelRate,
  inputTokens: number,
  outputTokens: number,
  cacheReadTokens: number,
  cacheWriteTokens: number,
): number {
  return (
    (inputTokens * (rate.input || 0) +
      outputTokens * (rate.output || 0) +
      cacheReadTokens * (rate.cacheRead || 0) +
      cacheWriteTokens * (rate.cacheWrite || 0)) /
    1_000_000
  )
}

export function applyOverrides(payload: SpendPayload, overrides: UserOverrides): {
  vendors: VendorMeta[]
  vendorMap: Map<string, VendorMeta>
  daily: DailyRow[]
  sessions: SessionRow[]
  unpricedModels: string[]
} {
  const vendors = payload.vendors.map(v => {
    const ov = overrides.vendorOverrides[v.id]
    return ov ? { ...v, ...ov } : v
  })
  const vendorMap = new Map(vendors.map(v => [v.id, v]))

  const mergedRates: Record<string, ModelRate> = {
    ...(payload.customPricing?.models ?? {}),
    ...overrides.modelRates,
  }

  const unpriced = new Set<string>()
  const daily = payload.daily.map(r => {
    const rate = findRate(r.model, mergedRates)
    if (rate && (r.unpriced || overrides.modelRates[r.model])) {
      return {
        ...r,
        cost: computeRateCost(rate, r.inputTokens, r.outputTokens, r.cacheReadTokens, r.cacheWriteTokens),
        unpriced: false,
      }
    }
    if (r.unpriced) unpriced.add(r.model)
    return r
  })

  const sessions = payload.sessions.map(s => {
    const model = s.models[0]
    if (!model) return s
    const rate = findRate(model, mergedRates)
    if (rate && (s.unpriced || overrides.modelRates[model])) {
      return {
        ...s,
        cost: computeRateCost(rate, s.inputTokens, s.outputTokens, s.cacheReadTokens, s.cacheWriteTokens),
        unpriced: false,
      }
    }
    return s
  })

  return { vendors, vendorMap, daily, sessions, unpricedModels: Array.from(unpriced).sort() }
}

const FALLBACK_COLORS = [
  '#d97706', '#3b82f6', '#10b981', '#8b5cf6', '#ec4899',
  '#06b6d4', '#f97316', '#84cc16', '#f43f5e', '#6366f1',
]

export function hashColor(key: string): string {
  let h = 2166136261
  for (let i = 0; i < key.length; i++) {
    h ^= key.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return FALLBACK_COLORS[Math.abs(h) % FALLBACK_COLORS.length]
}

export function seriesColor(key: string, _idx: number, vendorMap: Map<string, VendorMeta>): string {
  const vm = vendorMap.get(key)
  if (vm) return vm.color
  return hashColor(key)
}
