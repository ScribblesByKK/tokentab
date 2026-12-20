import { useEffect, useMemo, useRef, useState } from 'react'
import { Calendar, ChevronDown, ChevronLeft, ChevronRight, SlidersHorizontal, X } from 'lucide-react'
import type { DatePreset, DateRange, MetricMode, VendorMeta } from '../types'
import {
  PRESET_OPTIONS,
  QUICK_PRESETS,
  addDays,
  daysBetweenInclusive,
  formatRangeDisplay,
  shiftMonth,
  toIsoDate,
} from '../utils/date'

const MONTH_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

interface FilterBarProps {
  preset: DatePreset
  onPresetChange: (p: DatePreset) => void
  selectedMonth: string
  onMonthChange: (ym: string) => void
  availableMonths: string[]
  customStart: string
  customEnd: string
  onCustomRangeChange: (start: string, end: string) => void
  range: DateRange
  rangeDays: number
  maxDataDate: string
  vendors: VendorMeta[]
  selectedVendors: string[]
  onToggleVendor: (vid: string) => void
  onSelectAllVendors: () => void
  machines: string[]
  selectedMachine: string
  onMachineChange: (m: string) => void
  projects: string[]
  selectedProject: string
  onProjectChange: (p: string) => void
  models: string[]
  selectedModel: string
  onModelChange: (m: string) => void
  metric: MetricMode
  onMetricChange: (m: MetricMode) => void
  onResetFilters: () => void
}

