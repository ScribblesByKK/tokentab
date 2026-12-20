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

export default defineConfig(({ mode }) => ({
  // The demo is hosted under a path (…/solutions/tokentab/demo/) as well as at a root, so its assets are relative.
  base: mode === 'demo' ? './' : '/',
  define: { __DEMO__: JSON.stringify(mode === 'demo') },
  plugins: [react(), tailwindcss(), ...(mode === 'demo' ? [keepPrivateDataOut()] : [])],
  server: {
    host: '127.0.0.1',
    port: 5173,
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          react: ['react', 'react-dom'],
          recharts: ['recharts'],
          icons: ['lucide-react'],
        },
      },
    },
  },
}))
