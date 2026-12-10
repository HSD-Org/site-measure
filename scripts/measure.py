#!/usr/bin/env python3
"""Daily public-page measurement (SO-D553). Standard library only.

    python3 scripts/measure.py --sites sites.json --out results/<date>.json --work work [--runs 3]

For every page in sites.json: the frontend gate v1.2 (home page as marketing, other pages as
article, as the site build does), and Lighthouse --runs times on the mobile default profile.
Writes one JSON file. A page that cannot be read is RED with its reason, never absent and never
0. Exit 1 if any page is red (after the file is written), 0 otherwise. The bars are SHADOW for
their first two weeks (SO-D398): a bar miss is recorded, it does not fail the run.

Not measured here, and recorded as "not measured" with the reason, never as a number:
- visual difference, until Lane W accepts a first baseline by pull request;
- site lead time, until each site serves a public build stamp (Lane S's P2).
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import statistics
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

GATE = Path(__file__).resolve().parent.parent / "gate" / "gate" / "frontend_gate.cjs"
CATEGORIES = ("performance", "accessibility", "best-practices", "seo")
BYTE_TYPES = ("script", "stylesheet", "image", "font")
NOISY_SPREAD = 10.0
BARS = {"performance": 85.0, "accessibility": 95.0, "best-practices": 95.0, "seo": 95.0}
LAB_BARS = {"lcp_ms": 2500.0, "cls": 0.1, "tbt_ms": 200.0}
NOT_VISUAL = "not measured: no accepted baseline yet (Lane W accepts one by pull request)"
NOT_LEAD = "not measured: the site serves no public build stamp yet (P2)"
NOT_GATE = "not measured: the gate v1.2 files are not in this repository yet (publishing them waits on the chat)"


def page_url(base: str, path: str) -> str:
    return base.rstrip("/") + "/" + path.lstrip("/")


def slug(path: str) -> str:
    s = path.strip("/").replace("/", "_")
    return s or "home"


def summarise_gate(rc: int, report_path: Path) -> dict:
    """The gate row. rc 1 or a missing or unreadable report is RED (the tool did not finish)."""
    if rc == 1:
        return {"red": "gate did not finish (exit 1)"}
    try:
        rep = json.loads(report_path.read_text(encoding="utf-8"))
        findings = rep["findings"]
        pages = rep["pages"]
        passed = rep["passed"]
        skipped = rep["skipped_checks"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return {"red": f"gate report missing or unreadable (exit {rc}): {type(e).__name__}"}
    if not pages:
        return {"red": "gate report lists no page"}
    serious = sum(1 for p in pages for v in (p.get("axe") or []) if v.get("impact") == "serious")
    critical = sum(1 for p in pages for v in (p.get("axe") or []) if v.get("impact") == "critical")
    return {
        "exit": rc,
        "passed": bool(passed) and rc == 0,
        "failed_checks": sorted({str(f.get("id")) for f in findings}),
        "skipped_checks": list(skipped),
        "axe_serious": serious,
        "axe_critical": critical,
        "bar_met": bool(passed) and rc == 0 and serious == 0 and critical == 0,
    }


def read_lhr(path: Path) -> dict | None:
    """One Lighthouse run, or None if it did not produce a complete result."""
    try:
        lhr = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if lhr.get("runtimeError"):
        return None
    cats = lhr.get("categories") or {}
    audits = lhr.get("audits") or {}
    scores = {}
    for c in CATEGORIES:
        s = (cats.get(c) or {}).get("score")
        if not isinstance(s, (int, float)):
            return None
        scores[c] = round(100.0 * s, 1)
    lab = {}
    for key, audit in (("lcp_ms", "largest-contentful-paint"), ("cls", "cumulative-layout-shift"),
                       ("tbt_ms", "total-blocking-time")):
        v = (audits.get(audit) or {}).get("numericValue")
        if not isinstance(v, (int, float)):
            return None
        lab[key] = float(v)
    items = ((audits.get("resource-summary") or {}).get("details") or {}).get("items") or []
    by_type = {i.get("resourceType"): i.get("transferSize") for i in items}
    if any(not isinstance(by_type.get(t), (int, float)) for t in BYTE_TYPES):
        return None
    return {"scores": scores, "lab": lab, "bytes": {t: int(by_type[t]) for t in BYTE_TYPES},
            "lighthouse": lhr.get("lighthouseVersion"), "agent": (lhr.get("environment") or {}).get("hostUserAgent"),
            "final_url": lhr.get("finalDisplayedUrl") or lhr.get("finalUrl")}


def summarise_lighthouse(runs: list[dict | None], wanted: int, requested: str = "") -> dict:
    ok = [r for r in runs if r is not None]
    if len(ok) < wanted:
        return {"red": f"{wanted - len(ok)} of {wanted} runs gave no complete result"}
    # W1 G2: a run that landed on another host scored that host, not the page asked for.
    want_host = urlparse(requested).hostname if requested else None
    # W1 H1: a run that recorded no final URL cannot show where it landed, so it is not read as here.
    if want_host and any(not r.get("final_url") for r in ok):
        return {"red": "a run recorded no final URL, so where it landed is unknown"}
    off = sorted({r["final_url"] for r in ok if want_host and r.get("final_url")
                  and urlparse(r["final_url"]).hostname != want_host})
    if off:
        return {"red": f"redirected to another host: {', '.join(off)}"}
    med = {c: statistics.median(r["scores"][c] for r in ok) for c in CATEGORIES}
    spread = {c: max(r["scores"][c] for r in ok) - min(r["scores"][c] for r in ok) for c in CATEGORIES}
    lab = {k: statistics.median(r["lab"][k] for r in ok) for k in LAB_BARS}
    noisy = any(v > NOISY_SPREAD for v in spread.values())
    bars = {c: med[c] >= BARS[c] for c in CATEGORIES} | {k: lab[k] <= LAB_BARS[k] for k in LAB_BARS}
    return {
        "runs": len(ok),
        "median": med,
        "spread": spread,
        "noisy": noisy,
        "lab_median": lab,
        "bytes_median": {t: int(statistics.median(r["bytes"][t] for r in ok)) for t in BYTE_TYPES},
        "bars": bars if not noisy else "noisy: spread over 10 points, bars not judged",
        "lighthouse": ok[0]["lighthouse"],
        "agent": ok[0]["agent"],
        "final_url": ok[0].get("final_url"),
    }


# A named agent: measured 6 Dec on the nine pages in sites.json, Python's default agent gets 403 on
# every one and this name gets 200 (404 on a page that does not exist).
USER_AGENT = "site-measure/1 (+https://github.com/HSD-Org/site-measure)"


def page_status(url: str) -> int | str:
    """The HTTP status the page answers with, after redirects; the error's name if it never answers."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (https pages from sites.json)
            return int(r.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
    # W1 L2: a status line that is not HTTP raises http.client.BadStatusLine, an HTTPException and
    # not an OSError; uncaught, it ended the whole run and no page got a reading that day.
    except (OSError, ValueError, http.client.HTTPException) as e:
        return type(e).__name__


def summarise_status(status: int | str) -> dict:
    # fix-1205b: a missing page fails the run. Only a 2xx answer is a page; anything else, and no
    # answer at all, is RED, whatever Lighthouse and the gate make of it.
    if isinstance(status, int) and 200 <= status < 300:
        return {"status": status}
    return {"red": f"page answers {status}"}


def run(cmd: list[str], timeout: int) -> int:
    try:
        return subprocess.run(cmd, timeout=timeout, check=False).returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"measure: {cmd[0]} did not finish: {type(e).__name__}", file=sys.stderr)
        return 1


