// Stages the built site for deployment under /tokentab/: foss.kumarakrishnan.me is shared with other products, and the
// Worker only receives requests for that path, so the files must sit under it.  npm run build:site && npm run stage:site
import fs from 'node:fs'
import path from 'node:path'

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..', '..')
const from = path.join(root, 'dist-site')
const to = path.join(root, 'dist-deploy')
const prefix = process.env.SITE_PREFIX || 'tokentab'

if (!fs.existsSync(path.join(from, 'index.html'))) throw new Error('run npm run build:site first')
fs.rmSync(to, { recursive: true, force: true })
fs.cpSync(from, path.join(to, prefix), { recursive: true })
console.log(`staged ${from} -> ${path.join(to, prefix)}`)
