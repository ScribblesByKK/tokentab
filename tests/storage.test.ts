import assert from 'node:assert/strict'
import test from 'node:test'
import { migrateLegacyStorage } from '../src/utils/storage'

class FakeStorage {
  private m = new Map<string, string>()
  get length() { return this.m.size }
  key(i: number) { return [...this.m.keys()][i] ?? null }
  getItem(k: string) { return this.m.get(k) ?? null }
  setItem(k: string, v: string) { this.m.set(k, v) }
  removeItem(k: string) { this.m.delete(k) }
  keys() { return [...this.m.keys()].sort() }
}

test('settings saved under the old name are moved to the new one', () => {
  const s = new FakeStorage()
  s.setItem('agent_spending_theme', 'dark')
  s.setItem('agent_spending_prefs_v1', '{"tab":"activity"}')
  s.setItem('unrelated', 'x')
  assert.equal(migrateLegacyStorage(s), 2)
  assert.deepEqual(s.keys(), ['tokentab_prefs_v1', 'tokentab_theme', 'unrelated'])
  assert.equal(s.getItem('tokentab_theme'), 'dark')
  assert.equal(s.getItem('tokentab_prefs_v1'), '{"tab":"activity"}')
})

test('a value already saved under the new name wins, and the old key is still dropped', () => {
  const s = new FakeStorage()
  s.setItem('agent_spending_theme', 'dark')
  s.setItem('tokentab_theme', 'light')
  assert.equal(migrateLegacyStorage(s), 0)
  assert.equal(s.getItem('tokentab_theme'), 'light')
  assert.equal(s.getItem('agent_spending_theme'), null)
})

test('running it twice, or with nothing saved, changes nothing', () => {
  const s = new FakeStorage()
  assert.equal(migrateLegacyStorage(s), 0)
  s.setItem('agent_spending_ts_stack', '"model"')
  migrateLegacyStorage(s)
  assert.equal(migrateLegacyStorage(s), 0)
  assert.deepEqual(s.keys(), ['tokentab_ts_stack'])
})

import { readPalette, readThemePref, resolveDark } from '../src/utils/storage.ts'

test('theme preference: forced > saved > follow the device', () => {
  const store = (v: string | null) => ({ getItem: () => v })
  assert.equal(readThemePref(store(null)), 'system')
  assert.equal(readThemePref(store('dark')), 'dark')
  assert.equal(readThemePref(store('nonsense')), 'system')
  assert.equal(readThemePref(store('dark'), 'light'), 'light')
  assert.equal(readThemePref(store('dark'), 'bogus'), 'dark')
  assert.equal(resolveDark('system', true), true)
  assert.equal(resolveDark('system', false), false)
  assert.equal(resolveDark('light', true), false)
  assert.equal(resolveDark('dark', false), true)
})

test('palette preference defaults to standard and only accepts the two known values', () => {
  const store = (v: string | null) => ({ getItem: () => v })
  assert.equal(readPalette(store(null)), 'standard')
  assert.equal(readPalette(store('cvd')), 'cvd')
  assert.equal(readPalette(store('rainbow')), 'standard')
  assert.equal(readPalette(store('cvd'), 'standard'), 'standard')
})
