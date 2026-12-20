import { useRef, useState } from 'react'
import { Download, Menu, Palette, Settings, Terminal, X } from 'lucide-react'
import type { LiveSync, MachineStatus, VendorMeta } from '../types'
import type { PaletteChoice, ThemePref } from '../utils/storage'
import { AppearanceControls } from './header/AppearanceControls'
import { DESKTOP, Popover, useMediaQuery } from './header/Popover'
import { SyncControl } from './header/SyncControl'

interface HeaderProps {
  generated: string
  timezone: string
  status: Record<string, MachineStatus>
  warnings?: string[]
  vendorMap: Map<string, VendorMeta>
  dark: boolean
  themePref: ThemePref
  onThemePref: (t: ThemePref) => void
  paletteMode: PaletteChoice
  onPaletteMode: (m: PaletteChoice) => void
  onOpenSettings: () => void
  onOpenSetup: () => void
  onExportCsv: () => void
  /** start a sync of every machine */
  onReload: () => void
  refreshing?: boolean
  refreshNote?: string
  unpricedCount: number
  demo?: boolean
  /** progress of the sync that is running, or the one that just finished */
  live?: LiveSync | null
}

// Read when the page loads: the app rewrites the address bar once data arrives, which is before this component first renders.
const DEEP_LINK = new URLSearchParams(window.location.search).get('open')

const ICON_BTN =
  'inline-flex items-center justify-center gap-1.5 h-9 min-w-9 px-2.5 rounded-lg border border-stone-300 dark:border-stone-700 bg-white dark:bg-stone-900 hover:bg-stone-100 dark:hover:bg-stone-800 text-xs font-medium text-stone-700 dark:text-stone-200 transition cursor-pointer'

