import type { DailyRow, HourlyRow, ModelRate, SessionRow, SpendPayload, UserOverrides, VendorMeta } from '../types'

const STORAGE_KEY = 'tokentab_overrides_v1'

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

export function hasOverrides(ov: UserOverrides): boolean {
  return Object.keys(ov.vendorOverrides).length > 0 || Object.keys(ov.modelRates).length > 0
}

export async function fetchServerOverrides(): Promise<UserOverrides | null> {
  try {
    const res = await fetch('./api/overrides', { cache: 'no-store' })
    if (!res.ok) return null
    const parsed = await res.json()
    if (!parsed || typeof parsed !== 'object') return null
    return {
      vendorOverrides: parsed.vendorOverrides ?? {},
      modelRates: parsed.modelRates ?? {},
    }
  } catch {
    return null
  }
}

export async function saveServerOverrides(ov: UserOverrides): Promise<boolean> {
  try {
    const res = await fetch('./api/overrides', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(ov),
    })
    return res.ok
  } catch {
    return false
  }
}

export async function deleteServerOverrides(): Promise<boolean> {
  try {
    const res = await fetch('./api/overrides', { method: 'DELETE' })
    return res.ok
  } catch {
    return false
  }
}

const RATE_KEY_BOUNDARY = new Set([':', '-', '/', '@', '.', '_'])

export function findRate(model: string, rates: Record<string, ModelRate>): ModelRate | undefined {
  if (rates[model]) return rates[model]
  let bestKey = ''
  for (const k of Object.keys(rates)) {
    if (!k || k.length >= model.length || !model.startsWith(k)) continue
    const boundary = RATE_KEY_BOUNDARY.has(k[k.length - 1]) || RATE_KEY_BOUNDARY.has(model[k.length])
    if (boundary && k.length > bestKey.length) bestKey = k
  }
  return bestKey ? rates[bestKey] : undefined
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
  hourly: HourlyRow[]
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
    if (s.models.length === 0) return s
    if (s.models.length === 1) {
      const model = s.models[0]
      const rate = findRate(model, mergedRates)
      if (rate && (s.unpriced || overrides.modelRates[model])) {
        return {
          ...s,
          cost: computeRateCost(rate, s.inputTokens, s.outputTokens, s.cacheReadTokens, s.cacheWriteTokens),
          unpriced: false,
        }
      }
      return s
    }
    // Multi-model sessions only carry aggregate token totals, so avoid overwriting ccusage's exact per-model cost
    // when the session is already priced. For fully unpriced sessions, apply the first matching rate and clear the
    // unpriced flag only once every model in the session has a rate.
    if (s.unpriced && s.cost === 0) {
      const matches = s.models.map(m => findRate(m, mergedRates))
      const firstRate = matches.find((r): r is ModelRate => Boolean(r))
      if (firstRate) {
        return {
          ...s,
          cost: computeRateCost(firstRate, s.inputTokens, s.outputTokens, s.cacheReadTokens, s.cacheWriteTokens),
          unpriced: matches.some(r => !r),
        }
      }
    }
    return s
  })

  const origCostByDmv = new Map<string, number>()
  const newCostByDmv = new Map<string, number>()
  const origCostByDmvm = new Map<string, number>()
  const newCostByDmvm = new Map<string, number>()
  for (let i = 0; i < payload.daily.length; i++) {
    const orig = payload.daily[i]
    const updated = daily[i]
    const dmv = `${orig.date}\0${orig.machine}\0${orig.vendor}`
    const dmvm = `${dmv}\0${orig.model}`
    origCostByDmv.set(dmv, (origCostByDmv.get(dmv) ?? 0) + orig.cost)
    newCostByDmv.set(dmv, (newCostByDmv.get(dmv) ?? 0) + updated.cost)
    origCostByDmvm.set(dmvm, (origCostByDmvm.get(dmvm) ?? 0) + orig.cost)
    newCostByDmvm.set(dmvm, (newCostByDmvm.get(dmvm) ?? 0) + updated.cost)
  }

  const tokByDmv = new Map<string, number>()
  const origHourlyCostByDmv = new Map<string, number>()
  const tokByDmvm = new Map<string, number>()
  const origHourlyCostByDmvm = new Map<string, number>()
  for (const h of payload.hourly) {
    const dmv = `${h.date}\0${h.machine}\0${h.vendor}`
    tokByDmv.set(dmv, (tokByDmv.get(dmv) ?? 0) + h.tokens)
    origHourlyCostByDmv.set(dmv, (origHourlyCostByDmv.get(dmv) ?? 0) + h.cost)
    if (h.model) {
      const dmvm = `${dmv}\0${h.model}`
      tokByDmvm.set(dmvm, (tokByDmvm.get(dmvm) ?? 0) + h.tokens)
      origHourlyCostByDmvm.set(dmvm, (origHourlyCostByDmvm.get(dmvm) ?? 0) + h.cost)
    }
  }

  const hourly = payload.hourly.map(h => {
    const dmv = `${h.date}\0${h.machine}\0${h.vendor}`
    const useModel = Boolean(h.model)
    const key = useModel ? `${dmv}\0${h.model}` : dmv
    const origCost = (useModel ? origCostByDmvm : origCostByDmv).get(key) ?? 0
    const newCost = (useModel ? newCostByDmvm : newCostByDmv).get(key) ?? origCost
    if (Math.abs(newCost - origCost) <= 1e-9) return h
    const totalTok = (useModel ? tokByDmvm : tokByDmv).get(key) ?? 0
    const origHourlyCost = (useModel ? origHourlyCostByDmvm : origHourlyCostByDmv).get(key) ?? 0
    let estCost = h.cost
    if (origCost === 0 && totalTok > 0) {
      estCost = newCost * (h.tokens / totalTok)
    } else if (origHourlyCost > 0) {
      estCost = h.cost * (newCost / origHourlyCost)
    } else if (totalTok > 0) {
      estCost = newCost * (h.tokens / totalTok)
    }
    return { ...h, cost: estCost }
  })

  return { vendors, vendorMap, daily, sessions, hourly, unpricedModels: Array.from(unpriced).sort() }
}

const FALLBACK_COLORS = [
  '#d97706', '#3b82f6', '#10b981', '#8b5cf6', '#ec4899',
  '#06b6d4', '#f97316', '#84cc16', '#f43f5e', '#6366f1',
]

/** A stable number for a name, so the same model or machine keeps the same colour from one view to the next. */
export function hashIndex(key: string): number {
  let h = 2166136261
  for (let i = 0; i < key.length; i++) {
    h ^= key.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return Math.abs(h)
}

export function hashColor(key: string): string {
  return FALLBACK_COLORS[hashIndex(key) % FALLBACK_COLORS.length]
}

export function seriesColor(key: string, _idx: number, vendorMap: Map<string, VendorMeta>): string {
  const vm = vendorMap.get(key)
  if (vm) return vm.color
  return hashColor(key)
}
