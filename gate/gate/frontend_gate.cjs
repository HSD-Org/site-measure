#!/usr/bin/env node
// SyncedOffice frontend gate, v1.2 (v1.1: tel/mailto/sms buttons; v1.2: S4 icon set, S5 real 404).
// Runs in CI on a Linux runner (Node + Playwright). Never on the shared desktop.
// It answers one question per page: would a person call this page finished?
// Scores alone cannot answer that: an unstyled page scores 100 in Lighthouse.
//
// Exit codes: 0 pass, 2 findings, 3 no findings but checks were skipped, 1 the gate itself failed.
'use strict';
const fs = require('fs');
const path = require('path');

const CHECKS = {
  C0: 'page loads with a 2xx status',
  C1: 'no console errors',
  C2: 'no 5xx responses and no missing same-site assets',
  C3: 'no sideways scrolling at any width',
  C4: 'no serious or critical accessibility findings (axe, WCAG 2.2 AA)',
  C5: 'no draft markers or filler text',
  C6: 'the page has a real stylesheet',
  C7: 'menu labels are short menu labels, not page titles',
  C8: 'no heading without content under it',
  C9: 'the page has text and is not a redirect stub',
  C10: 'the expected text is on the page',
  M1: 'marketing page shows at least one picture or illustration',
  M2: 'marketing page has a button-styled call to action near the top',
  M3: 'marketing page uses at least three surface colours',
  M4: 'marketing page has a multi-column section on desktop',
  S1: 'title, description, one h1, language, viewport and canonical are set',
  S2: 'structured data is present and valid',
  S3: 'the site has an llms.txt',
  S4: 'every page names an icon and an apple-touch-icon, and the icon files and /favicon.ico answer as images',
  S5: 'an address that does not exist answers 404, not the home page',
};

const DRAFT_PATTERNS = [
  /\[DRAFT\]/, /\bDRAFT:/, /\(DRAFT\)/, /lorem ipsum/i, /\[NEEDS_COPY/, /not for publication/i, /\(placeholder\)/i,
];
const PHONE = /\(?\b\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b/;

function parseArgs(argv) {
  const o = { paths: ['/'], surface: 'marketing', viewports: [375, 768, 1440], out: './gate-out', skip: [], siteChecks: true };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i], v = argv[i + 1];
    if (a === '--url') { o.url = v; i++; }
    else if (a === '--paths') { o.paths = v.split(',').filter(Boolean); i++; }
    else if (a === '--surface') { o.surface = v; i++; }
    else if (a === '--viewports') { o.viewports = v.split(',').map(Number); i++; }
    else if (a === '--out') { o.out = v; i++; }
    else if (a === '--skip') { o.skip = v.split(',').filter(Boolean); i++; }
    else if (a === '--expect-text') { o.expectText = v; i++; }
    else if (a === '--no-site-checks') { o.siteChecks = false; }
    else if (a === '--list-checks') { o.list = true; }
    else throw new Error('unknown argument: ' + a);
  }
  return o;
}

