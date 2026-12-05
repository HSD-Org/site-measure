#!/usr/bin/env node
// Self-test for the frontend gate. Every check is proven both ways:
// a finished page passes, and a page broken in one named way is caught by the named check.
// GATE_DISABLE=<id> switches that check off; the self-test must then go red.
'use strict';
const fs = require('fs'); const os = require('os'); const path = require('path'); const http = require('http');
const { runGate, CHECKS } = require('./frontend_gate.cjs');

const FIX = path.join(__dirname, '..', 'fixtures');
const good = fs.readFileSync(path.join(FIX, 'good', 'index.html'), 'utf8');
const llms = fs.readFileSync(path.join(FIX, 'good', 'llms.txt'), 'utf8');
const disable = (process.env.GATE_DISABLE || '').split(',').filter(Boolean);

const TYPES = { '.html': 'text/html; charset=utf-8', '.css': 'text/css', '.svg': 'image/svg+xml', '.ico': 'image/x-icon', '.png': 'image/png' };
// spa: answer a missing address with the home page and 200, as Cloudflare Pages does for a site without a 404.html.
function serve(dir, spa = false) {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const p = decodeURIComponent(req.url.split('?')[0]);
      let file = path.join(dir, p.endsWith('/') ? p + 'index.html' : p);
      if (!file.startsWith(dir) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
        if (!spa) { res.writeHead(404, { 'content-type': 'text/html' }); res.end('<html><body>not found</body></html>'); return; }
        file = path.join(dir, 'index.html');
      }
      const type = TYPES[path.extname(file)] || 'text/plain; charset=utf-8';
      res.writeHead(200, { 'content-type': type }); res.end(fs.readFileSync(file));
    });
    srv.listen(0, '127.0.0.1', () => resolve({ url: 'http://127.0.0.1:' + srv.address().port, close: () => new Promise((r) => srv.close(r)) }));
  });
}
function variant(name, html, withLlms = true, drop = []) {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'gate-' + name + '-'));
  for (const f of fs.readdirSync(path.join(FIX, 'good'))) if (f !== 'index.html' && f !== 'llms.txt' && !drop.includes(f)) fs.copyFileSync(path.join(FIX, 'good', f), path.join(d, f));
  fs.writeFileSync(path.join(d, 'index.html'), html); if (withLlms) fs.writeFileSync(path.join(d, 'llms.txt'), llms); return d;
}
function mutate(from, to) {
  const out = typeof from === 'string' ? good.split(from).join(to) : good.replace(from, to);
  if (out === good) throw new Error('mutation did not apply: ' + String(from).slice(0, 60)); return out;
}

const cases = [
  { name: 'unstyled page, shaped like the 24 Nov Headstart preview', dir: path.join(FIX, 'unstyled'), expect: ['C6', 'C7', 'C8', 'M1', 'M2', 'M3', 'M4', 'S1', 'S2', 'S3', 'S4'] },
  { name: 'draft-marked page', dir: path.join(FIX, 'draft'), expect: ['C5'] },
  { name: 'stylesheet removed', html: () => mutate(/<style>[\s\S]*?<\/style>/, ''), expect: ['C6'] },
  { name: 'draft marker in a heading', html: () => mutate('<h2 id="what">What we do</h2>', '<h2 id="what">[DRAFT] What we do</h2>'), expect: ['C5'] },
  { name: 'page title used as a menu label', html: () => mutate('>Services</a>', '>Affordable SEO &amp; Marketing Services | (214) 555-0182 | Example</a>'), expect: ['C7'] },
  { name: 'illustration removed', html: () => mutate(/<svg class="art"[\s\S]*?<\/svg>/, ''), expect: ['M1'] },
  { name: 'buttons turned into plain links', html: () => mutate('class="btn"', 'class="plain"'), expect: ['M2'] },
  { name: 'element wider than the screen', html: () => mutate('<main>', '<main><div style="width:1800px;height:10px"></div>'), viewports: [375, 1440], expect: ['C3'] },
  { name: 'image without a text alternative', html: () => mutate('<a class="btn" href="/contact">Book a call</a>', '<a class="btn" href="/contact">Book a call</a><img src="data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA=" width="80" height="80">'), expect: ['C4'] },
  { name: 'structured data removed', html: () => mutate(/<script type="application\/ld\+json">[\s\S]*?<\/script>/, ''), expect: ['S2'] },
  { name: 'llms.txt missing', html: () => good, noLlms: true, expect: ['S3'] },
  { name: 'script logs an error', html: () => mutate('</body>', '<script>console.error("boom")</script></body>'), expect: ['C1'] },
  { name: 'heading with nothing under it', html: () => mutate('<h2 id="what">', '<h2>Why choose us</h2><h2 id="what">'), expect: ['C8'] },
  { name: 'hosting default stub, like the cPanel page', html: () => '<!doctype html><html><head><meta http-equiv="refresh" content="0;url=/cgi-sys/defaultwebpage.cgi"></head><body></body></html>', expect: ['C9'] },
  { name: 'three-column grid made single column', html: () => mutate('.grid{display:grid;grid-template-columns:repeat(3,1fr);', '.grid{display:block;'), expect: ['M4'] },
  { name: 'coloured bands removed', html: () => mutate('.band{background:var(--band);', '.band{background:transparent;').split('footer{background:var(--foot);color:var(--foot-ink);').join('footer{background:transparent;color:var(--ink);').split('footer a{color:var(--foot-ink)}').join('footer a{color:var(--ink)}'), expect: ['M3'] },
  { name: 'keyword-stuffed title', html: () => mutate('<title>Northfield Studio: marketing that pays for itself</title>', '<title>Top SEO | Small Business SEO | (214) 555-0182</title>'), expect: ['S1'] },
  { name: 'missing stylesheet file', html: () => mutate('</head>', '<link rel="stylesheet" href="/missing.css"></head>'), expect: ['C2'] },
  { name: 'page that does not exist', html: () => good, paths: ['/nope'], expect: ['C0'] },
  { name: 'expected words absent', html: () => good, expectText: 'Zebra crossing', expect: ['C10'] },
  { name: 'icon links taken out of the head', html: () => mutate(/<link rel="icon"[^>]*>\s*<link rel="icon"[^>]*>\s*<link rel="apple-touch-icon"[^>]*>/, ''), expect: ['S4'] },
  { name: 'icon files gone, host answers with the home page (the 26 Nov Headstart case)', html: () => good, drop: ['favicon.ico', 'favicon.svg', 'apple-touch-icon.png'], spa: true, expect: ['S4', 'S5'] },
  { name: 'site without a 404 page on a host in single-page mode', html: () => good, spa: true, expect: ['S5'] },
];

