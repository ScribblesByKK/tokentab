import type { ReactNode } from 'react'

export interface TooltipItem {
  name?: string | number
  value?: number | string | readonly (string | number)[]
  color?: string
  dataKey?: string | number | ((obj: unknown) => unknown)
}

export function ChartTooltip({
  active,
  payload,
  label,
  valueFormatter,
  labelFormatter,
  showTotal = false,
  footer,
}: {
  active?: boolean
  payload?: readonly TooltipItem[]
  label?: string | number
  valueFormatter?: (val: number, name: string) => string
  labelFormatter?: (key: string) => string
  showTotal?: boolean
  footer?: ReactNode
}) {
  if (!active || !payload?.length) return null
  const total = showTotal ? payload.reduce((s, p) => s + Number(p.value || 0), 0) : 0
  return (
    <div className="rounded-lg border border-stone-200 dark:border-stone-700 bg-white/95 dark:bg-stone-900/95 text-stone-800 dark:text-stone-100 shadow-xl backdrop-blur-sm p-2.5 text-xs min-w-[168px]">
      {label !== undefined && label !== '' && (
        <div className="font-semibold mb-1.5 flex items-center justify-between gap-4 border-b border-stone-100 dark:border-stone-800 pb-1">
          <span>{label}</span>
          {showTotal && valueFormatter && (
            <span className="tabular-nums text-stone-900 dark:text-white">{valueFormatter(total, 'Total')}</span>
          )}
        </div>
      )}
      <div className="space-y-1">
        {payload.map((p, idx) => {
          const rawKey = String(p.name ?? (typeof p.dataKey === 'function' ? undefined : p.dataKey) ?? idx)
          const displayName = labelFormatter ? labelFormatter(rawKey) : rawKey
          const numVal = Number(p.value ?? 0)
          return (
            <div key={`${rawKey}-${idx}`} className="flex items-center justify-between gap-3">
              <span className="inline-flex items-center gap-1.5 min-w-0 truncate max-w-[165px]">
                {p.color && <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: p.color }} />}
                <span className="text-stone-600 dark:text-stone-300 truncate">{displayName}</span>
              </span>
              <span className="tabular-nums font-medium shrink-0">
                {valueFormatter ? valueFormatter(numVal, rawKey) : String(p.value ?? '')}
              </span>
            </div>
          )
        })}
      </div>
      {footer && <div className="mt-1.5 pt-1 border-t border-stone-100 dark:border-stone-800 text-[11px] text-stone-500 dark:text-stone-400">{footer}</div>}
    </div>
  )
}

export function percentile(values: number[], p: number): number {
  if (!values.length) return 0
  const sorted = [...values].sort((a, b) => a - b)
  const idx = (sorted.length - 1) * p
  const lo = Math.floor(idx)
  const hi = Math.ceil(idx)
  if (lo === hi) return sorted[lo]
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (idx - lo)
}
