// The documentation site: every link and anchor resolves, nothing private ships, the demo is bundled.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'tt-site-'))
process.env.SITE_OUT = tmp
const { build, render, PAGES } = await import('../tools/site/build.mjs')
build()

const read = f => fs.readFileSync(path.join(tmp, f), 'utf8')
const ids = html => new Set([...html.matchAll(/ id="([^"]+)"/g)].map(m => m[1]))

test('every page of the nav exists and has a title', () => {
  for (const [f] of PAGES) {
    const html = read(`${f}.html`)
    assert.match(html, /<title>.+ · Tokentab<\/title>/, f)
    assert.match(html, /<h1 id="/, f)
  }
})

test('every internal link and image resolves, and anchors exist', () => {
  const pages = Object.fromEntries(PAGES.map(([f]) => [f, read(`${f}.html`)]))
  for (const [f, html] of Object.entries(pages)) {
    for (const m of html.matchAll(/(?:href|src)="([^"]+)"/g)) {
      const url = m[1]
      if (/^(https?:|mailto:|data:)/.test(url)) continue
      if (url.startsWith('/_foss/')) continue   // served by the foss.kumarakrishnan.me container (the design kit)
      const [file, hash] = url.split('#')
      const target = file === '' ? `${f}.html` : file
      assert.ok(fs.existsSync(path.join(tmp, target)), `${f}: ${url} does not exist`)
      if (hash && target.endsWith('.html')) {
        assert.ok(ids(target === `${f}.html` ? html : read(target)).has(hash), `${f}: no #${hash} in ${target}`)
      }
    }
  }
})

test('.md links become .html and external links are left alone', () => {
  const html = render('[a](quickstart.md) [b](how-it-works.md#what-is-read) [c](https://example.com/x.md) [d](#top)')
  assert.match(html, /href="quickstart\.html"/)
  assert.match(html, /href="how-it-works\.html#what-is-read"/)
  assert.match(html, /href="https:\/\/example\.com\/x\.md"/)
  assert.match(html, /href="#top"/)
})

test('the live demo is bundled, uses relative paths and carries no real data', () => {
  assert.ok(fs.existsSync(path.join(tmp, 'demo', 'index.html')), 'run npm run build:demo first')
  const demo = read('demo/index.html')
  assert.doesNotMatch(demo, /(?:src|href)="\/(?!\/)/, 'absolute path would break under /solutions/tokentab/demo/')
  for (const f of ['data.json', 'overrides.json']) assert.ok(!fs.existsSync(path.join(tmp, 'demo', f)), f)
})

test('nothing private is in the site', () => {
  const files = []
  const walk = d => fs.readdirSync(d, { withFileTypes: true }).forEach(e => (e.isDirectory() ? walk(path.join(d, e.name)) : files.push(path.join(d, e.name))))
  walk(tmp)
  // Patterns, not names, so this file itself carries nothing private. Extra names to look for can be listed (one per
  // line) in the git-ignored tests/.private-strings.
  const patterns = [
    /\.tail[0-9a-f]{4,}\.ts\.net/i,          // a real tailnet name (docs only use example.ts.net)
    /[\w.+-]+@(?!users\.noreply\.github\.com)[\w-]+\.(com|net|org|me|io)\b/i,   // an email address
    /\/home\/(?!me\/|user\/|\$)[a-z][\w-]*\//,    // a real home directory
    /C:\\Users\\(?!me\\|user\\)[A-Za-z_]+/,
  ]
  const extra = fs.existsSync(new URL('./.private-strings', import.meta.url))
    ? fs.readFileSync(new URL('./.private-strings', import.meta.url), 'utf8').split('\n').map(l => l.trim()).filter(Boolean)
    : []
  for (const f of files.filter(f => /\.(html|js|css|json|svg|txt)$/.test(f))) {
    const text = fs.readFileSync(f, 'utf8').replace(/git@[\w.-]+/g, '')   // git@host:owner/repo is a remote URL, not an email
    for (const re of patterns) assert.ok(!re.test(text), `${path.relative(tmp, f)} matches ${re}`)
    for (const n of extra) assert.ok(!text.includes(n), `${path.relative(tmp, f)} contains a private string`)
  }
})

test('the repo name and image name are consistent across the docs', () => {
  for (const [f] of PAGES) {
    const html = read(`${f}.html`)
    assert.doesNotMatch(html, /agent-spending|Agent Spending/i, f)
  }
})

test.after(() => fs.rmSync(tmp, { recursive: true, force: true }))
