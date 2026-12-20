// Builds the documentation site from docs/*.md into dist-site/ (static files, no runtime).
//   npm run build:demo && npm run build:site
// The demo (dist-demo/) is copied to dist-site/demo/ when it exists.
import fs from 'node:fs'
import path from 'node:path'
import { marked } from 'marked'

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..', '..')
const docs = path.join(root, 'docs')
const out = path.resolve(process.env.SITE_OUT || path.join(root, 'dist-site'))
const repo = 'https://github.com/ScribblesByKK/tokentab'
// Served under foss.kumarakrishnan.me/tokentab/. The container there (ScribblesByKK/foss) adds the shared top bar with
// the other projects, so these pages carry only Tokentab's own header.

export const PAGES = [
  ['index', 'Overview'],
  ['quickstart', 'Quickstart'],
  ['add-a-machine', 'Add a machine'],
  ['how-it-works', 'How it works'],
  ['pricing', 'Pricing and accuracy'],
  ['configuration', 'Configuration'],
  ['accessibility', 'Accessibility and colour'],
  ['troubleshooting', 'Troubleshooting'],
]

const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
const slug = t => t.toLowerCase().replace(/<[^>]+>/g, '').replace(/&[a-z]+;/g, '').replace(/[^a-z0-9 -]/g, '').trim().replace(/ /g, '-')

/** Markdown to HTML with heading ids and .md links pointing at the generated .html pages. */
export function render(md) {
  const renderer = new marked.Renderer()
  renderer.heading = function ({ tokens, depth }) {
    const text = this.parser.parseInline(tokens)
    return `<h${depth} id="${slug(text)}">${text}</h${depth}>\n`
  }
  const base = marked.Renderer.prototype
  renderer.link = function (token) {
    const href = token.href.replace(/^((?!https?:|mailto:|#)[^#]*)\.md(#.*)?$/, '$1.html$2')
    token = { ...token, href }
    return base.link.call(this, token).replace(/^<a /, /^https?:/.test(href) ? '<a rel="noopener" ' : '<a ')
  }
  return marked.parse(md, { renderer, gfm: true })
}

// The look comes from the foss.kumarakrishnan.me design kit (/_foss/kit.css, ScribblesByKK/foss); Tokentab sets only its
// accent. Link colours are the 4.5:1 shades of the accent on each theme's background.
const accent = `:root{--accent:#d97706;--accent-ink:#1c1917;--link:#b45309}
@media (prefers-color-scheme:dark){:root{--accent:#f59e0b;--accent-ink:#1c1917;--link:#fbbf24}}`

export function page({ file, title, body }) {
  const nav = PAGES.map(([f, t]) => `<a href="${f}.html"${f === file ? ' aria-current="page"' : ''}>${esc(t)}</a>`).join('')
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)} · Tokentab</title>
<meta name="description" content="Tokentab shows what your AI coding agents cost, across every machine you use. Local, private, open source.">
<link rel="icon" href="img/tokentab.svg" type="image/svg+xml">
<link rel="stylesheet" href="/_foss/kit.css">
<style>${accent}</style>
</head>
<body>
<header class="top"><div class="wrap bar">
  <a class="brand" href="index.html"><img src="img/tokentab.svg" alt="" width="28" height="28"><span>Tokentab</span></a>
  <span class="grow"></span>
  <a class="btn" href="demo/index.html">Live demo</a>
  <a class="btn ghost" href="${repo}">GitHub</a>
</div></header>
<div class="wrap layout">
  <nav class="side" aria-label="Documentation">${nav}</nav>
  <main>${body}</main>
</div>
<footer class="wrap foot">MIT licensed · Tokentab sends nothing anywhere · <a href="${repo}">Source</a></footer>
</body>
</html>
`
}

export function build() {
  fs.rmSync(out, { recursive: true, force: true })
  fs.mkdirSync(path.join(out, 'img'), { recursive: true })
  for (const [file, label] of PAGES) {
    const md = fs.readFileSync(path.join(docs, `${file}.md`), 'utf8')
    const title = /^# (.+)$/m.exec(md)?.[1] ?? label
    fs.writeFileSync(path.join(out, `${file}.html`), page({ file, title, body: render(md) }))
  }
  for (const f of fs.readdirSync(path.join(docs, 'img'))) fs.copyFileSync(path.join(docs, 'img', f), path.join(out, 'img', f))
  fs.copyFileSync(path.join(root, 'public', 'icons', 'tokentab.svg'), path.join(out, 'img', 'tokentab.svg'))
  const demo = path.join(root, 'dist-demo')
  if (fs.existsSync(demo)) fs.cpSync(demo, path.join(out, 'demo'), { recursive: true })
  return out
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(new URL(import.meta.url).pathname)) {
  console.log(`site written to ${build()}`)
}