// Runs inside the page. Returns plain measurements; all judging happens outside.
function collect() {
  const vis = (el) => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity || '1') > 0;
  };
  const alpha = (c) => {
    const m = /rgba?\(([^)]+)\)/.exec(c || ''); if (!m) return 0;
    const p = m[1].split(',').map((x) => parseFloat(x)); return p.length < 4 ? 1 : p[3];
  };
  const effBg = (el) => {
    let n = el;
    while (n && n.nodeType === 1) { const c = getComputedStyle(n).backgroundColor; if (alpha(c) > 0) return c; n = n.parentElement; }
    return 'rgb(255, 255, 255)';
  };
  const all = [...document.body.querySelectorAll('*')];
  const text = (document.body.innerText || '').trim();

  let ruleCount = 0;
  const countRules = (rules) => { for (const r of rules) { if (r.type === CSSRule.STYLE_RULE) ruleCount++; else if (r.cssRules) countRules(r.cssRules); } };
  for (const ss of document.styleSheets) { try { countRules(ss.cssRules); } catch (e) { ruleCount += 50; } }

  const navRoots = [...document.querySelectorAll('nav, header, [role="navigation"]')];
  const navLabels = [];
  const seen = new Set();
  navRoots.forEach((n) => n.querySelectorAll('a').forEach((a) => {
    if (seen.has(a)) return; seen.add(a);
    // A call, email or text button in the header is an action, not a menu label (v1.1, found on the Headstart directions).
    if (/^(tel|mailto|sms):/i.test((a.getAttribute('href') || '').trim())) return;
    const t = (a.textContent || '').replace(/\s+/g, ' ').trim(); if (t) navLabels.push(t);
  }));

  const mediaTags = new Set(['IMG', 'PICTURE', 'VIDEO', 'SVG', 'CANVAS', 'INPUT', 'BUTTON', 'IFRAME']);
  const bears = (el) => {
    if (mediaTags.has(el.tagName.toUpperCase())) return true;
    for (const c of el.childNodes) if (c.nodeType === 3 && c.textContent.trim()) return true;
    return false;
  };
  const level = (h) => +h.tagName[1];
  const emptyHeadings = [];
  all.forEach((h, i) => {
    if (!/^H[2-4]$/.test(h.tagName) || !vis(h)) return;
    for (let j = i + 1; j < all.length; j++) {
      const e = all[j];
      if (h.contains(e) || !vis(e) || !bears(e)) continue;
      if (/^H[1-6]$/.test(e.tagName) && level(e) <= level(h)) emptyHeadings.push((h.textContent || '').trim().slice(0, 60));
      break;
    }
  });

  let media = 0;
  all.forEach((el) => {
    if (!vis(el)) return; const r = el.getBoundingClientRect(); const tag = el.tagName.toUpperCase();
    if (['IMG', 'VIDEO', 'SVG', 'CANVAS', 'PICTURE'].includes(tag) && r.width >= 64 && r.height >= 64) media++;
    else if (getComputedStyle(el).backgroundImage !== 'none' && r.width >= 200 && r.height >= 100) media++;
  });

  let cta = 0;
  document.querySelectorAll('a, button, [role="button"], input[type="submit"]').forEach((el) => {
    if (!vis(el)) return; const r = el.getBoundingClientRect(); if (r.top > window.innerHeight * 2) return;
    const s = getComputedStyle(el); if (alpha(s.backgroundColor) === 0) return;
    const parentBg = el.parentElement ? effBg(el.parentElement) : 'rgb(255, 255, 255)';
    const padY = parseFloat(s.paddingTop) + parseFloat(s.paddingBottom), padX = parseFloat(s.paddingLeft) + parseFloat(s.paddingRight);
    if (s.backgroundColor !== parentBg && padY >= 8 && padX >= 16) cta++;
  });

  const surfaces = new Set([effBg(document.body)]);
  all.forEach((el) => {
    if (!vis(el)) return; const r = el.getBoundingClientRect(); if (r.width * r.height < 3000) return;
    const c = getComputedStyle(el).backgroundColor; if (alpha(c) > 0) surfaces.add(c);
  });

  let multiColumn = false;
  for (const el of all) {
    if (multiColumn) break;
    if (el.closest('nav, header, footer') || !vis(el)) continue;
    const kids = [...el.children].filter((k) => { if (!vis(k)) return false; const r = k.getBoundingClientRect(); return r.width >= 120 && r.height >= 40; });
    for (let a = 0; a < kids.length && !multiColumn; a++) for (let b = a + 1; b < kids.length; b++) {
      const ra = kids[a].getBoundingClientRect(), rb = kids[b].getBoundingClientRect();
      if (Math.abs(ra.top - rb.top) < Math.min(ra.height, rb.height) / 2 && Math.abs(ra.left - rb.left) >= 100) { multiColumn = true; break; }
    }
  }

  const iconLinks = [...document.querySelectorAll('link[rel][href]')].filter((l) => /icon/i.test(l.getAttribute('rel'))).map((l) => ({ rel: l.getAttribute('rel').toLowerCase().trim(), href: l.href }));
  const jsonLd = [...document.querySelectorAll('script[type="application/ld+json"]')].map((s) => s.textContent || '');
  const meta = (n) => { const m = document.querySelector('meta[name="' + n + '"]'); return m ? (m.getAttribute('content') || '') : null; };
  return {
    text_length: text.length, text, title: document.title || '', description: meta('description'), viewport_meta: meta('viewport') !== null,
    lang: document.documentElement.getAttribute('lang') || '', canonical: !!document.querySelector('link[rel="canonical"][href]'),
    h1_count: document.querySelectorAll('h1').length, meta_refresh: !!document.querySelector('meta[http-equiv="refresh" i]'),
    css_rules: ruleCount, has_nav: navRoots.length > 0, nav_labels: navLabels, empty_headings: emptyHeadings, media, cta,
    surface_colours: surfaces.size, multi_column: multiColumn, json_ld: jsonLd, icon_links: iconLinks,
    overflow_px: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
  };
}