(async () => {
  const { chromium } = require('playwright');
  const browser = await chromium.launch();
  let failures = 0, ran = 0;
  const covered = new Set();
  const say = (ok, msg) => { console.log((ok ? 'ok   ' : 'FAIL ') + msg); if (!ok) failures++; };
  try {
    if (!disable.length) {
      const s = await serve(path.join(FIX, 'good'));
      const r = await runGate({ url: s.url, surface: 'marketing', out: path.join(os.tmpdir(), 'gate-good-out') }, { browser });
      await s.close(); ran++;
      say(r.passed && r.findings.length === 0, 'finished page passes at 375, 768 and 1440' + (r.findings.length ? ': ' + JSON.stringify(r.findings) : ''));
      const shots = r.pages.filter((p) => p.screenshot && fs.existsSync(p.screenshot)).length;
      say(shots === 3, 'three screenshots written (' + shots + ')');
      const s2 = await serve(path.join(FIX, 'good'));
      const r2 = await runGate({ url: s2.url, surface: 'marketing', viewports: [1440], skip: ['S3'], out: null }, { browser });
      await s2.close();
      say(r2.passed === false && r2.findings.length === 0, 'a clean run with a check skipped is not reported as a pass');
    }
    for (const c of cases) {
      c.expect.forEach((id) => covered.add(id));
      if (disable.length && !c.expect.some((id) => disable.includes(id))) continue;
      const dir = c.dir || variant('case', c.html(), !c.noLlms, c.drop || []);
      const s = await serve(dir, !!c.spa);
      const r = await runGate({ url: s.url, surface: 'marketing', viewports: c.viewports || [1440], paths: c.paths || ['/'], expectText: c.expectText, skip: disable, out: null }, { browser });
      await s.close(); ran++;
      const got = new Set(r.findings.map((f) => f.id));
      const missing = c.expect.filter((id) => !got.has(id));
      say(missing.length === 0 && r.passed === false, c.name + ' -> ' + c.expect.join(',') + (missing.length ? '  (missing ' + missing.join(',') + '; got ' + [...got].join(',') + ')' : ''));
    }
    if (!disable.length) {
      const uncovered = Object.keys(CHECKS).filter((id) => !covered.has(id));
      say(uncovered.length === 0, 'every check has a case that trips it' + (uncovered.length ? ': uncovered ' + uncovered.join(',') : ''));
    }
  } finally { await browser.close(); }
  console.log((failures ? 'SELF-TEST RED' : 'SELF-TEST GREEN') + ': ' + ran + ' run(s), ' + failures + ' failure(s)' + (disable.length ? ', with ' + disable.join(',') + ' switched off' : ''));
  process.exit(failures ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
