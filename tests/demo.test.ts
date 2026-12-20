import assert from 'node:assert/strict'
import test from 'node:test'
import { DEMO_DAYS, generateDemoPayload } from '../src/demo/generate.ts'

const NOW = new Date(2027, 2, 15, 12, 0, 0)

test('demo data is deterministic for a given day', () => {
  assert.deepEqual(generateDemoPayload(NOW), generateDemoPayload(new Date(NOW.getTime())))
})

test('demo data ends today and covers the whole window', () => {
  const p = generateDemoPayload(NOW)
  const dates = p.daily.map(r => r.date).sort()
  assert.equal(dates[dates.length - 1] >= '2027-03-14', true)
  assert.equal(dates[dates.length - 1] <= '2027-03-15', true)
  const first = new Date(NOW.getFullYear(), NOW.getMonth(), NOW.getDate() - DEMO_DAYS + 1)
  assert.equal(dates[0] >= first.toISOString().slice(0, 10).slice(0, 7), true)
})

test('every row refers to a declared machine and vendor, and totals add up', () => {
  const p = generateDemoPayload(NOW)
  const vendors = new Set(p.vendors.map(v => v.id))
  const machines = new Set(p.machines)
  for (const r of p.daily) {
    assert.ok(vendors.has(r.vendor), r.vendor)
    assert.ok(machines.has(r.machine), r.machine)
    assert.equal(r.totalTokens, r.inputTokens + r.outputTokens + r.cacheReadTokens + r.cacheWriteTokens)
    assert.ok(r.cost >= 0)
  }
  for (const s of p.sessions) assert.equal(s.totalTokens, s.inputTokens + s.outputTokens + s.cacheReadTokens + s.cacheWriteTokens)
  for (const h of p.hourly) assert.ok(h.hour >= 0 && h.hour < 24 && h.dow >= 0 && h.dow < 7)
})

test('demo data is plausible: spend, several vendors, one unpriced model, sorted sessions', () => {
  const p = generateDemoPayload(NOW)
  const total = p.daily.reduce((a, r) => a + r.cost, 0)
  assert.ok(total > 3000 && total < 40000, `total ${total}`)
  assert.ok(new Set(p.daily.map(r => r.vendor)).size >= 4)
  assert.deepEqual(p.unpricedModels, ['qwen3-coder:30b'])
  for (let i = 1; i < p.sessions.length; i++) assert.ok(p.sessions[i - 1].cost >= p.sessions[i].cost)
  assert.ok(p.sessions.length > 100)
})

test('demo data contains nothing that looks personal', () => {
  const text = JSON.stringify(generateDemoPayload(NOW))
  assert.doesNotMatch(text, /kumar|henri|captain|winter|ScribblesByKK|tailscale|\.ts\.net|\/home\//i)
})
