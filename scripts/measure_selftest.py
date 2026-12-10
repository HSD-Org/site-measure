#!/usr/bin/env python3
"""Self-test for scripts/measure.py, with a mutation run. Standard library only.

    python3 scripts/measure_selftest.py            # the cases; exit 0 only if all hold
    python3 scripts/measure_selftest.py --mutate   # each guard neutered in a scratch copy; each must turn a case red

The red rules are the point: a page that cannot be read must be RED, never absent and never 0.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE / "measure.py"


def load(path: Path):
    spec = importlib.util.spec_from_file_location("measure_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def lhr(perf=0.9, a11y=1.0, bp=1.0, seo=1.0, lcp=1800.0, cls=0.01, tbt=50.0,
        final="https://a.example/") -> dict:
    items = [{"resourceType": t, "transferSize": n} for t, n in
             (("script", 100000), ("stylesheet", 20000), ("image", 300000), ("font", 40000), ("total", 470000))]
    return {
        "finalDisplayedUrl": final,
        "lighthouseVersion": "13.6.0",
        "environment": {"hostUserAgent": "HeadlessChrome"},
        "categories": {"performance": {"score": perf}, "accessibility": {"score": a11y},
                       "best-practices": {"score": bp}, "seo": {"score": seo}},
        "audits": {"largest-contentful-paint": {"numericValue": lcp},
                   "cumulative-layout-shift": {"numericValue": cls},
                   "total-blocking-time": {"numericValue": tbt},
                   "resource-summary": {"details": {"items": items}}},
    }


def gate_report(passed=True, findings=(), axe=()) -> dict:
    return {"schema": "x", "generated_utc": "t", "base_url": "https://x/", "surface": "marketing",
            "viewports": [375], "pages": [{"path": "/", "viewport": 375, "status": 200, "metrics": {},
                                           "axe": list(axe), "screenshot": "s.png"}],
            "site": {}, "skipped_checks": [], "findings": list(findings), "passed": passed}


def cases(m) -> list[tuple[str, bool]]:
    out: list[tuple[str, bool]] = []
    tmp = Path(tempfile.mkdtemp(prefix="sm-st-"))

    def write(name: str, obj) -> Path:
        p = tmp / name
        p.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")
        return p

    # ---- gate rows
    g = m.summarise_gate(0, write("ok.json", gate_report()))
    out.append(("gate pass reads passed and bar met", g.get("passed") is True and g.get("bar_met") is True))
    g = m.summarise_gate(1, write("t1.json", gate_report()))
    out.append(("gate exit 1 is RED even with a report", "red" in g))
    g = m.summarise_gate(0, tmp / "missing.json")
    out.append(("gate report missing is RED", "red" in g))
    g = m.summarise_gate(0, write("bad.json", "{not json"))
    out.append(("gate report not JSON is RED", "red" in g))
    rep = gate_report()
    del rep["findings"]
    g = m.summarise_gate(0, write("nokey.json", rep))
    out.append(("gate report without findings is RED", "red" in g))
    rep = gate_report()
    rep["pages"] = []
    g = m.summarise_gate(0, write("nopages.json", rep))
    out.append(("gate report with no page is RED", "red" in g))
    g = m.summarise_gate(2, write("f.json", gate_report(False, [{"id": "S4"}, {"id": "C4"}],
                                                          [{"impact": "serious"}, {"impact": "critical"},
                                                           {"impact": "serious"}])))
    out.append(("gate findings counted and named",
                g.get("failed_checks") == ["C4", "S4"] and g.get("axe_serious") == 2
                and g.get("axe_critical") == 1 and g.get("bar_met") is False and "red" not in g))
    g = m.summarise_gate(3, write("skip.json", gate_report(False)))
    out.append(("gate exit 3 (a check skipped) is not a pass", g.get("passed") is False))

    # ---- one Lighthouse run
    out.append(("lhr complete is read", m.read_lhr(write("l.json", lhr())) is not None))
    bad = lhr()
    bad["runtimeError"] = {"code": "NO_FCP"}
    out.append(("lhr runtimeError gives no result", m.read_lhr(write("re.json", bad)) is None))
    bad = lhr()
    bad["categories"]["seo"]["score"] = None
    out.append(("lhr null score gives no result", m.read_lhr(write("ns.json", bad)) is None))
    bad = lhr()
    del bad["audits"]["total-blocking-time"]
    out.append(("lhr missing lab audit gives no result", m.read_lhr(write("nl.json", bad)) is None))
    bad = lhr()
    bad["audits"]["resource-summary"]["details"]["items"] = [
        i for i in bad["audits"]["resource-summary"]["details"]["items"] if i["resourceType"] != "font"]
    out.append(("lhr missing byte type gives no result", m.read_lhr(write("nb.json", bad)) is None))
    out.append(("lhr file missing gives no result", m.read_lhr(tmp / "none.json") is None))

    # ---- Lighthouse summary
    three = [m.read_lhr(write(f"r{i}.json", lhr(perf=p))) for i, p in enumerate((0.88, 0.90, 0.92))]
    s = m.summarise_lighthouse(three, 3)
    out.append(("three runs give the median", s.get("median", {}).get("performance") == 90.0
                and s.get("runs") == 3 and s.get("noisy") is False))
    out.append(("bars judged when not noisy", isinstance(s.get("bars"), dict) and s["bars"]["performance"] is True))
    s = m.summarise_lighthouse(three[:2] + [None], 3)
    out.append(("one failed run of three is RED", "red" in s))
    s = m.summarise_lighthouse([], 3)
    out.append(("no run at all is RED", "red" in s))
    wide = [m.read_lhr(write(f"w{i}.json", lhr(perf=p))) for i, p in enumerate((0.80, 0.85, 0.91))]
    s = m.summarise_lighthouse(wide, 3)
    out.append(("spread 11 is noisy and bars not judged", s.get("noisy") is True and isinstance(s.get("bars"), str)))
    edge = [m.read_lhr(write(f"e{i}.json", lhr(perf=p))) for i, p in enumerate((0.80, 0.85, 0.90))]
    s = m.summarise_lighthouse(edge, 3)
    out.append(("spread exactly 10 is not noisy", s.get("noisy") is False))
    slow = [m.read_lhr(write(f"s{i}.json", lhr(lcp=3000.0))) for i in range(3)]
    s = m.summarise_lighthouse(slow, 3)
    out.append(("LCP over 2.5 s misses its bar", s["bars"]["lcp_ms"] is False))
    # W1 G2: a run that landed on another host is RED; another path on the same host is not.
    away = [m.read_lhr(write(f"rd{i}.json", lhr(final="https://parked.example/"))) for i in range(3)]
    s = m.summarise_lighthouse(away, 3, "https://a.example/x/")
    out.append(("a redirect to another host is RED", "red" in s and "parked.example" in s["red"]))
    home = [m.read_lhr(write(f"rh{i}.json", lhr(final="https://a.example/x"))) for i in range(3)]
    s = m.summarise_lighthouse(home, 3, "https://a.example/x/")
    out.append(("same host, other path is not red", "red" not in s and s.get("final_url") == "https://a.example/x"))
    # W1 H1: neither finalDisplayedUrl nor finalUrl is RED, not a pass.
    nofinal = []
    for i in range(3):
        doc = lhr()
        del doc["finalDisplayedUrl"]
        nofinal.append(m.read_lhr(write(f"nf{i}.json", doc)))
    s = m.summarise_lighthouse(nofinal, 3, "https://a.example/x/")
    out.append(("a run with no final URL is RED", "red" in s and "no final URL" in s["red"]))

    # ---- sites.json absent inputs (rule 10): omitted, null, empty, malformed
    for label, obj in (("sites omitted", {}), ("sites null", {"sites": None}), ("sites empty", {"sites": []}),
                       ("site without pages", {"sites": [{"id": "a", "url": "https://a/"}]}),
                       ("site on http", {"sites": [{"id": "a", "url": "http://a/", "pages": ["/"]}]}),
                       ("site entry null", {"sites": [None]}),
                       # W1 G3: pages must be a list of paths starting with /
                       ("pages as a string", {"sites": [{"id": "a", "url": "https://a/", "pages": "/about/"}]}),
                       # "/" walked by character is ["/"], which every per-path check passes: only the list check refuses it
                       ("pages as the string /", {"sites": [{"id": "a", "url": "https://a/", "pages": "/"}]}),
                       ("pages empty list", {"sites": [{"id": "a", "url": "https://a/", "pages": []}]}),
                       ("page without leading slash", {"sites": [{"id": "a", "url": "https://a/", "pages": ["about/"]}]}),
                       ("page null", {"sites": [{"id": "a", "url": "https://a/", "pages": [None]}]})):
        try:
            m.load_sites(write("s.json", obj))
            out.append((f"{label} refused", False))
        except SystemExit:
            out.append((f"{label} refused", True))
    for label, path in (("sites.json missing", tmp / "absent.json"), ("sites.json not JSON", write("nj.json", "{x"))):
        try:
            m.load_sites(path)
            out.append((f"{label} refused", False))
        except SystemExit:
            out.append((f"{label} refused", True))

    # ---- main(): a red page is written AND makes the exit 1
    sites = write("sites.json", {"sites": [{"id": "a", "url": "https://a/", "pages": ["/", "/x/"]}]})
    real = m.measure_page
    try:
        m.measure_page = lambda site, path, work, runs: {"url": path, "red": ["gate: x"] if path == "/x/" else []}
        rc = m.main(["--sites", str(sites), "--out", str(tmp / "o.json"), "--work", str(tmp / "w")])
        doc = json.loads((tmp / "o.json").read_text(encoding="utf-8"))
        out.append(("a red page is written and exits 1", rc == 1 and doc["red_pages"] == 1 and doc["pages"] == 2))
        m.measure_page = lambda site, path, work, runs: {"url": path, "red": []}
        rc = m.main(["--sites", str(sites), "--out", str(tmp / "o2.json"), "--work", str(tmp / "w")])
        out.append(("no red page exits 0", rc == 0))
    finally:
        m.measure_page = real

    # ---- measure_page() end to end, tools stubbed: the gate absent reads NOT MEASURED (not red,
    # not passed); Lighthouse producing nothing reads RED, so the page is red for that reason only.
    real_gate, real_run, real_status = m.GATE, m.run, m.page_status
    try:
        m.page_status = lambda url: 200  # a page that answers: only the rule under test can turn it red
        m.GATE = tmp / "no-gate" / "frontend_gate.cjs"
        m.run = lambda cmd, timeout: 0
        row = m.measure_page({"id": "a", "url": "https://a/"}, "/", tmp / "w2", 3)
        out.append(("gate absent reads not measured, not red",
                    "not_measured" in row["gate"] and "red" not in row["gate"] and "passed" not in row["gate"]))
        out.append(("a page whose Lighthouse wrote nothing is RED for that only",
                    len(row["red"]) == 1 and row["red"][0].startswith("lighthouse:")
                    and not row["red"][0].startswith("lighthouse: lighthouse:")))
        # W1 G1: good files left by an earlier run, and a run that writes nothing, must still read RED.
        for i in range(3):
            stale = tmp / "w3" / "lighthouse" / "a" / f"home-{i + 1}.json"
            stale.parent.mkdir(parents=True, exist_ok=True)
            # final URL on the requested host, so only staleness (not G2's redirect check) can turn it red
            stale.write_text(json.dumps(lhr(final="https://a/")), encoding="utf-8")
        m.run = lambda cmd, timeout: 1
        row = m.measure_page({"id": "a", "url": "https://a/"}, "/", tmp / "w3", 3)
        out.append(("stale Lighthouse files from an earlier run read RED", "red" in row["lighthouse"]))
        out.append(("visual and lead time read not measured, never a number",
                    row["visual_difference"].startswith("not measured") and row["lead_time"].startswith("not measured")))
    finally:
        m.GATE, m.run, m.page_status = real_gate, real_run, real_status

    # ---- fix-1205b: a missing page fails the run. A real local server answers 200 on / and 404 on
    # /gone/; the Lighthouse stub writes a COMPLETE, good result for whatever URL it is given, so
    # only the page's own HTTP status can turn the 404 page red (the 200 page is the control).
    import http.server
    import threading

    class Pages(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            # like the real sites (measured 6 Dec): any agent but site-measure's gets 403
            if not self.headers.get("User-Agent", "").startswith("site-measure/"):
                code = 403
            else:
                code = 200 if self.path == "/" else 404
            self.send_response(code)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><body>ok</body></html>" if code == 200 else b"not found")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Pages)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/"

    def good_lighthouse(cmd, timeout):
        target = next((c.split("=", 1)[1] for c in cmd if c.startswith("--output-path=")), None)
        if target:  # the Lighthouse call: write a complete result that landed on the URL asked for
            Path(target).write_text(json.dumps(lhr(final=cmd[3])), encoding="utf-8")
        return 0

    # W1 L2: a server whose status line is not HTTP. http.client raises BadStatusLine there, an
    # HTTPException and not an OSError, so it must be caught by name or it ends the whole run.
    import socket

    raw = socket.socket()
    raw.bind(("127.0.0.1", 0))
    raw.listen(8)

    def not_http():
        while True:
            try:
                conn, _ = raw.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.recv(4096)
                    conn.sendall(b"NOT-HTTP 200 OK\r\n\r\n")
                except OSError:
                    pass

    threading.Thread(target=not_http, daemon=True).start()
    bad_base = f"http://127.0.0.1:{raw.getsockname()[1]}/"

    real_gate, real_run = m.GATE, m.run
    try:
        m.GATE = tmp / "no-gate" / "frontend_gate.cjs"
        m.run = good_lighthouse
        ok_row = m.measure_page({"id": "l", "url": base}, "/", tmp / "w4", 3)
        out.append(("a page answering 200 with good results is not red (control)", ok_row["red"] == []))
        gone = m.measure_page({"id": "l", "url": base}, "/gone/", tmp / "w5", 3)
        out.append(("a page answering 404 is RED and says so",
                    any("404" in r for r in gone["red"])))
        sites = write("s404.json", {"sites": [{"id": "l", "url": "https://unused.example/", "pages": ["/", "/gone/"]}]})
        real_mp = m.measure_page
        try:
            m.measure_page = lambda site, path, work, runs: real_mp({"id": "l", "url": base}, path, work, runs)
            rc = m.main(["--sites", str(sites), "--out", str(tmp / "o404.json"), "--work", str(tmp / "w6")])
        finally:
            m.measure_page = real_mp
        doc = json.loads((tmp / "o404.json").read_text(encoding="utf-8"))
        out.append(("a missing page makes the run exit 1", rc == 1 and doc["red_pages"] == 1))
        out.append(("the status read sends the named agent and reads 404", m.page_status(base + "gone/") == 404))
        out.append(("a page that never answers is RED", "red" in m.summarise_status(m.page_status("http://127.0.0.1:9/"))))
        out.append(("a 301 left unfollowed is RED, 204 is a page",
                    "red" in m.summarise_status(301) and "red" not in m.summarise_status(204)))
        out.append(("the 2xx test has a lower bound: 100 and 199 are RED, 200 is a page (W1 L3)",
                    "red" in m.summarise_status(100) and "red" in m.summarise_status(199)
                    and "red" not in m.summarise_status(200)))
        try:
            st: object = m.page_status(bad_base)
        except Exception as e:  # noqa: BLE001 (the case reports a crash as a red, not as a crash)
            st = e
        out.append(("a status line that is not HTTP reads RED by name, not a crash (W1 L2)",
                    st == "BadStatusLine" and "red" in m.summarise_status(st)))
        try:
            bad_row = m.measure_page({"id": "l", "url": bad_base}, "/", tmp / "w7", 3)
            l2_row = any("BadStatusLine" in r for r in bad_row["red"])
        except Exception:  # noqa: BLE001
            l2_row = False
        out.append(("a page whose status line is not HTTP is RED and the page is still measured (W1 L2)", l2_row))
    finally:
        m.GATE, m.run = real_gate, real_run
        srv.shutdown()
        raw.close()
    return out


MUTANTS = [
    ("status not read into the reds", '("http", "gate", "lighthouse")', '("gate", "lighthouse")'),
    ("any status accepted", "if isinstance(status, int) and 200 <= status < 300:", "if True:"),
    ("no upper bound on the status", "200 <= status < 300", "200 <= status"),
    ("no lower bound on the status (W1 L3)", "200 <= status < 300", "status < 300"),
    ("HTTPException not caught (W1 L2)", "except (OSError, ValueError, http.client.HTTPException) as e:",
     "except (OSError, ValueError) as e:"),
    ("named agent dropped", 'headers={"User-Agent": USER_AGENT}', "headers={}"),
    ("gate rc 1 not red", 'if rc == 1:\n        return {"red"', 'if False:\n        return {"red"'),
    ("gate missing report not red", "except (OSError, ValueError, KeyError, TypeError)",
     "except (ValueError, KeyError, TypeError)"),
    ("gate missing key accepted", "except (OSError, ValueError, KeyError, TypeError)",
     "except (OSError, ValueError, TypeError)"),
    ("gate empty pages accepted", 'if not pages:\n        return {"red"', 'if False:\n        return {"red"'),
    ("runtimeError ignored", 'if lhr.get("runtimeError"):\n        return None', 'if False:\n        return None'),
    ("null score accepted", 'if not isinstance(s, (int, float)):\n            return None',
     'if False:\n            return None'),
    ("missing byte type accepted", 'if any(not isinstance(by_type.get(t), (int, float)) for t in BYTE_TYPES):',
     'if False:'),
    ("a failed run is dropped silently", 'if len(ok) < wanted:', 'if not ok:'),
    ("noisy uses >=", 'noisy = any(v > NOISY_SPREAD', 'noisy = any(v >= NOISY_SPREAD'),
    ("empty sites accepted", 'if not sites:\n        raise SystemExit', 'if sites is None:\n        raise SystemExit'),
    ("http accepted", 'str(s.get("url", "")).startswith("https://")', 'True'),
    ("red does not fail the run", 'return 1 if red else 0', 'return 0'),
    ("stale output file kept (W1 G1)", "        out.unlink(missing_ok=True)", "        pass"),
    ("redirect to another host ignored (W1 G2)", "    if off:\n", "    if False:\n"),
    ("pages as a string accepted (W1 G3)", 'pages_ok = isinstance(pages, list) and bool(pages) and',
     'pages_ok = bool(pages) and'),
    ("page without a leading slash accepted (W1 G3)", 'isinstance(x, str) and x.startswith("/")', 'isinstance(x, str)'),
    ("a missing final URL accepted (W1 H1)", 'if want_host and any(not r.get("final_url") for r in ok):',
     "if False:"),
]


def mutate() -> int:
    src = TARGET.read_text(encoding="utf-8")
    nl = "\r\n" if "\r\n" in src else "\n"
    bad = 0
    with tempfile.TemporaryDirectory(prefix="sm-mut-") as d:
        ctl = Path(d) / "control.py"
        ctl.write_text(src, encoding="utf-8")
        ok = all(v for _, v in cases(load(ctl)))
        print(f"{'ok  ' if ok else 'FAIL'}  CONTROL unmutated copy")
        bad += 0 if ok else 1
        for name, old, new in MUTANTS:
            old, new = old.replace("\n", nl), new.replace("\n", nl)
            if src.count(old) != 1:
                print(f"FAIL  {name}: UNAPPLIED ({src.count(old)} matches)")
                bad += 1
                continue
            p = Path(d) / "mutant.py"
            p.write_text(src.replace(old, new), encoding="utf-8")
            try:
                reds = [label for label, v in cases(load(p)) if not v]
            except Exception as e:  # the plain self-test would exit non-zero on this crash too
                reds = [f"crash: {type(e).__name__}"]
            print(f"{'ok  ' if reds else 'FAIL'}  {name}: "
                  f"{'KILLED by ' + repr(reds[0]) if reds else '*** SURVIVED ***'}")
            bad += 0 if reds else 1
    print(f"RESULT: {'MUTATION PASS' if not bad else 'MUTATION FAIL'}: control and {len(MUTANTS)} mutants, {bad} problem(s)")
    return 0 if not bad else 1


def main() -> int:
    if "--mutate" in sys.argv:
        return mutate()
    results = cases(load(TARGET))
    for label, ok in results:
        print(f"{'ok  ' if ok else 'FAIL'}  {label}")
    bad = sum(1 for _, ok in results if not ok)
    print(f"RESULT: {len(results) - bad} of {len(results)} cases hold")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
