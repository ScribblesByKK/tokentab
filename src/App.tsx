import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, BarChart3, Flame, Layers, TrendingUp } from 'lucide-react'
import type { DatePreset, LiveSync, MetricMode, SpendPayload, TabId, UserOverrides } from './types'
import {
  addDays,
  daysBetweenInclusive,
  daysInMonth,
  previousRange,
  resolveDateRange,
  shiftMonth,
  toIsoDate,
} from './utils/date'
import { downloadText } from './utils/format'
import {
  applyOverrides,
  clearOverrides,
  deleteServerOverrides,
  fetchServerOverrides,
  hasOverrides,
  loadOverrides,
  saveOverrides,
  saveServerOverrides,
} from './utils/pricing'
import { Header } from './components/Header'
import { FilterBar } from './components/FilterBar'
import { KpiGrid } from './components/KpiGrid'
import { TimeSeriesPanel } from './components/TimeSeriesPanel'
import { OutcomesPanel } from './components/OutcomesPanel'
import { ActivityPanel } from './components/ActivityPanel'
import { TokensPanel } from './components/TokensPanel'
import { BreakdownPanel } from './components/BreakdownPanel'
import { SettingsDrawer } from './components/SettingsDrawer'
import { SetupModal } from './components/SetupModal'
import { DEMO } from './demo/flag'
import { ThemeProvider } from './theme/ThemeContext'
import { vendorColors, type ThemeName } from './theme/palette'
import { readPalette, readThemePref, resolveDark, type PaletteChoice, type ThemePref } from './utils/storage'

const TABS: { id: TabId; label: string; short?: string; icon: typeof BarChart3 }[] = [
  { id: 'overview', label: 'Overview', icon: BarChart3 },
  { id: 'projections', label: 'Outcomes & Plans', short: 'Outcomes', icon: TrendingUp },
  { id: 'activity', label: 'Activity & Tokens', short: 'Activity', icon: Flame },
  { id: 'breakdowns', label: 'Breakdowns & Sessions', short: 'Breakdowns', icon: Layers },
]

function readInitialUrl() {
  const p = new URLSearchParams(window.location.search)
  const today = toIsoDate(new Date())
  const currentYm = today.slice(0, 7)
  let savedPrefs: Record<string, string> = {}
  try {
    savedPrefs = JSON.parse(localStorage.getItem('tokentab_prefs_v1') || '{}')
  } catch {
    savedPrefs = {}
  }
  const validTabs = ['overview', 'projections', 'activity', 'breakdowns']
  const validPresets = ['today', 'yesterday', '7d', '30d', 'mtd', '3m', '6m', 'this_year', 'prev_year', 'all', 'month', 'custom']
  const rawTab = p.get('tab') ?? savedPrefs.tab ?? 'overview'
  const rawPreset = p.get('preset') ?? savedPrefs.preset ?? '30d'
  const rawMetric = p.get('metric') ?? savedPrefs.metric ?? 'cost'
  return {
    tab: (validTabs.includes(rawTab) ? rawTab : 'overview') as TabId,
    preset: (validPresets.includes(rawPreset) ? rawPreset : '30d') as DatePreset,
    month: p.get('month') || (rawPreset === 'month' ? savedPrefs.month : '') || currentYm,
    start: p.get('start') || '',
    end: p.get('end') || '',
    vendors: p.get('vendor') ? p.get('vendor')!.split(',').filter(Boolean) : [],
    machine: p.get('machine') || '',
    project: p.get('project') || '',
    model: p.get('model') || '',
    metric: (rawMetric === 'tokens' ? 'tokens' : 'cost') as MetricMode,
  }
}

