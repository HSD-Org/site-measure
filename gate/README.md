# SyncedOffice frontend gate and preflight, v1.2

Built and tested on 24 November 2026, after two site previews scored 1, 1, 0.96 and 1 in Lighthouse
while being unstyled text. Scores measure speed and accessibility. They cannot tell whether a page is finished.

## What is here

| File | Runs where | What it does |
| --- | --- | --- |
| `gate/frontend_gate.cjs` | CI on a Linux runner (Node 20+, Playwright, axe-core). Never on the shared desktop. | Opens each page at 375, 768 and 1440 px and runs 20 checks. Writes a report and full-page screenshots. |
| `gate/selftest.cjs` | CI | Proves every check both ways on the pages in `fixtures/`. |
| `preflight/frontend_preflight.py` | Anywhere with Python 3, the desktop included. No Node, no browser. | Eight source checks: draft markers, raw colour codes, images without text, and so on. |
| `contracts/frontend-gate-report.schema.json`, `tools/check_report.py` | Anywhere with Python 3 and `jsonschema` | The report's contract. A report cannot say "passed" while it lists a finding or a skipped check. |

## Run

    npm ci                      # installs axe-core only; Playwright comes from the CI image or `npx playwright install chromium`
    node gate/frontend_gate.cjs --url https://preview.example --paths /,/about --surface marketing --out gate-out
    node gate/frontend_gate.cjs --url https://example.com --expect-text "Words only the real site has"
    node gate/frontend_gate.cjs --list-checks
    python preflight/frontend_preflight.py ./dist
    python tools/check_report.py gate-out/frontend-gate-report.json

Exit codes, both tools: 0 pass, 2 findings, 1 the tool itself failed. The gate also returns 3 when nothing was found
but a check was skipped. Only 0 is a pass.

## The 20 gate checks

- C0 to C4: the page loads, logs no errors, has no failed requests, does not scroll sideways, and has no serious or
  critical accessibility finding (axe, WCAG 2.2 AA).
- C5: no draft markers or filler text. C6: a real stylesheet. C7: menu labels are short labels, not page titles.
- C8: no heading with nothing under it. C9: the page has text and is not a redirect stub. C10: expected words are present.
- M1 to M4, marketing pages only: a picture or illustration, a button-styled call to action near the top,
  at least three surface colours, and a multi-column section on desktop.
- S1 to S3: title, description, one h1, language, viewport, canonical; valid structured data; an llms.txt.
- S4: every page names an icon and an apple-touch-icon, and those files and /favicon.ico answer as images.
- S5: a made-up address answers 404. Cloudflare Pages without a 404.html answers every address with the home page.

Surfaces: `marketing` runs everything, `article` skips M1 to M4 and the menu requirement, `app` skips M and S checks.

## Self-tests, as run on 24 November 2026

- Gate: the finished page passes at three widths; 20 broken pages are each caught by the named check. With each of the
  18 checks switched off in turn (`GATE_DISABLE=C6 node gate/selftest.cjs`), the self-test went red 18 times out of 18.
- Preflight: 25 cases green; with each of the 8 rules switched off in turn, the self-test went red 8 times out of 8.
- Report checker: 10 cases green.

## Limits

- M1 to M4 and C6 to C8 are thresholds. They catch a page nobody designed. They do not prove a page is well designed.
  That still needs a person or a reviewing session looking at the screenshots against a rubric.
- The gate does not run Lighthouse, visual diffs or keyboard-walk tests. The site kit's own Lighthouse CI stays.
- axe-core is MPL-2.0. It is a CI tool here and is not shipped inside any product.

## Changes in v1.1 (25 Nov 2026)

- C7 no longer reads call, email or text buttons (`tel:`, `mailto:`, `sms:` links) in the header as menu labels. Found on the first real use, the Headstart home-page directions: a "Call (214) ..." button was flagged as a page title. The good fixture now carries such a button, so the self-test proves the fix, and switching C7 off still turns the self-test red.

## Changes in v1.2 (26 Nov 2026, SO-D511)

- S4 and S5 are new. Found on the live sites: no favicon was ever shipped, so browsers kept an old icon, and the
  host answered every unknown address (including the old cPanel page /cgi-sys/defaultwebpage.cgi) with the home page.
- The favicon standard's tools (make_favicons.cjs, apply_favicons.py) build and place the icon set, the 404 page,
  the /cgi-sys redirect and the icon cache rules. A site cannot pass v1.2 without them.
- Self-test on 26 Nov: the finished page passes; 23 broken pages are each caught by the named check, including
  the Headstart case (icons gone, host in single-page mode: S4 and S5). With each of the 20 checks switched off in
  turn, the self-test went red 20 times out of 20. The report contract gained site.icons and site.unknown_address_status.
