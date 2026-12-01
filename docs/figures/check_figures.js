// Lint the block diagrams after rendering them in Chromium (Playwright):
//   node check_figures.js [--png outdir] fig1.svg fig2.svg ...
// Checks, using real text extents measured by the browser:
//   1. every wire end lies on a block / pin / flag edge or on another wire (no dangling lines)
//   2. no wire runs through a block
//   3. no label overlaps another label, a wire or a block it does not belong to
//   4. block text stays inside its block; everything stays inside the canvas
// Exit code 1 if any figure has a problem.
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');

const args = process.argv.slice(2);
let pngDir = null;
if (args[0] === '--png') { pngDir = args[1]; args.splice(0, 2); }

function analyse() {
  const svg = document.querySelector('svg');
  const W = +svg.getAttribute('width'), H = +svg.getAttribute('height');
  const issues = [];
  const boxes = [...svg.querySelectorAll('[data-box]')].map(e => {
    let x, y, w, h;
    if (e.dataset.bbox) [x, y, w, h] = e.dataset.bbox.split(',').map(Number);
    else ({ x, y, width: w, height: h } = e.getBBox());
    return { id: e.dataset.box, x, y, w, h, term: !!e.dataset.term };
  });
  const wires = [...svg.querySelectorAll('[data-wire]')].map(e => ({
    id: e.dataset.wire, pts: e.dataset.pts.split(' ').map(p => p.split(',').map(Number)) }));
  const texts = [...svg.querySelectorAll('text')].map(e => {
    const b = e.getBBox();
    return { owner: e.dataset.owner || '', s: e.textContent, x: b.x, y: b.y + b.height * 0.12,
             w: b.width, h: b.height * 0.76 };
  }).filter(t => t.s.trim());
  const inter = (a, b, m = 0) => a.x + m < b.x + b.w && b.x + m < a.x + a.w && a.y + m < b.y + b.h && b.y + m < a.y + a.h;
  const inside = (a, b, m = 0.5) => a.x >= b.x - m && a.y >= b.y - m && a.x + a.w <= b.x + b.w + m && a.y + a.h <= b.y + b.h + m;
  const segs = [];
  for (const w of wires) for (let i = 0; i + 1 < w.pts.length; i++) segs.push({ id: w.id, a: w.pts[i], b: w.pts[i + 1] });
  const segRect = s => ({ x: Math.min(s.a[0], s.b[0]) - 0.6, y: Math.min(s.a[1], s.b[1]) - 0.6,
                          w: Math.abs(s.a[0] - s.b[0]) + 1.2, h: Math.abs(s.a[1] - s.b[1]) + 1.2 });
  const onEdge = (p, r) => {
    const [x, y] = p, e = 0.75;
    const inX = x >= r.x - e && x <= r.x + r.w + e, inY = y >= r.y - e && y <= r.y + r.h + e;
    return (inY && (Math.abs(x - r.x) < e || Math.abs(x - r.x - r.w) < e)) ||
           (inX && (Math.abs(y - r.y) < e || Math.abs(y - r.y - r.h) < e));
  };
  const onSeg = (p, s) => {
    const [x, y] = p, [x1, y1] = s.a, [x2, y2] = s.b;
    return (Math.abs(x1 - x2) < 0.01 && Math.abs(x - x1) < 0.6 && y >= Math.min(y1, y2) - 0.6 && y <= Math.max(y1, y2) + 0.6) ||
           (Math.abs(y1 - y2) < 0.01 && Math.abs(y - y1) < 0.6 && x >= Math.min(x1, x2) - 0.6 && x <= Math.max(x1, x2) + 0.6);
  };
  // 1. wire ends
  for (const w of wires) for (const p of [w.pts[0], w.pts[w.pts.length - 1]]) {
    const ok = boxes.some(b => onEdge(p, b)) || segs.some(s => s.id !== w.id && onSeg(p, s));
    if (!ok) issues.push(`dangling wire end ${w.id} at (${p})`);
  }
  // 2. wires through blocks
  for (const s of segs) for (const b of boxes) {
    const r = { x: b.x + 1.5, y: b.y + 1.5, w: b.w - 3, h: b.h - 3 };
    if (r.w > 0 && r.h > 0 && inter(segRect(s), r)) issues.push(`wire ${s.id} crosses block ${b.id}`);
  }
  // 3/4. labels
  for (let i = 0; i < texts.length; i++) {
    const t = texts[i];
    if (t.x < 0 || t.y < 0 || t.x + t.w > W || t.y + t.h > H) issues.push(`text outside canvas: "${t.s}"`);
    const own = boxes.find(b => b.id === t.owner);
    if (own && !own.term && !inside(t, own, 1)) issues.push(`text "${t.s}" spills out of its block`);
    for (const b of boxes) {
      if (b.id === t.owner) continue;
      if (inter(t, b, 0.5)) issues.push(`text "${t.s}" overlaps block ${b.id}`);
    }
    for (const s of segs) {
      if (inter(t, segRect(s), 0.3)) issues.push(`text "${t.s}" overlaps wire ${s.id}`);
    }
    for (let j = i + 1; j < texts.length; j++) {
      const u = texts[j];
      if (t.owner && t.owner === u.owner && own) continue;   // lines of one block label
      if (inter(t, u, 0.5)) issues.push(`text "${t.s}" overlaps text "${u.s}"`);
    }
  }
  return [...new Set(issues)];
}

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ deviceScaleFactor: 1.5 });
  let bad = 0;
  for (const f of args) {
    const svg = fs.readFileSync(f, 'utf8').replace(/<\?xml[^>]*>/, '');
    const m = svg.match(/viewBox="[\d.\-]+ [\d.\-]+ ([\d.]+) ([\d.]+)"/);
    const w = Math.ceil(+m[1]), h = Math.ceil(+m[2]);
    await p.setViewportSize({ width: w, height: h });
    await p.setContent(`<html><body style="margin:0;background:#fff">${svg}</body></html>`);
    await p.evaluate(() => document.fonts.ready);
    if (svg.includes('data-wire') || svg.includes('data-box')) {
      const issues = await p.evaluate(analyse);
      if (issues.length) { bad++; console.log(`✗ ${path.basename(f)}`); issues.forEach(i => console.log('   ' + i)); }
      else console.log(`✓ ${path.basename(f)}`);
    }
    if (pngDir) await p.screenshot({ path: path.join(pngDir, path.basename(f).replace(/\.svg$/, '.png')), clip: { x: 0, y: 0, width: w, height: h } });
  }
  await b.close();
  process.exit(bad ? 1 : 0);
})();
