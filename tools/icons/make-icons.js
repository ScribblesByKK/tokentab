#!/usr/bin/env node
// Renders Tokentab's icon assets from one drawing: an amber spend gauge on a dark plate.
//
// Usage: cd tools/icons && npm ci && node make-icons.js ../../public/icons
// Writes tokentab.svg (master + favicon), PNGs at 16..512, apple-touch-icon.png and a PNG-in-ICO favicon.ico.
// Small sizes (<= 24 px) drop the shading and use a heavier gauge so the mark stays legible.
'use strict';
const fs = require('fs');
const path = require('path');
const { Resvg } = require('@resvg/resvg-js');

// Tokentab icon: a dark plate with an amber spend gauge, the needle end a bright token dot.
// Palette follows the dashboard's own stone + amber, not any other product's.
const polar = (r, deg) => [24 + r * Math.cos((deg * Math.PI) / 180), 24 + r * Math.sin((deg * Math.PI) / 180)];
const f2 = (n) => +n.toFixed(2);

// `bleed` draws the full-square version phones want (they cut their own shape), with the gauge at that scale.
function svg({ small = false, bleed = 0 } = {}) {
  const R = small ? 13.5 : 14, W = small ? 7 : 5.4;      // gauge radius and stroke
  const start = 135, sweep = 270, fill = 0.7;              // gauge runs 135deg -> 405deg, 70% full
  const arc = (from, to) => {
    const [x0, y0] = polar(R, from), [x1, y1] = polar(R, to);
    return `M${f2(x0)} ${f2(y0)} A${R} ${R} 0 ${to - from > 180 ? 1 : 0} 1 ${f2(x1)} ${f2(y1)}`;
  };
  const endDeg = start + sweep * fill, [ex, ey] = polar(R, endDeg);
  const detail = !small;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" width="48" height="48"><defs>
  <linearGradient id="plate" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2b2521"/><stop offset="1" stop-color="#12100e"/></linearGradient>
  <linearGradient id="amber" x1="8" y1="40" x2="40" y2="8" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#ea580c"/><stop offset="0.55" stop-color="#f59e0b"/><stop offset="1" stop-color="#fcd34d"/></linearGradient>
  <radialGradient id="dot" cx="${f2(ex - 1)}" cy="${f2(ey - 1.2)}" r="4.6" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#fffbeb"/><stop offset="0.6" stop-color="#fde68a"/><stop offset="1" stop-color="#f59e0b"/></radialGradient>
  <filter id="glow" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="1.6"/></filter>
  <filter id="drop" x="-20%" y="-20%" width="140%" height="150%" color-interpolation-filters="sRGB"><feGaussianBlur in="SourceAlpha" stdDeviation="0.8"/><feOffset dy="1"/><feComponentTransfer><feFuncA type="linear" slope="0.35"/></feComponentTransfer><feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter>
  </defs>
  ${bleed
    // The gauge is open at the bottom, so its middle is at y=21.95: move that to the centre of the square.
    ? `<rect width="48" height="48" fill="url(#plate)"/><g transform="translate(${f2(24 - 24 * bleed)} ${f2(24 - 21.95 * bleed)}) scale(${bleed})">`
    : `<rect x="2.5" y="2.5" width="43" height="43" rx="${small ? 10 : 11}" fill="url(#plate)"${detail ? ' filter="url(#drop)"' : ''}/>${detail ? `
  <rect x="3" y="3" width="42" height="42" rx="10.5" fill="none" stroke="#fff" stroke-opacity="0.09"/>` : ''}`}
  <path d="${arc(start, start + sweep)}" fill="none" stroke="#3b342e" stroke-width="${W}" stroke-linecap="round"/>
  <path d="${arc(start, endDeg)}" fill="none" stroke="url(#amber)" stroke-width="${W}" stroke-linecap="round"/>${detail ? `
  <circle cx="${f2(ex)}" cy="${f2(ey)}" r="4.2" fill="#f59e0b" opacity="0.55" filter="url(#glow)"/>` : ''}
  <circle cx="${f2(ex)}" cy="${f2(ey)}" r="${small ? 4.3 : 3.5}" fill="url(#dot)"/>${bleed ? '</g>' : ''}
</svg>
`;
}

const png = (s, size) => new Resvg(s, { fitTo: { mode: 'width', value: size } }).render().asPng();

function ico(entries) { // PNG-in-ICO (Vista+): [{size, data}]
  const head = Buffer.alloc(6); head.writeUInt16LE(1, 2); head.writeUInt16LE(entries.length, 4);
  let offset = 6 + 16 * entries.length;
  const dirs = entries.map(({ size, data }) => {
    const d = Buffer.alloc(16);
    d[0] = size >= 256 ? 0 : size; d[1] = size >= 256 ? 0 : size; d.writeUInt16LE(1, 4); d.writeUInt16LE(32, 6);
    d.writeUInt32LE(data.length, 8); d.writeUInt32LE(offset, 12); offset += data.length; return d;
  });
  return Buffer.concat([head, ...dirs, ...entries.map((e) => e.data)]);
}

const out = path.resolve(process.argv[2] || 'icons');
fs.mkdirSync(out, { recursive: true });
const full = svg(), small = svg({ small: true });
fs.writeFileSync(path.join(out, 'tokentab.svg'), full);
for (const s of [16, 24, 32, 48, 64, 128, 192, 256, 512]) {
  fs.writeFileSync(path.join(out, `tokentab-${s}.png`), png(s <= 24 ? small : full, s));
}
fs.writeFileSync(path.join(out, 'tokentab-maskable-512.png'), png(svg({ bleed: 0.9 }), 512)); // Android keeps a circle of radius 19.2
fs.writeFileSync(path.join(out, 'apple-touch-icon.png'), png(svg({ bleed: 1 }), 180));       // iOS only rounds the corners
fs.writeFileSync(path.join(out, 'favicon.ico'), ico([16, 24, 32, 48, 64, 256].map((size) => ({ size, data: png(size <= 24 ? small : full, size) }))));
console.log(`wrote icon set to ${out}`);