function judge(m, ctx) {
  const f = []; const add = (id, detail) => f.push({ id, path: ctx.path, viewport: ctx.viewport, detail });
  const marketing = ctx.surface === 'marketing'; const content = marketing || ctx.surface === 'article';
  if (m.overflow_px > 1) add('C3', 'page is ' + m.overflow_px + ' px wider than the screen');
  const drafts = DRAFT_PATTERNS.filter((p) => p.test(m.text) || p.test(m.title));
  if (drafts.length) add('C5', 'draft or filler text found, ' + drafts.reduce((n, p) => n + (m.text.match(new RegExp(p.source, p.flags + 'g')) || []).length, 0) + ' place(s)');
  if (m.css_rules < 20) add('C6', 'only ' + m.css_rules + ' style rules; the page is not styled');
  if (ctx.surface !== 'article' && (!m.has_nav || m.nav_labels.length < 2)) add('C7', 'no menu found');
  const bad = m.nav_labels.filter((t) => t.length > 28 || t.includes('|') || PHONE.test(t));
  if (bad.length) add('C7', bad.length + ' menu label(s) read like page titles, e.g. "' + bad[0].slice(0, 70) + '"');
  if (m.empty_headings.length) add('C8', m.empty_headings.length + ' heading(s) with nothing under them, e.g. "' + m.empty_headings[0] + '"');
  if (m.meta_refresh) add('C9', 'the page is a redirect stub (meta refresh)');
  if (content && m.text_length < 200) add('C9', 'only ' + m.text_length + ' characters of text');
  if (ctx.expectText && !m.text.includes(ctx.expectText)) add('C10', 'expected text not found: "' + ctx.expectText + '"');
  if (marketing) {
    if (m.media < 1) add('M1', 'no picture or illustration on the page');
    if (m.cta < 1) add('M2', 'no button-styled call to action near the top');
    if (m.surface_colours < 3) add('M3', 'only ' + m.surface_colours + ' surface colour(s)');
    if (ctx.viewport >= 1024 && !m.multi_column) add('M4', 'every section is a single column on desktop');
  }
  if (content) {
    const s1 = [];
    if (m.title.length < 10 || m.title.length > 65) s1.push('title length ' + m.title.length);
    if ((m.title.match(/\|/g) || []).length > 1 || PHONE.test(m.title)) s1.push('title is stuffed with keywords or a phone number');
    if (m.description === null || m.description.length < 50 || m.description.length > 170) s1.push('meta description missing or wrong length');
    if (m.h1_count !== 1) s1.push(m.h1_count + ' h1 headings');
    if (!m.lang) s1.push('no language'); if (!m.viewport_meta) s1.push('no viewport'); if (!m.canonical) s1.push('no canonical link');
    if (s1.length) add('S1', s1.join('; '));
    let ok = m.json_ld.length > 0;
    for (const raw of m.json_ld) { try { const j = JSON.parse(raw); if (!j['@context'] || !(j['@type'] || j['@graph'])) ok = false; } catch (e) { ok = false; } }
    if (!ok) add('S2', m.json_ld.length ? 'structured data does not parse or lacks @context and @type' : 'no structured data');
    const rels = (m.icon_links || []).map((l) => l.rel);
    const s4 = [];
    if (!rels.some((r) => /(^|\s)icon(\s|$)/.test(r))) s4.push('no icon link');
    if (!rels.includes('apple-touch-icon')) s4.push('no apple-touch-icon link');
    if (s4.length) add('S4', s4.join('; ') + ' in the page head (browsers then show an old cached icon or a blank one)');
  }
  return f;
}

