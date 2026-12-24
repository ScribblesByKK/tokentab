import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { migrateLegacyStorage } from './utils/storage'

// ?still=1 (demo only): drive animations from timers, so a headless browser with a virtual clock can capture finished charts.
if (__DEMO__ && new URLSearchParams(window.location.search).has('still')) {
  window.requestAnimationFrame = cb => window.setTimeout(() => cb(performance.now()), 16)
  window.cancelAnimationFrame = id => window.clearTimeout(id)
}

try {
  migrateLegacyStorage(localStorage)   // keep settings saved before the rename
} catch {
  // storage unavailable (private mode): nothing to migrate
}

// Installable, and opens offline with the last data (src/pwa/sw.js). Not in the demo, whose data is invented, nor in
// `npm run dev`. Browsers allow it on https and on localhost only.
if (!__DEMO__ && import.meta.env.PROD && 'serviceWorker' in navigator) {
  const link = document.createElement('link')
  link.rel = 'manifest'
  link.href = `${import.meta.env.BASE_URL}manifest.webmanifest`
  link.crossOrigin = 'use-credentials' // otherwise the manifest is fetched without the dashboard password
  document.head.append(link)
  window.addEventListener('load', () => {
    navigator.serviceWorker.register(`${import.meta.env.BASE_URL}sw.js`).catch(e => console.warn('offline support unavailable:', e))
  })
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
