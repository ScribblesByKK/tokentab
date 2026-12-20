import assert from 'node:assert/strict'
import fs from 'node:fs'
import test from 'node:test'
import { contrast, deltaE, ensureContrast, minSeparation, simulate, type Vision } from '../src/theme/color'
import { CATEGORICAL, PAGE, SURFACE, roles, vendorColors, vendorOrder, type PaletteMode, type ThemeName } from '../src/theme/palette'

const THEMES: ThemeName[] = ['light', 'dark']
const MODES: PaletteMode[] = ['standard', 'cvd']
const VISIONS: Vision[] = ['normal', 'deuteranopia', 'protanopia', 'tritanopia']

test('contrast maths matches the WCAG reference values', () => {
  assert.equal(contrast('#000000', '#ffffff').toFixed(2), '21.00')
  assert.equal(contrast('#777777', '#ffffff').toFixed(2), '4.48')   // the classic "just fails AA" grey
  assert.equal(contrast('#767676', '#ffffff').toFixed(2), '4.54')
})

test('delta E and the vision simulation behave', () => {
  assert.ok(deltaE('#ff0000', '#ff0000') < 0.01)
  assert.ok(deltaE('#ff0000', '#00ff00') > 50)
  assert.notEqual(simulate('#ff0000', 'protanopia'), '#ff0000')
  assert.equal(simulate('#336699', 'normal'), '#336699')
  // red and green collapse for deuteranopes, which is the whole reason for the cvd palette
  assert.ok(minSeparation(['#e11d48', '#16a34a'], 'deuteranopia') < minSeparation(['#e11d48', '#16a34a'], 'normal') / 2)
})

test('ensureContrast keeps the hue and reaches the target in both directions', () => {
  for (const [hex, bg] of [['#fde68a', '#ffffff'], ['#1e3a8a', '#181614'], ['#10b981', '#ffffff']] as const) {
    const out = ensureContrast(hex, bg, 3)
    assert.ok(contrast(out, bg) >= 3, `${hex} on ${bg} -> ${out}`)
  }
  assert.equal(ensureContrast('#0f766e', '#ffffff', 3), '#0f766e', 'already fine: untouched')
})

for (const theme of THEMES) {
  for (const mode of MODES) {
    test(`${mode} palette on ${theme}: every colour is at least 3:1 against its surface`, () => {
      for (const c of CATEGORICAL[mode][theme]) assert.ok(contrast(c, SURFACE[theme]) >= 3, `${c} is ${contrast(c, SURFACE[theme]).toFixed(2)}:1 on ${SURFACE[theme]}`)
    })
  }
}

test('colour-blind-safe palette: the six colours stay apart under every kind of colour vision', () => {
  for (const theme of THEMES) {
    const six = CATEGORICAL.cvd[theme].slice(0, 6)
    for (const v of VISIONS) {
      const min = minSeparation(six, v)
      assert.ok(min >= 7, `${theme}/${v}: closest pair is only dE ${min.toFixed(1)}`)
    }
  }
})

test('standard palette: clearly different for typical vision and the red-green deficiencies, usable for tritanopia', () => {
  for (const theme of THEMES) {
    const six = CATEGORICAL.standard[theme].slice(0, 6)
    assert.ok(minSeparation(six, 'normal') >= 10, `${theme} normal ${minSeparation(six, 'normal').toFixed(1)}`)
    assert.ok(minSeparation(six, 'deuteranopia') >= 6, `${theme} deut ${minSeparation(six, 'deuteranopia').toFixed(1)}`)
    assert.ok(minSeparation(six, 'protanopia') >= 6, `${theme} prot ${minSeparation(six, 'protanopia').toFixed(1)}`)
    assert.ok(minSeparation(six, 'tritanopia') >= 4.5, `${theme} trit ${minSeparation(six, 'tritanopia').toFixed(1)}`)
  }
})

