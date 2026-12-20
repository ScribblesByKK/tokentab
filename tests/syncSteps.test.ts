import assert from 'node:assert/strict'
import test from 'node:test'
import { buildSyncView, describeLastSync, formatDuration } from '../src/utils/syncSteps.ts'
import { formatBytes } from '../src/utils/format.ts'
import { runDemoSync } from '../src/demo/simulateSync.ts'
import type { LiveSync, MachineStatus } from '../src/types.ts'

const live = (steps: LiveSync['steps'], machines = ['here', 'there', 'later'], running = true): LiveSync => ({ running, machines, steps })

test('machines keep the order collect.py announced, and unstarted ones are queued', () => {
  const v = buildSyncView(live({ here: { index: { status: 'running', detail: 'x' } } }))
  assert.deepEqual(v.machines.map(m => m.machine), ['here', 'there', 'later'])
  assert.deepEqual(v.machines.map(m => m.state), ['running', 'queued', 'queued'])
})

test('a local machine shows three steps, a remote one five', () => {
  const v = buildSyncView(live({
    here: { index: { status: 'running', detail: '' } },
    there: { list: { status: 'running', detail: '' } },
  }))
  assert.deepEqual(v.machines[0].steps.map(s => s.key), ['index', 'origins', 'price'])
  assert.deepEqual(v.machines[1].steps.map(s => s.key), ['list', 'fetch', 'index', 'origins', 'price'])
  assert.equal(v.machines[1].steps[1].status, 'pending')
})

test('a machine is done when pricing finishes, warn when any step warned, error when any failed', () => {
  const done = { status: 'done' as const, detail: '' }
  const v = buildSyncView(live({
    here: { index: done, origins: done, price: done },
    there: { list: done, fetch: { status: 'warn', detail: 'incomplete' }, index: done, origins: done, price: done },
    later: { list: { status: 'error', detail: 'unreachable' } },
  }))
  assert.deepEqual(v.machines.map(m => m.state), ['done', 'warn', 'error'])
  assert.equal(v.done, 3)
  assert.equal(v.fraction, 1)
})

test('progress rises with finished steps and never reaches 100% before the machine is done', () => {
  const done = { status: 'done' as const, detail: '' }
  const early = buildSyncView(live({ here: { index: { status: 'running', detail: '' } } }, ['here']))
  const later = buildSyncView(live({ here: { index: done, origins: done, price: { status: 'running', detail: '' } } }, ['here']))
  assert.ok(early.fraction > 0 && early.fraction < later.fraction && later.fraction < 1)
})

test('a fetch step with n/of reports a fraction', () => {
  const v = buildSyncView(live({ there: { list: { status: 'done', detail: '' }, fetch: { status: 'running', detail: 'Claude', n: 1, of: 4 } } }, ['there']))
  assert.equal(v.machines[0].steps[1].fraction, 0.25)
})

test('falls back to the known machines before the first status arrives', () => {
  const v = buildSyncView(null, ['a', 'b'])
  assert.deepEqual(v.machines.map(m => m.state), ['queued', 'queued'])
  assert.equal(v.fraction, 0)
})

test('the report step is exposed', () => {
  const v = buildSyncView(live({ '*': { write: { status: 'running', detail: 'Writing' } } }, []))
  assert.equal(v.report?.detail, 'Writing')
})

test('byte and duration formatting', () => {
  assert.equal(formatBytes(0), '0 B')
  assert.equal(formatBytes(1536), '1.5 KB')
  assert.equal(formatBytes(5 * 1024 * 1024), '5.0 MB')
  assert.equal(formatBytes(-1), '—')
  assert.equal(formatDuration(0.25), '250 ms')
  assert.equal(formatDuration(3.14), '3.1 s')
  assert.equal(formatDuration(125), '2 min 5 s')
})

