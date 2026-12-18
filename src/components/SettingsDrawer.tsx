import { useEffect } from 'react'
import { Download, RotateCcw, X } from 'lucide-react'
import type { BillingType, ModelRate, UserOverrides, VendorMeta } from '../types'
import { downloadText } from '../utils/format'

const RATE_PRESETS: { label: string; rate: ModelRate }[] = [
  { label: 'Gemini Pro est.', rate: { input: 1.25, output: 10, cacheRead: 0.125, cacheWrite: 0 } },
  { label: 'Gemini Flash est.', rate: { input: 0.3, output: 2.5, cacheRead: 0.03, cacheWrite: 0 } },
]

interface SettingsDrawerProps {
  open: boolean
  onClose: () => void
  vendors: VendorMeta[]
  unpricedModels: string[]
  overrides: UserOverrides
  onChangeOverrides: (next: UserOverrides) => void
  onReset: () => void
}

export function SettingsDrawer({
  open,
  onClose,
  vendors,
  unpricedModels,
  overrides,
  onChangeOverrides,
  onReset,
}: SettingsDrawerProps) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  const updateVendor = (vid: string, patch: Partial<Pick<VendorMeta, 'plan' | 'monthlyFee' | 'billing'>>) => {
    onChangeOverrides({
      ...overrides,
      vendorOverrides: {
        ...overrides.vendorOverrides,
        [vid]: {
          ...overrides.vendorOverrides[vid],
          ...patch,
        },
      },
    })
  }

  const updateModelRate = (model: string, field: keyof ModelRate, val: string) => {
    const num = parseFloat(val)
    const cur = overrides.modelRates[model] ?? { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }
    onChangeOverrides({
      ...overrides,
      modelRates: {
        ...overrides.modelRates,
        [model]: {
          ...cur,
          [field]: Number.isFinite(num) ? num : 0,
        },
      },
    })
  }

  const allModels = Array.from(new Set([...unpricedModels, ...Object.keys(overrides.modelRates)])).sort()

  const exportConfigSnippet = () => {
    const snippet = {
      vendors: Object.fromEntries(
        vendors.map(v => [
          v.id,
          { label: v.label, color: v.color, plan: v.plan, monthlyFee: v.monthlyFee, billing: v.billing, enabled: v.enabled },
        ]),
      ),
      customPricing: { models: overrides.modelRates },
    }
    downloadText('spending-config-overrides.json', JSON.stringify(snippet, null, 2), 'application/json')
  }

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="fixed inset-0 bg-black/40 backdrop-blur-[1px]" onClick={onClose} />
      <aside className="relative w-full max-w-md bg-white dark:bg-stone-950 border-l border-stone-200 dark:border-stone-800 h-full flex flex-col shadow-2xl">
        <div className="px-5 py-4 border-b border-stone-200 dark:border-stone-800 flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold">Plans & Custom Pricing</h2>
            <p className="text-xs text-stone-500 dark:text-stone-400">Changes apply live and save to server (with browser cache)</p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-stone-100 dark:hover:bg-stone-800 cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-6">
          {/* Subscriptions */}
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-stone-400 mb-3">Vendor Plans</h3>
            <div className="space-y-3">
              {vendors.map(v => (
                <div key={v.id} className="p-3 rounded-lg border border-stone-200 dark:border-stone-800 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-2 text-sm font-medium">
                      <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: v.color }} />
                      {v.label}
                    </span>
                    <span className={`text-[10px] px-1.5 py-0.5 rounded-full ${v.detected ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300' : 'bg-stone-100 text-stone-500 dark:bg-stone-800'}`}>
                      {v.detected ? 'detected' : 'configured'}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-xs">
                    <label className="flex flex-col gap-1">
                      <span className="text-[10px] text-stone-400">Plan</span>
                      <input
                        type="text"
                        value={v.plan}
                        onChange={e => updateVendor(v.id, { plan: e.target.value })}
                        className="px-2 py-1 rounded border border-stone-200 dark:border-stone-700 bg-transparent outline-none"
                      />
                    </label>
                    <label className="flex flex-col gap-1">
                      <span className="text-[10px] text-stone-400">Billing</span>
                      <select
                        value={v.billing}
                        onChange={e => updateVendor(v.id, { billing: e.target.value as BillingType })}
                        className="px-1.5 py-1 rounded border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 outline-none"
                      >
                        <option value="subscription">Sub</option>
                        <option value="payg">PAYG</option>
                      </select>
                    </label>
                    <label className="flex flex-col gap-1">
                      <span className="text-[10px] text-stone-400">$/month</span>
                      <input
                        type="number"
                        min={0}
                        step={1}
                        disabled={v.billing === 'payg'}
                        value={v.monthlyFee}
                        onChange={e => updateVendor(v.id, { monthlyFee: Number(e.target.value) || 0 })}
                        className="px-2 py-1 rounded border border-stone-200 dark:border-stone-700 bg-transparent outline-none tabular-nums disabled:opacity-40"
                      />
                    </label>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Custom Model Rates */}
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-stone-400 mb-1">
              Custom Model Rates ($ / 1M tokens)
            </h3>
            <p className="text-xs text-stone-500 dark:text-stone-400 mb-3">
              Enter rates for unpriced models (like <code className="text-[11px]">gemini-helium-high</code>) to estimate their API-equivalent cost immediately.
            </p>
            {allModels.length === 0 ? (
              <div className="text-xs text-stone-400 p-3 rounded-lg border border-dashed border-stone-200 dark:border-stone-800">
                All detected models have pricing.
              </div>
            ) : (
              <div className="space-y-3">
                {allModels.map(model => {
                  const r = overrides.modelRates[model] ?? { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }
                  return (
                    <div key={model} className="p-3 rounded-lg border border-amber-200 dark:border-amber-900/60 bg-amber-50/30 dark:bg-amber-950/15 space-y-2">
                      <div className="flex items-center justify-between gap-2 flex-wrap">
                        <span className="text-xs font-semibold">{model}</span>
                        <div className="flex items-center gap-1">
                          {RATE_PRESETS.map(p => (
                            <button
                              key={p.label}
                              onClick={() =>
                                onChangeOverrides({
                                  ...overrides,
                                  modelRates: { ...overrides.modelRates, [model]: p.rate },
                                })
                              }
                              className="px-1.5 py-0.5 rounded text-[10px] border border-amber-300 dark:border-amber-800 bg-white dark:bg-stone-900 hover:bg-amber-100 dark:hover:bg-amber-900/40 text-amber-800 dark:text-amber-300 cursor-pointer"
                            >
                              {p.label}
                            </button>
                          ))}
                        </div>
                      </div>
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                        {(['input', 'output', 'cacheRead', 'cacheWrite'] as (keyof ModelRate)[]).map(field => (
                          <label key={field} className="flex flex-col gap-1">
                            <span className="text-[10px] text-stone-500 capitalize">
                              {field === 'cacheRead' ? 'Cache R' : field === 'cacheWrite' ? 'Cache W' : field}
                            </span>
                            <input
                              type="number"
                              min={0}
                              step="0.01"
                              value={r[field] || ''}
                              placeholder="0.00"
                              onChange={e => updateModelRate(model, field, e.target.value)}
                              className="px-2 py-1 rounded border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 outline-none tabular-nums"
                            />
                          </label>
                        ))}
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </div>

        <div className="px-5 py-3.5 border-t border-stone-200 dark:border-stone-800 flex items-center justify-between gap-2">
          <button
            onClick={onReset}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-stone-200 dark:border-stone-700 text-xs font-medium hover:bg-stone-100 dark:hover:bg-stone-800 cursor-pointer"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            Reset to config.json
          </button>
          <button
            onClick={exportConfigSnippet}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-stone-900 dark:bg-amber-500 text-white dark:text-stone-950 text-xs font-medium cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            Export JSON
          </button>
        </div>
      </aside>
    </div>
  )
}
