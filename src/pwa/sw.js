// Tokentab service worker: the dashboard opens without the server and shows the last data it loaded.
// vite.config.ts writes this to dist/sw.js, filling in the two placeholders.
const VERSION = '__VERSION__'
const PRECACHE = __PRECACHE__

const SHELL = `tokentab-shell-${VERSION}`
const DATA = 'tokentab-data' // survives updates of the app
const CACHED_HEADER = 'X-Tokentab-Cached'
const WAIT_MS = 4000 // how long an unreachable host may stall before the saved copy is shown
const GATEWAY_DOWN = [502, 503, 504] // a reverse proxy (tailscale serve, nginx) answering for a stopped server

const url = path => new URL(path, self.location.href).href
const INDEX = url('./')
const DATA_URL = url('./data.json')

self.addEventListener('install', event => {
  event.waitUntil(
    (async () => {
      const shell = await caches.open(SHELL)
      await shell.addAll(PRECACHE.map(p => new Request(url(p), { cache: 'reload' })))
      // The first visit loads data.json before this worker controls the page, so save it here too.
      try {
        const res = await fetch(DATA_URL, { cache: 'no-store' })
        if (res.ok) await (await caches.open(DATA)).put(DATA_URL, res)
      } catch {
        // not generated yet, or offline: the next load saves it
      }
      await self.skipWaiting()
    })(),
  )
})

self.addEventListener('activate', event => {
  event.waitUntil(
    (async () => {
      for (const name of await caches.keys()) {
        if (name.startsWith('tokentab-shell-') && name !== SHELL) await caches.delete(name)
      }
      await self.clients.claim()
    })(),
  )
})

function marked(res) {
  const headers = new Headers(res.headers)
  headers.set(CACHED_HEADER, '1')
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers })
}

/** The server's answer; the saved copy (passed through `fallback`) only when the server cannot be reached. */
async function networkFirst(event, cacheName, key, { save, fallback = res => res }) {
  const cache = await caches.open(cacheName)
  const saved = await cache.match(key)
  const abort = new AbortController()
  // Without a saved copy there is nothing better to show, so wait as long as the browser does.
  const timer = saved ? setTimeout(() => abort.abort(), WAIT_MS) : undefined
  try {
    const res = await fetch(event.request, { signal: abort.signal })
    if (saved && GATEWAY_DOWN.includes(res.status)) return fallback(saved)
    // Errors (401, 404, ...) are passed on as they are and never saved.
    if (save && res.ok) event.waitUntil(cache.put(key, res.clone()).catch(() => {}))
    return res
  } catch (error) {
    if (saved) return fallback(saved)
    throw error
  } finally {
    clearTimeout(timer) // headers are in: a large body on a slow link may take as long as it needs
  }
}

self.addEventListener('fetch', event => {
  const { request } = event
  const target = new URL(request.url)
  if (request.method !== 'GET' || target.origin !== self.location.origin) return
  const path = target.origin + target.pathname // the query (cache busting, filters) does not change the file

  if (path === DATA_URL) {
    event.respondWith(networkFirst(event, DATA, DATA_URL, { save: true, fallback: marked }))
  } else if (request.mode === 'navigate' && (path === INDEX || path === url('./index.html'))) {
    // Not saved here: a newer index.html names assets this version has not cached. A new worker brings both.
    event.respondWith(networkFirst(event, SHELL, INDEX, { save: false }))
  } else if (PRECACHE.some(p => url(p) === path)) {
    event.respondWith(caches.match(path, { cacheName: SHELL }).then(hit => hit ?? fetch(request)))
  }
  // Everything else (/api/*) goes to the network untouched.
})