export function FilterBar({
  preset,
  onPresetChange,
  selectedMonth,
  onMonthChange,
  availableMonths,
  customStart,
  customEnd,
  onCustomRangeChange,
  range,
  rangeDays,
  maxDataDate,
  vendors,
  selectedVendors,
  onToggleVendor,
  onSelectAllVendors,
  machines,
  selectedMachine,
  onMachineChange,
  projects,
  selectedProject,
  onProjectChange,
  models,
  selectedModel,
  onModelChange,
  metric,
  onMetricChange,
  onResetFilters,
}: FilterBarProps) {
  const [dateOpen, setDateOpen] = useState(false)
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [pickerYear, setPickerYear] = useState(() => Number(selectedMonth.slice(0, 4)) || new Date().getFullYear())
  const [draftStart, setDraftStart] = useState(customStart || range.start)
  const [draftEnd, setDraftEnd] = useState(customEnd || range.end)

  const dateRef = useRef<HTMLDivElement>(null)
  const filterRef = useRef<HTMLDivElement>(null)

  const monthSet = useMemo(() => new Set(availableMonths), [availableMonths])
  const detectedVendors = vendors.filter(v => v.detected)
  const maxYm = (maxDataDate || toIsoDate(new Date())).slice(0, 7)

  useEffect(() => {
    if (dateOpen) {
      setPickerYear(Number(selectedMonth.slice(0, 4)) || new Date().getFullYear())
      setDraftStart(preset === 'custom' ? customStart : range.start)
      setDraftEnd(preset === 'custom' ? customEnd : range.end)
    }
  }, [dateOpen, selectedMonth, preset, customStart, customEnd, range.start, range.end])

  useEffect(() => {
    if (!dateOpen && !filtersOpen) return
    const onDoc = (e: MouseEvent) => {
      if (dateOpen && dateRef.current && !dateRef.current.contains(e.target as Node)) setDateOpen(false)
      if (filtersOpen && filterRef.current && !filterRef.current.contains(e.target as Node)) setFiltersOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setDateOpen(false)
        setFiltersOpen(false)
      }
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [dateOpen, filtersOpen])

  const canStepForward =
    preset === 'month' ? selectedMonth < maxYm : preset === 'all' ? false : range.end < (maxDataDate || toIsoDate(new Date()))

  const stepPeriod = (dir: -1 | 1) => {
    if (dir === 1 && !canStepForward) return
    if (preset === 'month' || preset === 'mtd') {
      const next = shiftMonth(preset === 'month' ? selectedMonth : maxYm, dir)
      if (dir === 1 && next > maxYm) return
      onMonthChange(next)
      return
    }
    if (preset === 'all') return
    const span = daysBetweenInclusive(range.start, range.end)
    const nextStart = addDays(range.start, dir * span)
    const nextEnd = addDays(range.end, dir * span)
    onCustomRangeChange(nextStart, nextEnd)
  }

  const activeDimCount =
    (selectedMachine ? 1 : 0) + (selectedProject ? 1 : 0) + (selectedModel ? 1 : 0)

  const activeChips: { key: string; label: string; onClear: () => void }[] = []
  if (selectedVendors.length > 0) {
    selectedVendors.forEach(vid => {
      const vm = vendors.find(v => v.id === vid)
      activeChips.push({
        key: `v-${vid}`,
        label: vm?.label ?? vid,
        onClear: () => onToggleVendor(vid),
      })
    })
  }
  if (selectedMachine) {
    activeChips.push({ key: 'm', label: `Host: ${selectedMachine}`, onClear: () => onMachineChange('') })
  }
  if (selectedProject) {
    activeChips.push({ key: 'p', label: `Project: ${selectedProject}`, onClear: () => onProjectChange('') })
  }
  if (selectedModel) {
    activeChips.push({ key: 'mod', label: `Model: ${selectedModel}`, onClear: () => onModelChange('') })
  }

  return (
    <section className="flex flex-col gap-2">
      <div className="card px-2.5 py-2 flex flex-wrap items-center justify-between gap-2">
        {/* Left: Quick segmented presets + Unified Date Popover */}
        <div className="flex items-center gap-2 flex-wrap">
          <div
            role="group"
            aria-label="Quick date presets"
            className="inline-flex items-center p-0.5 rounded-lg bg-stone-100 dark:bg-stone-900 border border-stone-200/80 dark:border-stone-800"
          >
            {QUICK_PRESETS.map(opt => {
              const active = preset === opt.id
              return (
                <button
                  key={opt.id}
                  onClick={() => onPresetChange(opt.id)}
                  className={`px-2.5 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                    active
                      ? 'bg-white dark:bg-stone-800 text-stone-900 dark:text-white shadow-xs'
                      : 'text-stone-500 dark:text-stone-400 hover:text-stone-800 dark:hover:text-stone-200'
                  }`}
                >
                  {opt.label}
                </button>
              )
            })}
          </div>

          {/* Unified Date Range & Month Picker Popover */}
          <div className="relative flex items-center" ref={dateRef}>
            <div className="inline-flex items-center rounded-lg border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 overflow-hidden">
              <button
                onClick={() => stepPeriod(-1)}
                disabled={preset === 'all'}
                title="Previous period ( [ )"
                aria-label="Previous period"
                className="px-1.5 py-1.5 text-stone-500 hover:text-stone-900 dark:hover:text-white hover:bg-stone-50 dark:hover:bg-stone-800 disabled:opacity-30 cursor-pointer"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={() => {
                  setDateOpen(o => !o)
                  setFiltersOpen(false)
                }}
                aria-expanded={dateOpen}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium text-stone-800 dark:text-stone-100 hover:bg-stone-50 dark:hover:bg-stone-800 border-x border-stone-100 dark:border-stone-800 cursor-pointer tabular-nums"
              >
                <Calendar className="w-3.5 h-3.5 text-amber-500 shrink-0" />
                <span>{formatRangeDisplay(range)}</span>
                <span className="text-[10px] text-stone-400 font-normal hidden sm:inline">({rangeDays}d)</span>
                <ChevronDown className={`w-3.5 h-3.5 text-stone-400 transition-transform ${dateOpen ? 'rotate-180' : ''}`} />
              </button>
              <button
                onClick={() => stepPeriod(1)}
                disabled={!canStepForward}
                title="Next period ( ] )"
                aria-label="Next period"
                className="px-1.5 py-1.5 text-stone-500 hover:text-stone-900 dark:hover:text-white hover:bg-stone-50 dark:hover:bg-stone-800 disabled:opacity-30 cursor-pointer"
              >
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>

            {dateOpen && (
              <div className="absolute left-0 top-full mt-2 w-[340px] sm:w-[490px] rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 shadow-2xl z-50 overflow-hidden">
                <div className="grid grid-cols-1 sm:grid-cols-[155px_1fr]">
                  {/* Left: Full Preset List */}
                  <div className="p-2 border-b sm:border-b-0 sm:border-r border-stone-100 dark:border-stone-800 bg-stone-50/60 dark:bg-stone-950/40 flex sm:flex-col gap-0.5 overflow-x-auto subtle-scroll">
                    {PRESET_OPTIONS.map(opt => {
                      const active = preset === opt.id
                      return (
                        <button
                          key={opt.id}
                          onClick={() => {
                            onPresetChange(opt.id)
                            setDateOpen(false)
                          }}
                          className={`px-2.5 py-1.5 rounded-lg text-xs text-left whitespace-nowrap transition cursor-pointer ${
                            active
                              ? 'bg-stone-900 text-white dark:bg-stone-100 dark:text-stone-900 font-medium'
                              : 'text-stone-600 dark:text-stone-300 hover:bg-stone-200/60 dark:hover:bg-stone-800'
                          }`}
                        >
                          {opt.label}
                        </button>
                      )
                    })}
                  </div>

                  {/* Right: Month Grid + Custom Range */}
                  <div className="p-3.5 flex flex-col gap-3">
                    <div>
                      <div className="flex items-center justify-between mb-2">
                        <span className="text-[11px] font-semibold uppercase tracking-wider text-stone-400">
                          Month Picker
                        </span>
                        <div className="inline-flex items-center gap-1">
                          <button
                            onClick={() => setPickerYear(y => y - 1)}
                            className="p-1 rounded hover:bg-stone-100 dark:hover:bg-stone-800 text-stone-500 cursor-pointer"
                            aria-label="Previous year"
                          >
                            <ChevronLeft className="w-3.5 h-3.5" />
                          </button>
                          <span className="text-xs font-semibold tabular-nums w-11 text-center">{pickerYear}</span>
                          <button
                            onClick={() => setPickerYear(y => y + 1)}
                            disabled={pickerYear >= Number(maxYm.slice(0, 4))}
                            className="p-1 rounded hover:bg-stone-100 dark:hover:bg-stone-800 text-stone-500 disabled:opacity-30 cursor-pointer"
                            aria-label="Next year"
                          >
                            <ChevronRight className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                      <div className="grid grid-cols-4 gap-1.5">
                        {MONTH_SHORT.map((label, idx) => {
                          const ym = `${pickerYear}-${String(idx + 1).padStart(2, '0')}`
                          const hasData = monthSet.has(ym)
                          const isSelected = preset === 'month' && selectedMonth === ym
                          const isFuture = ym > maxYm
                          return (
                            <button
                              key={ym}
                              disabled={isFuture}
                              onClick={() => {
                                onMonthChange(ym)
                                setDateOpen(false)
                              }}
                              className={`relative py-1.5 rounded-lg text-xs font-medium transition cursor-pointer disabled:opacity-25 disabled:cursor-not-allowed ${
                                isSelected
                                  ? 'bg-amber-500 text-stone-950 font-semibold'
                                  : hasData
                                    ? 'bg-stone-100 dark:bg-stone-800 text-stone-900 dark:text-stone-100 hover:bg-amber-100 dark:hover:bg-amber-900/40'
                                    : 'text-stone-400 dark:text-stone-500 hover:bg-stone-50 dark:hover:bg-stone-800/40'
                              }`}
                            >
                              {label}
                              {hasData && !isSelected && (
                                <span className="absolute bottom-0.5 left-1/2 -translate-x-1/2 w-1 h-1 rounded-full bg-amber-500" />
                              )}
                            </button>
                          )
                        })}
                      </div>
                    </div>

                    <div className="pt-3 border-t border-stone-100 dark:border-stone-800">
                      <span className="text-[11px] font-semibold uppercase tracking-wider text-stone-400 block mb-2">
                        Custom Range
                      </span>
                      <div className="flex items-center gap-2">
                        <input
                          type="date"
                          aria-label="Custom start date"
                          value={draftStart}
                          onChange={e => setDraftStart(e.target.value)}
                          className="flex-1 min-w-0 px-2 py-1.5 rounded-lg border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-950 text-xs tabular-nums outline-none focus:border-amber-500"
                        />
                        <span className="text-stone-400 text-xs">to</span>
                        <input
                          type="date"
                          aria-label="Custom end date"
                          value={draftEnd}
                          onChange={e => setDraftEnd(e.target.value)}
                          className="flex-1 min-w-0 px-2 py-1.5 rounded-lg border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-950 text-xs tabular-nums outline-none focus:border-amber-500"
                        />
                      </div>
                      <div className="flex items-center justify-end gap-2 mt-2.5">
                        <button
                          onClick={() => setDateOpen(false)}
                          className="px-2.5 py-1 rounded-lg text-xs text-stone-500 hover:bg-stone-100 dark:hover:bg-stone-800 cursor-pointer"
                        >
                          Cancel
                        </button>
                        <button
                          disabled={!draftStart || !draftEnd}
                          onClick={() => {
                            onCustomRangeChange(draftStart, draftEnd)
                            setDateOpen(false)
                          }}
                          className="px-3 py-1 rounded-lg bg-stone-900 dark:bg-amber-500 text-white dark:text-stone-950 text-xs font-medium disabled:opacity-40 cursor-pointer"
                        >
                          Apply range
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Right: Compact Vendor Dots + Filters Popover + Metric Toggle */}
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1 max-w-full overflow-x-auto subtle-scroll -mx-0.5 px-0.5" role="group" aria-label="Vendor filter">
            <button
              onClick={onSelectAllVendors}
              aria-pressed={selectedVendors.length === 0}
              className={`shrink-0 min-h-8 px-2.5 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                selectedVendors.length === 0
                  ? 'bg-stone-900 text-white dark:bg-stone-100 dark:text-stone-900'
                  : 'text-stone-600 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800'
              }`}
            >
              All
            </button>
            {detectedVendors.map(v => {
              const active = selectedVendors.includes(v.id)
              return (
                <button
                  key={v.id}
                  onClick={() => onToggleVendor(v.id)}
                  aria-pressed={active}
                  className={`shrink-0 whitespace-nowrap min-h-8 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-medium border transition cursor-pointer ${
                    active
                      ? 'border-stone-900 dark:border-stone-200 bg-stone-100 dark:bg-stone-800 text-stone-900 dark:text-white'
                      : 'border-transparent text-stone-600 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800'
                  }`}
                >
                  <span className="w-2 h-2 rounded-full" style={{ backgroundColor: v.color }} aria-hidden="true" />
                  <span>{v.label}</span>
                </button>
              )
            })}
          </div>

          {/* Filters Popover (Machine / Project / Model) */}
          <div className="relative" ref={filterRef}>
            <button
              onClick={() => {
                setFiltersOpen(o => !o)
                setDateOpen(false)
              }}
              aria-expanded={filtersOpen}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition cursor-pointer ${
                activeDimCount > 0
                  ? 'border-amber-500 bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-300'
                  : 'border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 text-stone-700 dark:text-stone-200 hover:bg-stone-50 dark:hover:bg-stone-800'
              }`}
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
              Filters
              {activeDimCount > 0 && (
                <span className="px-1.5 py-0.2 rounded-full text-[10px] font-bold bg-amber-500 text-white leading-tight">
                  {activeDimCount}
                </span>
              )}
            </button>

            {filtersOpen && (
              <div className="absolute right-0 top-full mt-2 w-72 rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 shadow-2xl p-3.5 z-50 space-y-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-semibold">Filter dimensions</span>
                  {activeDimCount > 0 && (
                    <button
                      onClick={() => {
                        onMachineChange('')
                        onProjectChange('')
                        onModelChange('')
                      }}
                      className="text-[11px] text-amber-700 dark:text-amber-400 hover:underline cursor-pointer"
                    >
                      Clear
                    </button>
                  )}
                </div>

                <label className="flex flex-col gap-1">
                  <span className="text-[11px] text-stone-500">Machine</span>
                  <select
                    value={selectedMachine}
                    onChange={e => onMachineChange(e.target.value)}
                    className="px-2 py-1.5 rounded-lg border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-950 outline-none"
                  >
                    <option value="">All machines</option>
                    {machines.map(m => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                  </select>
                </label>

                <label className="flex flex-col gap-1">
                  <span className="text-[11px] text-stone-500">Project / Repo</span>
                  <select
                    value={selectedProject}
                    onChange={e => onProjectChange(e.target.value)}
                    className="px-2 py-1.5 rounded-lg border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-950 outline-none"
                  >
                    <option value="">All projects</option>
                    {projects.map(p => (
                      <option key={p} value={p}>{p}</option>
                    ))}
                  </select>
                </label>

                <label className="flex flex-col gap-1">
                  <span className="text-[11px] text-stone-500">Model</span>
                  <select
                    value={selectedModel}
                    onChange={e => onModelChange(e.target.value)}
                    className="px-2 py-1.5 rounded-lg border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-950 outline-none"
                  >
                    <option value="">All models</option>
                    {models.map(m => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                  </select>
                </label>
              </div>
            )}
          </div>

          <div className="inline-flex p-0.5 rounded-lg bg-stone-100 dark:bg-stone-900 border border-stone-200/80 dark:border-stone-800 text-xs">
            <button
              onClick={() => onMetricChange('cost')}
              className={`px-2 py-1 rounded-md font-medium cursor-pointer transition ${
                metric === 'cost'
                  ? 'bg-white dark:bg-stone-800 text-stone-900 dark:text-white shadow-xs'
                  : 'text-stone-500 dark:text-stone-400'
              }`}
            >
              $
            </button>
            <button
              onClick={() => onMetricChange('tokens')}
              className={`px-2 py-1 rounded-md font-medium cursor-pointer transition ${
                metric === 'tokens'
                  ? 'bg-white dark:bg-stone-800 text-stone-900 dark:text-white shadow-xs'
                  : 'text-stone-500 dark:text-stone-400'
              }`}
            >
              Tok
            </button>
          </div>
        </div>
      </div>

      {/* Active filter chips ONLY appear when filters are applied */}
      {activeChips.length > 0 && (
        <div className="flex items-center gap-1.5 flex-wrap px-1 text-[11px]">
          <span className="text-stone-400">Filtered by:</span>
          {activeChips.map(chip => (
            <button
              key={chip.key}
              onClick={chip.onClear}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/70 text-amber-800 dark:text-amber-200 hover:bg-amber-100 dark:hover:bg-amber-900/50 cursor-pointer"
            >
              {chip.label}
              <X className="w-3 h-3" />
            </button>
          ))}
          <button
            onClick={onResetFilters}
            className="text-stone-500 hover:text-stone-900 dark:hover:text-white underline-offset-2 hover:underline ml-1 cursor-pointer"
          >
            Clear all
          </button>
        </div>
      )}
    </section>
  )
}