async function runGate(opts, shared) {
  const { chromium } = require('playwright');
  const axeSource = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
  const o = Object.assign({ paths: ['/'], surface: 'marketing', viewports: [375, 768, 1440], skip: [], siteChecks: true }, opts);
  for (const id of o.skip) if (!CHECKS[id]) throw new Error('unknown check id: ' + id);
  if (!['marketing', 'article', 'app'].includes(o.surface)) throw new Error('unknown surface: ' + o.surface);
  const base = o.url.replace(/\/$/, '');
  const browser = (shared && shared.browser) || await chromium.launch();
  const report = { schema: 'so-frontend-gate/1', generated_utc: new Date().toISOString(), base_url: base, surface: o.surface,
    viewports: o.viewports, pages: [], site: {}, skipped_checks: [...o.skip].sort(), findings: [], passed: false };
  if (o.out) fs.mkdirSync(o.out, { recursive: true });
  try {
    for (const p of o.paths) for (const w of o.viewports) {
      const context = await browser.newContext({ viewport: { width: w, height: w < 500 ? 812 : w < 1000 ? 1024 : 900 }, reducedMotion: 'reduce' });
      const page = await context.newPage();
      const consoleErrors = [], badResponses = [];
      page.on('console', (msg) => { if (msg.type() === 'error' && !/Failed to load resource/.test(msg.text())) consoleErrors.push(msg.text().slice(0, 200)); });
      page.on('pageerror', (err) => consoleErrors.push(String(err.message).slice(0, 200)));
      page.on('response', (res) => {
        const u = res.url(), st = res.status();
        if (st >= 500 || (st >= 400 && u.startsWith(base) && res.request().resourceType() !== 'document')) badResponses.push(st + ' ' + u.slice(base.length).slice(0, 120));
      });
      const ctx = { path: p, viewport: w, surface: o.surface, expectText: o.expectText };
      const add = (id, detail) => report.findings.push({ id, path: p, viewport: w, detail });
      let res = null;
      try { res = await page.goto(base + p, { waitUntil: 'load', timeout: 30000 }); } catch (e) { add('C0', 'did not load: ' + String(e.message).split('\n')[0]); }
      try { await page.waitForLoadState('networkidle', { timeout: 8000 }); } catch (e) { /* busy pages are judged as they stand */ }
      const entry = { path: p, viewport: w, status: res ? res.status() : 0 };
      if (res && res.status() >= 400) add('C0', 'status ' + res.status());
      const landed = new URL(page.url()).pathname.replace(/\/$/, '') || '/';
      const wanted = p.replace(/\/$/, '') || '/';
      if (landed !== wanted) add('C9', 'the page sent the visitor on to ' + landed);
      let m = null;
      for (let attempt = 0; attempt < 3 && !m; attempt++) { try { m = await page.evaluate(collect); } catch (e) { await page.waitForTimeout(400); } }
      if (m) {
        report.findings.push(...judge(m, ctx));
        if (consoleErrors.length) add('C1', consoleErrors.length + ' console error(s), first: ' + consoleErrors[0]);
        if (badResponses.length) add('C2', badResponses.length + ' failed request(s), first: ' + badResponses[0]);
        try {
          await page.evaluate(axeSource);
          const viol = await page.evaluate(async () => {
            const r = await window.axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] }, resultTypes: ['violations'] });
            return r.violations.filter((v) => v.impact === 'critical' || v.impact === 'serious').map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }));
          });
          entry.axe = viol;
          if (viol.length) add('C4', viol.map((v) => v.id + ' (' + v.impact + ', ' + v.nodes + ')').join(', '));
        } catch (e) { add('C4', 'the accessibility scan could not run: ' + String(e.message).split('\n')[0]); }
        delete m.text; delete m.json_ld; entry.metrics = m;
        if (o.out) {
          const shot = path.join(o.out, 'shot-' + (wanted === '/' ? 'home' : wanted.replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '')) + '-' + w + '.png');
          try { await page.screenshot({ path: shot, fullPage: true, animations: 'disabled' }); entry.screenshot = shot; } catch (e) { /* a missing picture is reported by its absence */ }
        }
      } else add('C0', 'the page could not be read');
      report.pages.push(entry);
      await context.close();
    }
    if (o.siteChecks && o.surface !== 'app') {
      const context = await browser.newContext();
      try {
        const r = await context.request.get(base + '/llms.txt', { timeout: 15000 });
        const t = r.ok() ? await r.text() : '';
        report.site.llms_txt = r.ok() && t.startsWith('# ') && t.length > 40;
      } catch (e) { report.site.llms_txt = false; }
      if (!report.site.llms_txt) report.findings.push({ id: 'S3', path: '/llms.txt', viewport: 0, detail: 'llms.txt missing or not in the expected form' });
      // S4: /favicon.ico (browsers and crawlers ask for it by name) and every same-site icon a page names must answer as an image.
      const icons = new Set([base + '/favicon.ico']);
      report.pages.forEach((pg) => ((pg.metrics && pg.metrics.icon_links) || []).forEach((l) => { if (l.href.startsWith(base + '/')) icons.add(l.href); }));
      report.site.icons = [];
      for (const u of icons) {
        let ok = false, detail = 'did not answer';
        try {
          const r = await context.request.get(u, { timeout: 15000 });
          const ct = (r.headers()['content-type'] || '').toLowerCase(); const b = await r.body();
          detail = r.status() + ' ' + (ct || 'no content type');
          ok = r.status() === 200 && /^image\//.test(ct) && b.length > 0;
          if (ok && /\/favicon\.ico(\?|$)/.test(u)) ok = (b[0] === 0 && b[1] === 0 && b[2] === 1 && b[3] === 0) || (b[0] === 0x89 && b[1] === 0x50);
        } catch (e) { /* reported below */ }
        const rel = u.slice(base.length);
        report.site.icons.push({ url: rel, ok, detail });
        if (!ok) report.findings.push({ id: 'S4', path: rel.split('?')[0], viewport: 0, detail: 'icon file missing or not an image (' + detail + ')' });
      }
      // S5: a made-up address must answer 404. Cloudflare Pages without a 404.html answers every address with the home page.
      try {
        const r = await context.request.get(base + '/so-gate-probe-' + Date.now().toString(36) + '/', { timeout: 15000, maxRedirects: 0 });
        report.site.unknown_address_status = r.status();
      } catch (e) { report.site.unknown_address_status = 0; }
      const st = report.site.unknown_address_status;
      if (st !== 404 && st !== 410) report.findings.push({ id: 'S5', path: '/so-gate-probe', viewport: 0, detail: 'an address that does not exist answers ' + st + '; add a 404.html (without one, Cloudflare Pages answers every address with the home page)' });
      await context.close();
    }
  } finally { if (!(shared && shared.browser)) await browser.close(); }
  report.findings = report.findings.filter((x) => !o.skip.includes(x.id));
  report.passed = report.findings.length === 0 && report.skipped_checks.length === 0;
  if (o.out) fs.writeFileSync(path.join(o.out, 'frontend-gate-report.json'), JSON.stringify(report, null, 2));
  return report;
}

module.exports = { runGate, CHECKS, judge };

if (require.main === module) {
  (async () => {
    let o;
    try { o = parseArgs(process.argv.slice(2)); } catch (e) { console.error(String(e.message)); process.exit(1); }
    if (o.list) { for (const [k, v] of Object.entries(CHECKS)) console.log(k + '\t' + v); process.exit(0); }
    if (!o.url) { console.error('usage: frontend_gate.cjs --url <base> [--paths /,/about] [--surface marketing|article|app] [--out dir] [--skip IDs] [--expect-text "words"]'); process.exit(1); }
    try {
      const r = await runGate(o);
      for (const x of r.findings) console.log(x.id + ' ' + x.path + ' @' + x.viewport + ': ' + x.detail);
      console.log(r.passed ? 'PASS' : r.findings.length ? 'FAIL, ' + r.findings.length + ' finding(s)' : 'NOT A PASS: checks were skipped (' + r.skipped_checks.join(',') + ')');
      process.exit(r.passed ? 0 : r.findings.length ? 2 : 3);
    } catch (e) { console.error('gate error: ' + (e && e.stack || e)); process.exit(1); }
  })();
}
