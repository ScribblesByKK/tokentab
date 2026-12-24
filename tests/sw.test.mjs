// The service worker (src/pwa/sw.js) against a fake Cache Storage and network.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

const ORIGIN = 'http://127.0.0.1:8791'
const source = fs.readFileSync(new URL('../src/pwa/sw.js', import.meta.url), 'utf8')

function worker({ version = 'v1', stores = new Map() } = {}) {
  const net = { down: false, status: 200, body: 'first' }
  const fetch = async input => {
    if (net.down) throw new TypeError('Failed to fetch')
    return new Response(`${net.body}:${new URL(input.url ?? input).pathname}`, { status: net.status })
  }
  const open = async name => {
    if (!stores.has(name)) stores.set(name, new Map())
    const m = stores.get(name)
    return {
      match: async key => m.get(key.url ?? key)?.clone(),
      put: async (key, res) => void m.set(key.url ?? key, res),
      addAll: async reqs => { for (const r of reqs) m.set(r.url, await fetch(r)) },
    }
  }
  const caches = {
    open,
    keys: async () => [...stores.keys()],
    delete: async name => stores.delete(name),
    match: async (key, { cacheName }) => (await open(cacheName)).match(key),
  }
  const handlers = {}
  const self = {
    location: new URL(`${ORIGIN}/sw.js`),
    addEventListener: (type, fn) => (handlers[type] = fn),
    skipWaiting: async () => {},
    clients: { claim: async () => {} },
  }
  const code = source.replace("'__VERSION__'", `'${version}'`).replace('__PRECACHE__', '["./","assets/app.js"]')
  vm.runInNewContext(code, { self, caches, fetch, Request, Response, Headers, URL, AbortController, setTimeout, clearTimeout })

  const lifecycle = async type => {
    let done
    handlers[type]({ waitUntil: p => (done = p) })
    await done
  }
  /** what the page gets: a Response, or undefined when the worker leaves the request to the browser */
  const get = async (path, { method = 'GET', mode = 'cors' } = {}) => {
    let answer
    const waits = []
    handlers.fetch({ request: { url: ORIGIN + path, method, mode }, respondWith: p => (answer = p), waitUntil: p => waits.push(p) })
    const res = await answer
    await Promise.all(waits)
    return res
  }
  return { net, stores, lifecycle, get }
}

const cached = res => res.headers.has('X-Tokentab-Cached')

test('after one visit the page and its data open with the server gone', async () => {
  const sw = worker()
  await sw.lifecycle('install')
  sw.net.down = true
  assert.equal(await (await sw.get('/?tab=activity', { mode: 'navigate' })).text(), 'first:/')
  assert.equal(await (await sw.get('/assets/app.js')).text(), 'first:/assets/app.js')
  const data = await sw.get('/data.json?t=123')
  assert.equal(await data.text(), 'first:/data.json')
  assert.ok(cached(data))
})

test('with the server up the data is fresh, unmarked, and replaces the saved copy', async () => {
  const sw = worker()
  await sw.lifecycle('install')
  sw.net.body = 'second'
  const fresh = await sw.get('/data.json?t=1')
  assert.equal(await fresh.text(), 'second:/data.json')
  assert.ok(!cached(fresh))
  sw.net.down = true
  assert.equal(await (await sw.get('/data.json?t=2')).text(), 'second:/data.json')
})

test('a proxy reporting the server as down counts as offline; other errors pass through and are not saved', async () => {
  const sw = worker()
  await sw.lifecycle('install')
  sw.net.status = 502
  assert.ok(cached(await sw.get('/data.json')))
  for (const status of [401, 404, 500]) {
    sw.net.status = status
    assert.equal((await sw.get('/data.json')).status, status)
  }
  sw.net.down = true
  assert.equal((await sw.get('/data.json')).status, 200)
})

test('with nothing saved, offline stays an error', async () => {
  const sw = worker()
  sw.net.down = true
  await assert.rejects(sw.get('/data.json'), /Failed to fetch/)
})

test('the API, writes and other origins are left to the browser', async () => {
  const sw = worker()
  assert.equal(await sw.get('/api/status'), undefined)
  assert.equal(await sw.get('/api/overrides'), undefined)
  assert.equal(await sw.get('/data.json', { method: 'POST' }), undefined)
})

test('an update drops the old app files and keeps the saved data', async () => {
  const old = worker()
  await old.lifecycle('install')
  const next = worker({ version: 'v2', stores: old.stores })
  next.net.down = false
  await next.lifecycle('install')
  await next.lifecycle('activate')
  assert.deepEqual([...next.stores.keys()].sort(), ['tokentab-data', 'tokentab-shell-v2'])
})
