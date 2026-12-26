import assert from 'node:assert/strict'
import test from 'node:test'
import { applyOverrides, findRate } from '../src/utils/pricing.ts'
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

test('findRate matches exact and longest boundary-delimited prefix only', () => {
  const rBase = { input: 1, output: 2, cacheRead: 0, cacheWrite: 0 }
  const rSpecific = { input: 3, output: 4, cacheRead: 0, cacheWrite: 0 }
  const rates = {
    'qwen3-coder': rBase,
    'qwen3-coder:30b': rSpecific,
    'gpt-4': rBase,
    'gpt-4o-mini': rSpecific,
  }
  assert.equal(findRate('qwen3-coder', rates), rBase)
  assert.equal(findRate('qwen3-coder:30b', rates), rSpecific)
  assert.equal(findRate('qwen3-coder:14b', rates), rBase)
  assert.equal(findRate('qwen3-coder-instruct', rates), rBase)
  assert.equal(findRate('gpt-4-turbo', rates), rBase)
  assert.equal(findRate('gpt-4o-mini', rates), rSpecific)
  assert.equal(findRate('gpt-4o', rates), undefined)
  assert.equal(findRate('my-gpt-4', rates), undefined)
  assert.equal(findRate('unknown', { '': rBase }), undefined)
})

test('applyOverrides handles multi-model sessions without clobbering priced totals', () => {
  const payload = basePayload()
  payload.sessions = [
    {
      ...payload.sessions[0],
      id: 'multi-unpriced',
      models: ['unpriced-a', 'unpriced-b'],
      cost: 0,
      unpriced: true,
    },
    {
      ...payload.sessions[0],
      id: 'multi-priced',
      models: ['claude-sonnet-4', 'unpriced-b'],
      cost: 12.5,
      unpriced: false,
    },
  ]

  const partial = applyOverrides(payload, {
    vendorOverrides: {},
    modelRates: {
      'unpriced-b': { input: 2, output: 10, cacheRead: 0.5, cacheWrite: 0 },
    },
  })
  // Matched models[1] so cost updates from $0 to $8, but stays unpriced because unpriced-a has no rate
  assert.equal(partial.sessions[0].cost, 8)
  assert.equal(partial.sessions[0].unpriced, true)
  // Already-priced multi-model session keeps its exact ccusage cost
  assert.equal(partial.sessions[1].cost, 12.5)
  assert.equal(partial.sessions[1].unpriced, false)

  const complete = applyOverrides(payload, {
    vendorOverrides: {},
    modelRates: {
      'unpriced-a': { input: 1, output: 2, cacheRead: 0, cacheWrite: 0 },
      'unpriced-b': { input: 2, output: 10, cacheRead: 0.5, cacheWrite: 0 },
    },
  })
  assert.equal(complete.sessions[0].unpriced, false)
  assert.equal(complete.sessions[1].cost, 12.5)
})

test('applyOverrides scales hourly cost per model when hourly rows include model', () => {
  const payload = basePayload()
  payload.daily.push({
    date: '2026-12-18',
    machine: 'local',
    vendor: 'antigravity',
    project: 'agent-spending',
    model: 'priced-model',
    cost: 10,
    inputTokens: 1_000_000,
    outputTokens: 0,
    cacheReadTokens: 0,
    cacheWriteTokens: 0,
    totalTokens: 1_000_000,
    unpriced: false,
  })
  payload.hourly = [
    { date: '2026-12-18', dow: 4, hour: 10, machine: 'local', vendor: 'antigravity', model: 'gemini-helium-high', cost: 0, tokens: 1_000_000, events: 5 },
    { date: '2026-12-18', dow: 4, hour: 11, machine: 'local', vendor: 'antigravity', model: 'gemini-helium-high', cost: 0, tokens: 2_500_000, events: 10 },
    { date: '2026-12-18', dow: 4, hour: 10, machine: 'local', vendor: 'antigravity', model: 'priced-model', cost: 10, tokens: 1_000_000, events: 3 },
  ]
  const res = applyOverrides(payload, {
    vendorOverrides: {},
    modelRates: {
      'gemini-helium-high': { input: 2, output: 10, cacheRead: 0.5, cacheWrite: 0 },
    },
  })
  // Priced model hour stays exactly $10; unpriced model hours split its $8 override proportionally
  assert.equal(res.hourly[2].cost, 10)
  assert.ok(Math.abs(res.hourly[0].cost - (8 * 1_000_000) / 3_500_000) < 1e-9)
  assert.ok(Math.abs(res.hourly[1].cost - (8 * 2_500_000) / 3_500_000) < 1e-9)
})