test('last-sync line says what moved, or that nothing did', () => {
  const base = { listed: 100, unchanged: 100, new: 0, changed: 0, extended: 0, bytes: 0, seconds: 0.4, at: '' }
  const quiet: MachineStatus = { state: 'ok', fresh: true, vendors: [], sync: base }
  assert.equal(describeLastSync(quiet), 'Nothing new (100 files checked) · 400 ms')
  const busy: MachineStatus = { state: 'ok', fresh: true, vendors: [], sync: { ...base, new: 2, extended: 1, bytes: 2048, seconds: 1.2 } }
  assert.equal(describeLastSync(busy), '2 new, 1 extended · 2.0 KB · 1.2 s')
  assert.equal(describeLastSync({ state: 'ok', fresh: true, vendors: [] }), '')
  assert.equal(describeLastSync(undefined), '')
})

test('the demo sync walks every machine through every step and ends finished', async () => {
  const seen: LiveSync[] = []
  const notes: string[] = []
  await runDemoSync(l => seen.push(l), n => notes.push(n), 0)
  const last = seen[seen.length - 1]
  assert.equal(last.running, false)
  const v = buildSyncView(last)
  assert.equal(v.total, 4)
  assert.deepEqual(v.machines.map(m => m.state), ['done', 'done', 'done', 'done'])
  assert.equal(v.fraction, 1)
  assert.equal(v.report?.status, 'done')
  assert.ok(seen.some(l => l.running))
  assert.ok(notes.length > 4)
})

import { machineLine, summarizeRun, STEP_SHORT } from '../src/utils/syncSteps'

test('machineLine: one short line for every state', () => {
  const live = {
    running: true,
    machines: ['a', 'b', 'c', 'd'],
    steps: {
      a: { list: { status: 'done', detail: '' }, fetch: { status: 'done', detail: '1 grown · 212 KB read' }, index: { status: 'done', detail: '' }, origins: { status: 'done', detail: '' }, price: { status: 'done', detail: '' } },
      b: { list: { status: 'done', detail: '' }, fetch: { status: 'running', detail: '', n: 3, of: 4 } },
      d: { list: { status: 'error', detail: 'ssh: connection refused' }, price: { status: 'done', detail: '' } },
    },
  } as never
  const v = buildSyncView(live)
  const [a, b, c, d] = v.machines
  assert.deepEqual(machineLine(c), { text: 'Waiting', tone: 'muted' })
  assert.deepEqual(machineLine(b), { text: `${STEP_SHORT.fetch} 75%`, tone: 'busy' })
  assert.equal(machineLine(a).tone, 'ok')
  assert.equal(machineLine(a).text, '1 grown · 212 KB read')
  assert.deepEqual(machineLine(d), { text: 'ssh: connection refused', tone: 'error' })
  const sync = { listed: 10, new: 2, changed: 1, extended: 0, bytes: 2048, seconds: 1.5 }
  assert.match(machineLine(a, { sync } as never).text, /^2 new, 1 changed · 2\.0 KB · 1\.5 s$/)
})

test('summarizeRun: counts what moved and names what failed', () => {
  const mk = (states: Record<string, 'done' | 'warn' | 'error'>) => buildSyncView({
    running: false,
    machines: Object.keys(states),
    steps: Object.fromEntries(Object.entries(states).map(([m, s]) => [m, { price: { status: s === 'done' ? 'done' : s, detail: s === 'done' ? '' : 'trouble' } }])),
  } as never)
  const status = { a: { sync: { listed: 5, new: 2, changed: 0, extended: 1, bytes: 3000, seconds: 2.2 } }, b: { sync: { listed: 5, new: 0, changed: 0, extended: 0, bytes: 0, seconds: 0.5 } } } as never
  assert.deepEqual(summarizeRun(mk({ a: 'done', b: 'done' }), status), { headline: 'Synced 2 machines · 3 files · 2.9 KB · 2.2 s', tone: 'ok' })
  assert.equal(summarizeRun(mk({ a: 'done', b: 'warn' }), status).tone, 'warn')
  const failed = summarizeRun(mk({ a: 'done', b: 'error' }), status)
  assert.equal(failed.tone, 'error')
  assert.match(failed.headline, /1 of 2 machines failed: b/)
  assert.match(summarizeRun(mk({ a: 'done' }), {} as never).headline, /^Synced 1 machine · nothing new$/)
})