export function Header(props: HeaderProps) {
  const {
    generated, timezone, status, warnings = [], vendorMap, dark, themePref, onThemePref, paletteMode, onPaletteMode,
    onOpenSettings, onOpenSetup, onExportCsv, onReload, refreshing = false, refreshNote = '', unpricedCount, demo = false, live = null,
  } = props
  const desktop = useMediaQuery(DESKTOP)
  // Demo only: ?open=menu or ?open=appearance opens that panel on load, so it can be linked to or captured.
  const deepLink = demo ? DEEP_LINK : null
  const [appearanceOpen, setAppearanceOpen] = useState(() => deepLink === 'appearance' && desktop)
  const [menuOpen, setMenuOpen] = useState(() => deepLink === 'menu' || (deepLink === 'appearance' && !desktop))
  const appearanceRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLButtonElement>(null)

  const appearance = (
    <AppearanceControls themePref={themePref} onThemePref={onThemePref} paletteMode={paletteMode} onPaletteMode={onPaletteMode} dark={dark} />
  )
  const plansBadge = unpricedCount > 0 && (
    <span className="px-1.5 rounded-full text-[10px] font-bold bg-amber-700 dark:bg-amber-400 text-white dark:text-stone-950 leading-4" aria-label={`${unpricedCount} unpriced`}>
      {unpricedCount}
    </span>
  )

  return (
    <header className="border-b border-stone-200 dark:border-stone-800 bg-white/90 dark:bg-stone-950/90 backdrop-blur sticky top-0 z-30">
      <div className="max-w-7xl mx-auto px-3 sm:px-6 h-14 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2.5 min-w-0">
          {/* In the public demo the logo leads back to the documentation (the demo is served from <docs>/demo/); in your own
              instance it returns to the dashboard's start. */}
          <a
            href={demo ? '../' : import.meta.env.BASE_URL}
            title={demo ? 'Back to the Tokentab documentation' : 'Tokentab'}
            className="flex items-center gap-2.5 min-w-0 rounded-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-600"
          >
            <img src={`${import.meta.env.BASE_URL}icons/tokentab.svg`} alt="" width={28} height={28} className="w-7 h-7 shrink-0" />
            <h1 className="text-[15px] font-semibold tracking-tight">Tokentab</h1>
          </a>
          {demo && (
            <span
              title="Everything on this page is invented. Install Tokentab to see your own spend."
              className="hidden lg:inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wide bg-amber-100 text-amber-900 dark:bg-amber-500/20 dark:text-amber-200"
            >
              Demo · invented data
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <SyncControl
            generated={generated}
            timezone={timezone}
            status={status}
            warnings={warnings}
            vendorMap={vendorMap}
            refreshing={refreshing}
            refreshNote={refreshNote}
            live={live}
            onSync={onReload}
          />

          {desktop ? (
            <>
              <button type="button" onClick={onExportCsv} title="Export the filtered rows as CSV" className={ICON_BTN}>
                <Download className="w-4 h-4" aria-hidden="true" />
                <span className="hidden lg:inline">CSV</span>
              </button>
              <button type="button" onClick={onOpenSetup} title="Add a machine and setup guide" className={ICON_BTN}>
                <Terminal className="w-4 h-4" aria-hidden="true" />
                <span className="hidden lg:inline">Setup</span>
              </button>
              <button
                type="button"
                onClick={onOpenSettings}
                title="Plans and pricing"
                className={`${ICON_BTN} ${unpricedCount > 0 ? 'border-amber-500 dark:border-amber-500/70 bg-amber-50 dark:bg-amber-950/30 text-amber-900 dark:text-amber-200' : ''}`}
              >
                <Settings className="w-4 h-4" aria-hidden="true" />
                <span>Plans</span>
                {plansBadge}
              </button>
              <button
                ref={appearanceRef}
                type="button"
                onClick={() => setAppearanceOpen(o => !o)}
                aria-haspopup="dialog"
                aria-expanded={appearanceOpen}
                title="Theme and chart colours"
                aria-label="Appearance: theme and chart colours"
                className={ICON_BTN}
              >
                <Palette className="w-4 h-4" aria-hidden="true" />
              </button>
              <Popover open={appearanceOpen} onClose={() => setAppearanceOpen(false)} anchorRef={appearanceRef} label="Appearance" width={320}>
                <div className="p-4">
                  <h2 className="text-sm font-semibold mb-3">Appearance</h2>
                  {appearance}
                </div>
              </Popover>
            </>
          ) : (
            <>
              <button
                ref={menuRef}
                type="button"
                onClick={() => setMenuOpen(o => !o)}
                aria-haspopup="dialog"
                aria-expanded={menuOpen}
                aria-label={unpricedCount > 0 ? `Menu, ${unpricedCount} models need a price` : 'Menu'}
                className={`${ICON_BTN} relative h-10 w-10`}
              >
                <Menu className="w-5 h-5" aria-hidden="true" />
                {unpricedCount > 0 && <span className="absolute -top-1 -right-1 w-3 h-3 rounded-full bg-amber-600 dark:bg-amber-400 ring-2 ring-white dark:ring-stone-950" aria-hidden="true" />}
              </button>
              <Popover open={menuOpen} onClose={() => setMenuOpen(false)} anchorRef={menuRef} label="Menu">
                <div className="p-3">
                  <div className="flex items-center justify-between mb-2">
                    <h2 className="text-sm font-semibold">Menu</h2>
                    <button type="button" onClick={() => setMenuOpen(false)} aria-label="Close" className="inline-flex items-center justify-center w-10 h-10 rounded-lg hover:bg-stone-100 dark:hover:bg-stone-800 cursor-pointer">
                      <X className="w-5 h-5" aria-hidden="true" />
                    </button>
                  </div>
                  <ul className="divide-y divide-stone-100 dark:divide-stone-800 mb-3">
                    {[
                      { icon: Settings, label: 'Plans and pricing', badge: plansBadge, run: onOpenSettings },
                      { icon: Download, label: 'Export CSV', badge: null, run: onExportCsv },
                      { icon: Terminal, label: 'Add a machine', badge: null, run: onOpenSetup },
                    ].map(item => (
                      <li key={item.label}>
                        <button
                          type="button"
                          onClick={() => { setMenuOpen(false); item.run() }}
                          className="w-full flex items-center gap-3 min-h-12 px-1 text-left text-sm text-stone-800 dark:text-stone-100 cursor-pointer"
                        >
                          <item.icon className="w-5 h-5 text-stone-500 dark:text-stone-400" aria-hidden="true" />
                          <span className="flex-1">{item.label}</span>
                          {item.badge}
                        </button>
                      </li>
                    ))}
                  </ul>
                  <div className="rounded-xl bg-stone-50 dark:bg-stone-950/50 p-3">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-stone-500 dark:text-stone-400 mb-2">Appearance</h3>
                    {appearance}
                  </div>
                  {demo && <p className="mt-3 text-[11px] text-stone-500 dark:text-stone-400">Demo: everything here is invented data.</p>}
                </div>
              </Popover>
            </>
          )}
        </div>
      </div>
    </header>
  )
}
