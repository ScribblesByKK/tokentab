import assert from 'node:assert/strict'
import test from 'node:test'
import { applyOverrides } from '../src/utils/pricing.ts'
import type { SpendPayload, UserOverrides } from '../src/types.ts'

function basePayload(): SpendPayload {
  return {
    generated: '2026-12-19T00:00:00+05:30',
    timezone: 'IST',
    status: {
      local: { state: 'ok', fresh: true, vendors: ['antigravity', 'claude'] },
    },
    machines: ['local'],
    vendors: [
      {
        id: 'antigravity',
        label: 'Antigravity',
        color: '#3b82f6',
        plan: 'Google AI Pro',
        monthlyFee: 20,
        billing: 'subscription',
        enabled: true,
        detected: true,
      },
    ],
    daily: [
      {
        date: '2026-12-18',
        machine: 'local',
        vendor: 'antigravity',
        project: 'agent-spending',
        model: 'gemini-helium-high',
        cost: 0,
        inputTokens: 1_000_000,
        outputTokens: 500_000,
        cacheReadTokens: 2_000_000,
        cacheWriteTokens: 0,
        totalTokens: 3_500_000,
        unpriced: true,
      },
    ],
    sessions: [
      {
        id: 's1',
        title: 'Test session',
        machine: 'local',
        vendor: 'antigravity',
        project: 'agent-spending',
        firstActivity: '2026-12-18T10:00:00+05:30',
        lastActivity: '2026-12-18T11:30:00+05:30',
        cost: 0,
        inputTokens: 1_000_000,
        outputTokens: 500_000,
        cacheReadTokens: 2_000_000,
        cacheWriteTokens: 0,
        totalTokens: 3_500_000,
        models: ['gemini-helium-high'],
        unpriced: true,
      },
    ],
    hourly: [
      { date: '2026-12-18', dow: 4, hour: 10, machine: 'local', vendor: 'antigravity', cost: 0, tokens: 1_000_000, events: 5 },
      { date: '2026-12-18', dow: 4, hour: 11, machine: 'local', vendor: 'antigravity', cost: 0, tokens: 2_500_000, events: 10 },
    ],
    unpricedModels: ['gemini-helium-high'],
    customPricing: { models: {} },
  }
}

test('applyOverrides updates daily, sessions, and hourly costs proportionally', () => {
  const payload = basePayload()
  const overrides: UserOverrides = {
    vendorOverrides: { antigravity: { monthlyFee: 0, plan: 'Trial' } },
    modelRates: {
      'gemini-helium-high': { input: 2, output: 10, cacheRead: 0.5, cacheWrite: 0 },
    },
  }
  const res = applyOverrides(payload, overrides)
  // Expected: 1M*2 + 0.5M*10 + 2M*0.5 = 2 + 5 + 1 = $8.00
  assert.equal(res.daily[0].cost, 8)
  assert.equal(res.daily[0].unpriced, false)
  assert.equal(res.sessions[0].cost, 8)
  assert.equal(res.sessions[0].unpriced, false)
  assert.equal(res.unpricedModels.length, 0)
  assert.equal(res.vendors[0].monthlyFee, 0)

  const hourlySum = res.hourly.reduce((sum, h) => sum + h.cost, 0)
  assert.ok(Math.abs(hourlySum - 8) < 1e-9, `expected hourly sum 8, got ${hourlySum}`)
  assert.ok(Math.abs(res.hourly[0].cost - (8 * 1_000_000) / 3_500_000) < 1e-9)
  assert.ok(Math.abs(res.hourly[1].cost - (8 * 2_500_000) / 3_500_000) < 1e-9)
})

test('applyOverrides keeps unpricedModels when no rate matches', () => {
  const payload = basePayload()
  const res = applyOverrides(payload, { vendorOverrides: {}, modelRates: {} })
  assert.deepEqual(res.unpricedModels, ['gemini-helium-high'])
  assert.equal(res.hourly[0].cost, 0)
})
