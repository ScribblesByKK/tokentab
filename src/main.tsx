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

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