export default function App() {
  const init = useMemo(() => readInitialUrl(), [])
  const [payload, setPayload] = useState<SpendPayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [offline, setOffline] = useState(false) // showing the copy the service worker saved, not the server's data

  // Theme: light, dark or follow the device. ?theme= and ?palette= force a choice for links and screenshots.
  const [themePref, setThemePref] = useState<ThemePref>(() => readThemePref(localStorage, new URLSearchParams(window.location.search).get('theme')))
  const [paletteMode, setPaletteMode] = useState<PaletteChoice>(() => readPalette(localStorage, new URLSearchParams(window.location.search).get('palette')))
  const [systemDark, setSystemDark] = useState<boolean>(() => window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false)
  const dark = resolveDark(themePref, systemDark)
  const theme: ThemeName = dark ? 'dark' : 'light'
  useEffect(() => {
    const mq = window.matchMedia?.('(prefers-color-scheme: dark)')
    if (!mq) return
    const on = (e: MediaQueryListEvent) => setSystemDark(e.matches)
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [])

  const [overrides, setOverrides] = useState<UserOverrides>(() => loadOverrides())
  const saveTimerRef = useRef<number | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [setupOpen, setSetupOpen] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [refreshNote, setRefreshNote] = useState('')
  const [live, setLive] = useState<LiveSync | null>(null)

  const today = toIsoDate(new Date())
  const currentYm = today.slice(0, 7)

  const [tab, setTab] = useState<TabId>(init.tab)
  const [preset, setPreset] = useState<DatePreset>(init.preset)
  const [selectedMonth, setSelectedMonth] = useState<string>(init.month)
  const [customStart, setCustomStart] = useState<string>(init.start)
  const [customEnd, setCustomEnd] = useState<string>(init.end)
  const [selectedVendors, setSelectedVendors] = useState<string[]>(init.vendors)
  const [selectedMachine, setSelectedMachine] = useState<string>(init.machine)
  const [selectedProject, setSelectedProject] = useState<string>(init.project)
  const [selectedModel, setSelectedModel] = useState<string>(init.model)
  const [metric, setMetric] = useState<MetricMode>(init.metric)

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', dark ? '#0d0c0b' : '#fafaf9')
  }, [dark])
  useEffect(() => {
    try {
      localStorage.setItem('tokentab_theme', themePref)
      localStorage.setItem('tokentab_palette', paletteMode)
    } catch {
      // storage unavailable: the choice lasts for this visit
    }
  }, [themePref, paletteMode])

  // Persist core segment selections + sync into URL query string for bookmarking/sharing
  useEffect(() => {
    try {
      localStorage.setItem(
        'tokentab_prefs_v1',
        JSON.stringify({ tab, preset, month: selectedMonth, metric }),
      )
    } catch {
      // ignore storage errors
    }
    const p = new URLSearchParams()
    if (tab !== 'overview') p.set('tab', tab)
    if (preset !== '30d') p.set('preset', preset)
    if (preset === 'month') p.set('month', selectedMonth)
    if (preset === 'custom') {
      if (customStart) p.set('start', customStart)
      if (customEnd) p.set('end', customEnd)
    }
    if (selectedVendors.length > 0) p.set('vendor', selectedVendors.join(','))
    if (selectedMachine) p.set('machine', selectedMachine)
    if (selectedProject) p.set('project', selectedProject)
    if (selectedModel) p.set('model', selectedModel)
    if (metric !== 'cost') p.set('metric', metric)
    const qs = p.toString()
    const nextUrl = `${window.location.pathname}${qs ? '?' + qs : ''}`
    if (nextUrl !== `${window.location.pathname}${window.location.search}`) {
      window.history.replaceState(null, '', nextUrl)
    }
  }, [tab, preset, selectedMonth, customStart, customEnd, selectedVendors, selectedMachine, selectedProject, selectedModel, metric])

  const fetchData = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError(null)
    try {
      if (__DEMO__) {   // a literal after bundling, so the production build drops the generator
        const { generateDemoPayload } = await import('./demo/generate')
        setPayload(generateDemoPayload())
        return
      }
      const res = await fetch(`./data.json?t=${Date.now()}`, { cache: 'no-store' })
      if (!res.ok) throw new Error(`HTTP ${res.status} loading data.json`)
      const json: SpendPayload = await res.json()
      setPayload(json)
      setOffline(res.headers.has('X-Tokentab-Cached'))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      if (!silent) setLoading(false)
    }
  }, [])

  // Look for the server again when the network returns or the app is brought back to the front.
  useEffect(() => {
    if (!offline) return
    const retry = () => {
      if (document.visibilityState === 'visible') void fetchData(true)
    }
    window.addEventListener('online', retry)
    document.addEventListener('visibilitychange', retry)
    return () => {
      window.removeEventListener('online', retry)
      document.removeEventListener('visibilitychange', retry)
    }
  }, [offline, fetchData])

  const pollSyncUntilDone = useCallback(async () => {
    for (let i = 0; i < 180; i++) {
      await new Promise(r => setTimeout(r, 1200))
      const stRes = await fetch('./api/status', { cache: 'no-store' })
      if (!stRes.ok) break
      const st = await stRes.json()
      setLive({ running: !!st.running, machines: st.machines ?? [], steps: st.steps ?? {} })
      if (st.running) {
        const secs = st.lastStarted
          ? Math.max(0, Math.floor((Date.now() - new Date(st.lastStarted).getTime()) / 1000))
          : 0
        const msg = st.progress ? st.progress.replace(/\.\.\.$/, '') : 'Syncing'
        setRefreshNote(`${msg} (${secs}s)`)
        continue
      }
      await fetchData(true)
      if (st.lastExitCode === 0) {
        setRefreshNote(st.lastSummary || 'Sync complete')
      } else {
        setRefreshNote(`Sync failed (${st.lastExitCode}): ${st.lastError || 'check logs'}`)
      }
      return
    }
    setRefreshNote('Sync still running in background — reload shortly.')
  }, [fetchData])

  const triggerSync = useCallback(async () => {
    if (refreshing) return
    if (DEMO) {
      const { runDemoSync } = await import('./demo/simulateSync')
      setRefreshing(true)
      try {
        await runDemoSync(next => setLive(next), note => setRefreshNote(note))
        await fetchData(true)
        setRefreshNote('Demo sync finished. In your own install this pulls from every machine')
      } finally {
        setRefreshing(false)
      }
      return
    }
    setRefreshing(true)
    setRefreshNote('Starting sync…')
    try {
      const startRes = await fetch('./api/refresh', { method: 'POST' })
      if (startRes.status === 404 || startRes.status === 405) {
        await fetchData(true)
        setRefreshNote('Reloaded data.json')
        return
      }
      if (!startRes.ok && startRes.status !== 409) {
        throw new Error(`HTTP ${startRes.status}`)
      }
      await pollSyncUntilDone()
    } catch (e) {
      setRefreshNote(`Sync error: ${e instanceof Error ? e.message : String(e)}`)
      await fetchData(true)
    } finally {
      setRefreshing(false)
    }
  }, [refreshing, fetchData, pollSyncUntilDone])

  // Demo only: ?sync=1 starts the pretend sync on load, so the machine flyout can be linked to or captured mid-way.
  // (Read on first render: the effect that mirrors filters into the URL rewrites the query string and drops unknown keys.)
  const autoSync = useRef(__DEMO__ && new URLSearchParams(window.location.search).has('sync'))
  useEffect(() => {
    if (!autoSync.current || !payload) return
    autoSync.current = false
    void triggerSync()
  }, [payload, triggerSync])

  // Resume live progress indicator if page is reloaded mid-sync
  useEffect(() => {
    fetchData()
    if (DEMO) return
    fetch('./api/status', { cache: 'no-store' })
      .then(r => (r.ok ? r.json() : null))
      .then(st => {
        if (st?.running) {
          setLive({ running: true, machines: st.machines ?? [], steps: st.steps ?? {} })
          setRefreshing(true)
          setRefreshNote(st.progress || 'Syncing…')
          pollSyncUntilDone().finally(() => setRefreshing(false))
        }
      })
      .catch(() => {})
  }, [fetchData, pollSyncUntilDone])

  // Sync overrides with server (migrating existing localStorage overrides once if server has none)
  useEffect(() => {
    if (DEMO) return
    let cancelled = false
    fetchServerOverrides().then(serverOv => {
      if (cancelled || !serverOv) return
      if (hasOverrides(serverOv)) {
        setOverrides(serverOv)
        saveOverrides(serverOv)
      } else {
        const localOv = loadOverrides()
        if (hasOverrides(localOv)) {
          saveServerOverrides(localOv)
        }
      }
    })
    return () => {
      cancelled = true
    }
  }, [])

  const handleOverridesChange = (next: UserOverrides) => {
    setOverrides(next)
    saveOverrides(next)
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current)
    }
    if (DEMO) return
    saveTimerRef.current = window.setTimeout(() => {
      saveTimerRef.current = null
      saveServerOverrides(next)
    }, 300)
  }

  const handleResetOverrides = () => {
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current)
      saveTimerRef.current = null
    }
    clearOverrides()
    if (!DEMO) deleteServerOverrides()
    setOverrides({ vendorOverrides: {}, modelRates: {} })
  }

  const derivedRaw = useMemo(() => {
    if (!payload) return null
    return applyOverrides(payload, overrides)
  }, [payload, overrides])

  // Every vendor is drawn in a colour that reads on the current surface; the distinct-colours palette replaces them outright.
  const derived = useMemo(() => {
    if (!derivedRaw) return null
    const colors = vendorColors(derivedRaw.vendors, theme, paletteMode)
    const vendors = derivedRaw.vendors.map(v => ({ ...v, color: colors.get(v.id) ?? v.color }))
    return { ...derivedRaw, vendors, vendorMap: new Map(vendors.map(v => [v.id, v])) }
  }, [derivedRaw, theme, paletteMode])

  const { minDate, maxDate, availableMonths, allProjects, allModels } = useMemo(() => {
    if (!derived || derived.daily.length === 0) {
      return {
        minDate: today,
        maxDate: today,
        availableMonths: [currentYm],
        allProjects: [] as string[],
        allModels: [] as string[],
      }
    }
    let minD = derived.daily[0].date
    let maxD = derived.daily[0].date
    const months = new Set<string>()
    const projs = new Set<string>()
    const mods = new Set<string>()
    for (const r of derived.daily) {
      if (r.date < minD) minD = r.date
      if (r.date > maxD) maxD = r.date
      months.add(r.date.slice(0, 7))
      projs.add(r.project)
      mods.add(r.model)
    }
    return {
      minDate: minD,
      maxDate: maxD,
      availableMonths: Array.from(months).sort(),
      allProjects: Array.from(projs).sort((a, b) => a.localeCompare(b)),
      allModels: Array.from(mods).sort((a, b) => a.localeCompare(b)),
    }
  }, [derived, today, currentYm])

  const range = useMemo(
    () => resolveDateRange(preset, selectedMonth, customStart, customEnd, minDate, maxDate),
    [preset, selectedMonth, customStart, customEnd, minDate, maxDate],
  )
  const prevRange = useMemo(() => previousRange(range), [range])
  const rangeDays = useMemo(() => daysBetweenInclusive(range.start, range.end), [range])

  // Keyboard shortcuts: [ / ] to step date period back/forward
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.metaKey || e.ctrlKey || e.altKey) return
      if (e.key === '[' || e.key === ']') {
        const dir = e.key === '[' ? -1 : 1
        const maxYm = (maxDate || today).slice(0, 7)
        if (preset === 'month' || preset === 'mtd') {
          const next = shiftMonth(preset === 'month' ? selectedMonth : maxYm, dir)
          if (dir === 1 && next > maxYm) return
          setSelectedMonth(next)
          setPreset('month')
        } else if (preset !== 'all') {
          if (dir === 1 && range.end >= (maxDate || today)) return
          const span = daysBetweenInclusive(range.start, range.end)
          setCustomStart(addDays(range.start, dir * span))
          setCustomEnd(addDays(range.end, dir * span))
          setPreset('custom')
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [preset, selectedMonth, range, maxDate, today])

  const matchesDims = useCallback(
    (item: { vendor: string; machine: string; project?: string; model?: string; models?: string[] }) => {
      if (selectedVendors.length > 0 && !selectedVendors.includes(item.vendor)) return false
      if (selectedMachine && item.machine !== selectedMachine) return false
      if (selectedProject && item.project && item.project !== selectedProject) return false
      if (selectedModel) {
        if (item.model && item.model !== selectedModel) return false
        if (item.models && !item.models.includes(selectedModel)) return false
      }
      return true
    },
    [selectedVendors, selectedMachine, selectedProject, selectedModel],
  )

  const filteredRows = useMemo(() => {
    if (!derived) return []
    return derived.daily.filter(r => r.date >= range.start && r.date <= range.end && matchesDims(r))
  }, [derived, range, matchesDims])

  const prevRows = useMemo(() => {
    if (!derived) return []
    return derived.daily.filter(r => r.date >= prevRange.start && r.date <= prevRange.end && matchesDims(r))
  }, [derived, prevRange, matchesDims])

  const dimFilteredAllRows = useMemo(() => {
    if (!derived) return []
    return derived.daily.filter(r => matchesDims(r))
  }, [derived, matchesDims])

  const filteredSessions = useMemo(() => {
    if (!derived) return []
    return derived.sessions.filter(s => {
      if (!matchesDims(s)) return false
      const d = (s.lastActivity || s.firstActivity || '').slice(0, 10)
      if (!d) return true
      return d >= range.start && d <= range.end
    })
  }, [derived, range, matchesDims])

  const filteredHourly = useMemo(() => {
    if (!derived) return []
    return derived.hourly.filter(h => {
      if (h.date < range.start || h.date > range.end) return false
      if (selectedVendors.length > 0 && !selectedVendors.includes(h.vendor)) return false
      if (selectedMachine && h.machine !== selectedMachine) return false
      if (selectedModel && h.model && h.model !== selectedModel) return false
      return true
    })
  }, [derived, range, selectedVendors, selectedMachine, selectedModel])

  const activeVendors = useMemo(() => {
    if (!derived) return []
    if (selectedVendors.length === 0) return derived.vendors
    return derived.vendors.filter(v => selectedVendors.includes(v.id))
  }, [derived, selectedVendors])

  const { currentMonthSpend, currentMonthProjected, lastMonthSpend, daysRemainingInMonth } = useMemo(() => {
    const dim = daysInMonth(currentYm)
    const elapsed = Math.min(new Date().getDate(), dim)
    const prevYm = shiftMonth(currentYm, -1)
    let mtd = 0
    let prev = 0
    for (const r of dimFilteredAllRows) {
      if (r.date.startsWith(currentYm)) mtd += r.cost
      else if (r.date.startsWith(prevYm)) prev += r.cost
    }
    const pace = elapsed > 0 ? mtd / elapsed : 0
    const remaining = Math.max(0, dim - elapsed)
    return {
      currentMonthSpend: mtd,
      currentMonthProjected: mtd + pace * remaining,
      lastMonthSpend: prev,
      daysRemainingInMonth: remaining,
    }
  }, [dimFilteredAllRows, currentYm])

  const handleToggleVendor = (vid: string) => {
    setSelectedVendors(prev => (prev.includes(vid) ? prev.filter(x => x !== vid) : [...prev, vid]))
  }

  const handleExportCsv = () => {
    const header =
      'date,vendor,machine,project,model,cost_usd,input_tokens,output_tokens,cache_read_tokens,cache_write_tokens,total_tokens,unpriced'
    const lines = filteredRows.map(r =>
      [
        r.date,
        r.vendor,
        r.machine,
        `"${r.project.replace(/"/g, '""')}"`,
        `"${r.model.replace(/"/g, '""')}"`,
        r.cost.toFixed(6),
        r.inputTokens,
        r.outputTokens,
        r.cacheReadTokens,
        r.cacheWriteTokens,
        r.totalTokens,
        r.unpriced,
      ].join(','),
    )
    downloadText(`tokentab-${range.start}-to-${range.end}.csv`, [header, ...lines].join('\n'), 'text/csv')
  }

  if (loading && !payload) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm text-stone-500">
        Loading spending analytics…
      </div>
    )
  }

  if (error || !payload || !derived || derived.daily.length === 0) {
    const isEmpty = !error && payload && derived && derived.daily.length === 0
    return (
      <div className="min-h-screen flex flex-col items-center justify-center p-6">
        <div className="card max-w-md w-full p-6 text-center space-y-4">
          <div className="w-10 h-10 mx-auto rounded-xl bg-gradient-to-br from-amber-500 to-orange-600 flex items-center justify-center text-white font-bold">
            $
          </div>
          <div>
            <h1 className="text-lg font-semibold">
              {isEmpty ? 'No usage data yet' : 'Welcome to Tokentab'}
            </h1>
            <p className="text-xs text-stone-500 dark:text-stone-400 mt-1">
              {error
                ? 'Run your first sync to pull local and SSH host logs into data.json, or open Setup to discover hosts.'
                : 'No agent logs matched yet. Open Setup to discover SSH hosts and check platform requirements.'}
            </p>
            {error && <p className="text-[11px] text-amber-700 dark:text-amber-400 mt-2 font-mono break-all">{error}</p>}
          </div>
          <div className="flex items-center justify-center gap-2 flex-wrap">
            <button
              onClick={triggerSync}
              disabled={refreshing}
              className="px-4 py-2 rounded-lg bg-stone-900 dark:bg-amber-500 text-white dark:text-stone-950 text-xs font-medium cursor-pointer disabled:opacity-60"
            >
              {refreshing ? 'Syncing…' : 'Run first sync'}
            </button>
            <button
              onClick={() => setSetupOpen(true)}
              className="px-4 py-2 rounded-lg border border-stone-200 dark:border-stone-700 text-xs font-medium hover:bg-stone-100 dark:hover:bg-stone-800 cursor-pointer"
            >
              Open Setup & Hosts
            </button>
          </div>
        </div>
        <SetupModal open={setupOpen} onClose={() => setSetupOpen(false)} onTriggerSync={triggerSync} refreshing={refreshing} />
      </div>
    )
  }

  const focusMonth = preset === 'month' ? selectedMonth : currentYm

  return (
    <ThemeProvider theme={theme} mode={paletteMode}>
    <div className="min-h-screen flex flex-col">
      <Header
        generated={payload.generated}
        timezone={payload.timezone}
        status={payload.status}
        warnings={payload.warnings ?? []}
        vendorMap={derived.vendorMap}
        dark={dark}
        themePref={themePref}
        onThemePref={setThemePref}
        paletteMode={paletteMode}
        onPaletteMode={setPaletteMode}
        onOpenSettings={() => setSettingsOpen(true)}
        onOpenSetup={() => setSetupOpen(true)}
        onExportCsv={handleExportCsv}
        onReload={triggerSync}
        refreshing={refreshing}
        refreshNote={refreshNote}
        unpricedCount={derived.unpricedModels.length}
        demo={DEMO}
        live={live}
      />

      {offline && (
        <div role="status" className="bg-amber-100 text-amber-950 dark:bg-amber-950 dark:text-amber-100 text-xs">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 py-2 flex items-center justify-between gap-3">
            <span>Offline: can’t reach Tokentab. Showing data saved {new Date(payload.generated).toLocaleString()}.</span>
            <button type="button" onClick={() => void fetchData(true)} className="shrink-0 min-h-8 px-2 font-semibold underline cursor-pointer">
              Retry
            </button>
          </div>
        </div>
      )}

      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-4 flex flex-col gap-4">
        <FilterBar
          preset={preset}
          onPresetChange={p => setPreset(p)}
          selectedMonth={selectedMonth}
          onMonthChange={ym => {
            setSelectedMonth(ym)
            setPreset('month')
          }}
          availableMonths={availableMonths}
          customStart={customStart}
          customEnd={customEnd}
          onCustomRangeChange={(s, e) => {
            setCustomStart(s)
            setCustomEnd(e)
            setPreset('custom')
          }}
          range={range}
          rangeDays={rangeDays}
          maxDataDate={maxDate}
          vendors={derived.vendors}
          selectedVendors={selectedVendors}
          onToggleVendor={handleToggleVendor}
          onSelectAllVendors={() => setSelectedVendors([])}
          machines={payload.machines}
          selectedMachine={selectedMachine}
          onMachineChange={setSelectedMachine}
          projects={allProjects}
          selectedProject={selectedProject}
          onProjectChange={setSelectedProject}
          models={allModels}
          selectedModel={selectedModel}
          onModelChange={setSelectedModel}
          metric={metric}
          onMetricChange={setMetric}
          onResetFilters={() => {
            setSelectedVendors([])
            setSelectedMachine('')
            setSelectedProject('')
            setSelectedModel('')
          }}
        />

        <KpiGrid
          rows={filteredRows}
          prevRows={prevRows}
          rangeStart={range.start}
          rangeEnd={range.end}
          activeVendors={activeVendors}
          rangeDays={rangeDays}
          currentMonthSpend={currentMonthSpend}
          currentMonthProjected={currentMonthProjected}
          lastMonthSpend={lastMonthSpend}
          daysRemainingInMonth={daysRemainingInMonth}
          onOpenSettings={() => setSettingsOpen(true)}
        />

        {/* Navigation tabs */}
        <nav role="tablist" aria-label="Dashboard sections" className="flex items-center gap-0.5 sm:gap-1 border-b border-stone-200 dark:border-stone-800 overflow-x-auto subtle-scroll">
          {TABS.map(t => {
            const Icon = t.icon
            const active = tab === t.id
            return (
              <button
                key={t.id}
                role="tab"
                aria-selected={active}
                onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1 sm:gap-1.5 px-2 sm:px-3.5 min-h-11 sm:min-h-9 text-xs font-medium border-b-2 whitespace-nowrap transition cursor-pointer ${
                  active
                    ? 'border-amber-500 text-stone-900 dark:text-white'
                    : 'border-transparent text-stone-600 dark:text-stone-300 hover:text-stone-900 dark:hover:text-white'
                }`}
              >
                <Icon className="w-3.5 h-3.5 hidden min-[400px]:block" aria-hidden="true" />
                <span className="sm:hidden">{t.short ?? t.label}</span>
                <span className="hidden sm:inline">{t.label}</span>
              </button>
            )
          })}
        </nav>

        {/* Focused Overview executive summary */}
        {tab === 'overview' && (
          <div className="flex flex-col gap-4">
            <TimeSeriesPanel
              rows={filteredRows}
              prevRows={prevRows}
              hourlyRows={filteredHourly}
              range={range}
              metric={metric}
              vendorMap={derived.vendorMap}
              dark={dark}
            />

            <OutcomesPanel
              allRows={dimFilteredAllRows}
              filteredRows={filteredRows}
              activeVendors={activeVendors}
              rangeDays={rangeDays}
              focusMonth={focusMonth}
              dark={dark}
              compact
            />

            <BreakdownPanel
              rows={filteredRows}
              sessions={filteredSessions}
              metric={metric}
              vendorMap={derived.vendorMap}
              projectOrigins={payload.projectOrigins}
              projectWorktrees={payload.projectWorktrees}
              onFilterVendor={v => setSelectedVendors(prev => (prev.length === 1 && prev[0] === v ? [] : [v]))}
              onFilterProject={p => setSelectedProject(cur => (cur === p ? '' : p))}
              onFilterModel={m => setSelectedModel(cur => (cur === m ? '' : m))}
              onFilterMachine={m => setSelectedMachine(cur => (cur === m ? '' : m))}
              dark={dark}
              compact
            />

            {/* Quick deep-dive jump cards */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
              <button
                onClick={() => setTab('projections')}
                className="card p-3.5 text-left hover:border-amber-400/70 transition flex items-center justify-between gap-2 cursor-pointer"
              >
                <div>
                  <div className="font-semibold">Plan Economics & ROI</div>
                  <div className="text-stone-500 dark:text-stone-400 mt-0.5">Billed vs. API-equivalent per vendor</div>
                </div>
                <ArrowRight className="w-4 h-4 text-stone-400 shrink-0" />
              </button>
              <button
                onClick={() => setTab('activity')}
                className="card p-3.5 text-left hover:border-amber-400/70 transition flex items-center justify-between gap-2 cursor-pointer"
              >
                <div>
                  <div className="font-semibold">Activity & Token Mix</div>
                  <div className="text-stone-500 dark:text-stone-400 mt-0.5">26-week heatmap, peak hours & cache savings</div>
                </div>
                <ArrowRight className="w-4 h-4 text-stone-400 shrink-0" />
              </button>
              <button
                onClick={() => setTab('breakdowns')}
                className="card p-3.5 text-left hover:border-amber-400/70 transition flex items-center justify-between gap-2 cursor-pointer"
              >
                <div>
                  <div className="font-semibold">Pareto & Top Sessions</div>
                  <div className="text-stone-500 dark:text-stone-400 mt-0.5">Models, hosts, branches & worktrees</div>
                </div>
                <ArrowRight className="w-4 h-4 text-stone-400 shrink-0" />
              </button>
            </div>
          </div>
        )}

        {tab === 'projections' && (
          <OutcomesPanel
            allRows={dimFilteredAllRows}
            filteredRows={filteredRows}
            activeVendors={activeVendors}
            rangeDays={rangeDays}
            focusMonth={focusMonth}
            dark={dark}
          />
        )}

        {tab === 'activity' && (
          <div className="flex flex-col gap-4">
            <ActivityPanel
              allRows={dimFilteredAllRows}
              hourlyRows={filteredHourly}
              metric={metric}
              dark={dark}
            />
            <TokensPanel
              rows={filteredRows}
              vendorMap={derived.vendorMap}
              unpricedModels={derived.unpricedModels}
              onOpenSettings={() => setSettingsOpen(true)}
              dark={dark}
            />
          </div>
        )}

        {tab === 'breakdowns' && (
          <BreakdownPanel
            rows={filteredRows}
            sessions={filteredSessions}
            metric={metric}
            vendorMap={derived.vendorMap}
            projectOrigins={payload.projectOrigins}
            projectWorktrees={payload.projectWorktrees}
            onFilterVendor={v => setSelectedVendors(prev => (prev.length === 1 && prev[0] === v ? [] : [v]))}
            onFilterProject={p => setSelectedProject(cur => (cur === p ? '' : p))}
            onFilterModel={m => setSelectedModel(cur => (cur === m ? '' : m))}
            onFilterMachine={m => setSelectedMachine(cur => (cur === m ? '' : m))}
            dark={dark}
          />
        )}
      </main>

      <footer className="max-w-7xl w-full mx-auto px-4 sm:px-6 py-4 text-[11px] text-stone-400 flex flex-wrap items-center justify-between gap-2 border-t border-stone-200/70 dark:border-stone-800/70 mt-6">
        <span>API-equivalent costs via ccusage & session logs · Use [ / ] to step dates</span>
        <span>{DEMO ? 'Demo data · generated in your browser' : 'Auto-syncs on your schedule · local and private'}</span>
      </footer>

      <SettingsDrawer
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        vendors={derived.vendors}
        unpricedModels={derived.unpricedModels}
        overrides={overrides}
        onChangeOverrides={handleOverridesChange}
        onReset={handleResetOverrides}
      />
      <SetupModal
        open={setupOpen}
        onClose={() => setSetupOpen(false)}
        onTriggerSync={triggerSync}
        refreshing={refreshing}
      />
    </div>
    </ThemeProvider>
  )
}
