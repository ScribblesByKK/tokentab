import { Monitor, Moon, Sun } from 'lucide-react'
import { categorical } from '../../theme/palette'
import type { PaletteChoice, ThemePref } from '../../utils/storage'
import { Segmented } from './Segmented'

interface Props {
  themePref: ThemePref
  onThemePref: (t: ThemePref) => void
  paletteMode: PaletteChoice
  onPaletteMode: (m: PaletteChoice) => void
  dark: boolean
}

/** Theme and chart-colour choices. Shared by the Appearance popover and the phone menu. */
export function AppearanceControls({ themePref, onThemePref, paletteMode, onPaletteMode, dark }: Props) {
  const swatches = categorical(dark ? 'dark' : 'light', paletteMode).slice(0, 6)
  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <div className="text-xs font-semibold text-stone-700 dark:text-stone-200">Theme</div>
        <Segmented
          label="Theme"
          value={themePref}
          onChange={onThemePref}
          options={[
            { value: 'light', label: 'Light', icon: <Sun className="w-3.5 h-3.5" aria-hidden="true" /> },
            { value: 'dark', label: 'Dark', icon: <Moon className="w-3.5 h-3.5" aria-hidden="true" /> },
            { value: 'system', label: 'Auto', icon: <Monitor className="w-3.5 h-3.5" aria-hidden="true" /> },
          ]}
        />
        <p className="text-[11px] text-stone-500 dark:text-stone-400">Auto follows your device.</p>
      </div>
      <div className="space-y-1.5">
        <div className="text-xs font-semibold text-stone-700 dark:text-stone-200">Chart colours</div>
        <Segmented
          label="Chart colours"
          value={paletteMode}
          onChange={onPaletteMode}
          options={[
            { value: 'standard', label: 'Standard' },
            { value: 'cvd', label: 'Distinct colours' },
          ]}
        />
        <div className="flex gap-1 pt-0.5" aria-hidden="true">
          {swatches.map(c => (
            <span key={c} className="h-3 flex-1 rounded-sm" style={{ backgroundColor: c }} />
          ))}
        </div>
        <p className="text-[11px] text-stone-500 dark:text-stone-400">
          {paletteMode === 'cvd'
            ? 'A fixed set chosen so every series stays easy to tell apart, whatever your colour vision.'
            : 'Your agents keep the colours set in config.json, adjusted to read on this theme.'}
        </p>
      </div>
    </div>
  )
}
