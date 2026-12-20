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
