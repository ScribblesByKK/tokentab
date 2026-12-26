import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// public/ also holds the collector's output (data.json, overrides.json: your real spend). The demo build is meant to be
// published, so make sure none of it can end up in the bundle.
function keepPrivateDataOut(): Plugin {
  let outDir = ''
  return {
    name: 'tokentab-demo-no-private-data',
    apply: 'build',
    configResolved(c) {
      outDir = path.resolve(c.root, c.build.outDir)
    },
    closeBundle() {
      for (const f of ['data.json', 'overrides.json']) fs.rmSync(path.join(outDir, f), { force: true })
    },
  }
}

// The installable app: dist/sw.js with the list of files to keep for offline use (src/pwa/sw.js).
function serviceWorker(): Plugin {
  const icons = fs.readdirSync(path.resolve(import.meta.dirname, 'public/icons')).map(f => `icons/${f}`)
  return {
    name: 'tokentab-service-worker',
    apply: 'build',
    generateBundle(_, bundle) {
      const files = ['./', 'manifest.webmanifest', ...icons.sort(), ...Object.keys(bundle).filter(f => f !== 'index.html').sort()]
      const template = fs.readFileSync(path.resolve(import.meta.dirname, 'src/pwa/sw.js'), 'utf8')
      // index.html names the hashed assets, so these cover every change to what is cached.
      const hash = crypto.createHash('sha256').update(template).update(JSON.stringify(files))
      for (const f of ['index.html', 'public/manifest.webmanifest', ...icons.map(i => `public/${i}`)]) {
        hash.update(fs.readFileSync(path.resolve(import.meta.dirname, f)))
      }
      const source = template.replace("'__VERSION__'", `'${hash.digest('hex').slice(0, 12)}'`).replace('__PRECACHE__', JSON.stringify(files))
      this.emitFile({ type: 'asset', fileName: 'sw.js', source })
    },
  }
}

export default defineConfig(({ mode }) => ({
  // The demo is hosted under a path (…/solutions/tokentab/demo/) as well as at a root, so its assets are relative.
  base: mode === 'demo' ? './' : '/',
  define: { __DEMO__: JSON.stringify(mode === 'demo') },
  plugins: [react(), tailwindcss(), ...(mode === 'demo' ? [keepPrivateDataOut()] : [serviceWorker()])],
  server: {
    host: '127.0.0.1',
    port: 5173,
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('node_modules/recharts') || id.includes('node_modules/d3-') || id.includes('node_modules/victory-vendor')) return 'recharts'
          if (id.includes('node_modules/lucide-react')) return 'icons'
          if (id.includes('node_modules/react/') || id.includes('node_modules/react-dom/')) return 'react'
        },
      },
    },
  },
}))