test('text and chart roles meet WCAG AA on their surface', () => {
  for (const theme of THEMES) {
    for (const mode of MODES) {
      const r = roles(theme, mode)
      const s = SURFACE[theme]
      assert.ok(contrast(r.axis, s) >= 4.5, `${theme}/${mode} axis ${contrast(r.axis, s).toFixed(2)}`)
      assert.ok(contrast(r.muted, s) >= 4.5, `${theme}/${mode} muted ${contrast(r.muted, s).toFixed(2)}`)
      assert.ok(contrast(r.positiveText, s) >= 4.5, `${theme}/${mode} positiveText ${contrast(r.positiveText, s).toFixed(2)}`)
      for (const [name, c] of [['accent', r.accent], ['secondary', r.secondary], ['positive', r.positive], ['other', r.other], ...Object.entries(r.tokens)] as const) {
        assert.ok(contrast(c, s) >= 3, `${theme}/${mode} ${name} ${c} ${contrast(c, s).toFixed(2)}`)
      }
      // the four token colours must be told apart in every vision
      for (const v of VISIONS) {
        const m = minSeparation(Object.values(r.tokens), v)
        assert.ok(m >= (mode === 'cvd' ? 7 : 4.5), `${theme}/${mode}/${v} token colours dE ${m.toFixed(1)}`)
      }
      // heatmap steps climb in lightness contrast so the busiest day always stands out from an empty one
      assert.ok(contrast(r.heat[4], r.heat[0]) >= 3, `${theme}/${mode} heat ends ${contrast(r.heat[4], r.heat[0]).toFixed(2)}`)
    }
  }
})

test('vendor colours: standard lifts weak configured colours, cvd assigns by a stable order', () => {
  const vendors = [{ id: 'codex', color: '#10b981' }, { id: 'claude', color: '#fde68a' }]
  const std = vendorColors(vendors, 'light', 'standard')
  for (const c of std.values()) assert.ok(contrast(c, SURFACE.light) >= 3)
  const cvd = vendorColors(vendors, 'dark', 'cvd')
  assert.equal(cvd.get('claude'), CATEGORICAL.cvd.dark[0])
  assert.equal(cvd.get('codex'), CATEGORICAL.cvd.dark[1])
  assert.deepEqual(vendorOrder(['zzz', 'codex', 'aaa', 'claude']), ['claude', 'codex', 'aaa', 'zzz'])
  const again = vendorColors([{ id: 'newcomer', color: '#000' }, ...vendors], 'dark', 'cvd')
  assert.equal(again.get('claude'), cvd.get('claude'), 'a new vendor does not recolour the known ones')
})

test('the CSS overrides for secondary text meet AA on every surface they sit on', () => {
  const css = fs.readFileSync('src/index.css', 'utf8')   // npm test runs from the repo root
  const block = (selector: string) => {
    const m = new RegExp(selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*\\{([^}]*)\\}').exec(css)
    assert.ok(m, `${selector} block not found in index.css`)
    return Object.fromEntries([...m![1].matchAll(/--color-stone-(\d+):\s*(#[0-9a-fA-F]{6})/g)].map(x => [x[1], x[2]]))
  }
  const light = block(':root:not(.dark)')
  const dark = block('.dark')
  const surfaces = { light: [SURFACE.light, PAGE.light, '#f5f5f4', '#e7e5e4'], dark: [SURFACE.dark, PAGE.dark, '#221f1c', '#2b2723'] }
  for (const shade of ['400', '500']) {
    for (const s of surfaces.light) assert.ok(contrast(light[shade], s) >= 4.5, `light stone-${shade} ${light[shade]} on ${s}: ${contrast(light[shade], s).toFixed(2)}`)
    for (const s of surfaces.dark) assert.ok(contrast(dark[shade], s) >= 4.5, `dark stone-${shade} ${dark[shade]} on ${s}: ${contrast(dark[shade], s).toFixed(2)}`)
  }
})