def measure_page(site: dict, path: str, work: Path, runs: int) -> dict:
    url = page_url(site["url"], path)
    surface = "marketing" if path == "/" else "article"
    row = {"site": site["id"], "path": path, "url": url, "surface": surface}
    row["http"] = summarise_status(page_status(url))
    if GATE.is_file():
        gdir = work / "gate" / site["id"] / slug(path)
        gdir.mkdir(parents=True, exist_ok=True)
        rc = run(["node", str(GATE), "--url", site["url"], "--paths", path, "--surface", surface,
                  "--out", str(gdir)], timeout=600)
        row["gate"] = summarise_gate(rc, gdir / "frontend-gate-report.json")
    else:
        row["gate"] = {"not_measured": NOT_GATE}
    lhrs = []
    for i in range(runs):
        out = work / "lighthouse" / site["id"] / f"{slug(path)}-{i + 1}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.unlink(missing_ok=True)  # W1 G1: a stale file from an earlier run must not read as this run
        run(["npx", "--no-install", "lighthouse", url, "--output=json", f"--output-path={out}", "--quiet",
             "--only-categories=" + ",".join(CATEGORIES), "--chrome-flags=--headless=new --no-sandbox"],
            timeout=300)
        lhrs.append(read_lhr(out))
    row["lighthouse"] = summarise_lighthouse(lhrs, runs, url)
    row["visual_difference"] = NOT_VISUAL
    row["lead_time"] = NOT_LEAD
    reds = [f"{k}: {row[k]['red']}" for k in ("http", "gate", "lighthouse") if "red" in row[k]]
    row["red"] = reds
    return row


def load_sites(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"measure: {path} could not be read ({type(e).__name__}); refusing to write a reading")
    sites = data.get("sites") if isinstance(data, dict) else None
    if not sites:
        raise SystemExit("measure: sites.json lists no site; refusing to write an empty reading")
    for s in sites:
        pages = s.get("pages") if isinstance(s, dict) else None
        # W1 G3: pages is a non-empty LIST of paths starting with /, never a string walked by character.
        pages_ok = isinstance(pages, list) and bool(pages) and all(isinstance(x, str) and x.startswith("/") for x in pages)
        if not (isinstance(s, dict) and s.get("id") and str(s.get("url", "")).startswith("https://")
                and pages_ok):
            raise SystemExit(f"measure: sites.json entry is malformed: {s!r}")
    return sites


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args(argv)
    sites = load_sites(a.sites)
    rows = [measure_page(s, p, a.work, a.runs) for s in sites for p in s["pages"]]
    red = [r for r in rows if r["red"]]
    doc = {
        "schema": "site-measure/1",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": os.environ.get("GITHUB_SHA", ""),
        "run": os.environ.get("GITHUB_RUN_ID", ""),
        "pages": len(rows),
        "red_pages": len(red),
        "bars_status": "shadow (SO-D398): recorded, not enforced",
        "rows": rows,
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print(f"measure: {len(rows)} pages, {len(red)} red; written {a.out}")
    for r in red:
        print(f"measure: RED {r['url']}: {'; '.join(r['red'])}")
    return 1 if red else 0


if __name__ == "__main__":
    raise SystemExit(main())
