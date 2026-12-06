#!/usr/bin/env python3
"""Checks a frontend gate report against its contract. Exit 0 valid, 2 invalid, 1 tool failure.

  python check_report.py <report.json> [more.json]
  python check_report.py --selftest
"""
import copy
import json
import pathlib
import sys

import jsonschema

SCHEMA = json.loads((pathlib.Path(__file__).resolve().parent.parent / "contracts" / "frontend-gate-report.schema.json").read_text(encoding="utf-8"))
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)


def problems(report):
    out = [("/".join(str(x) for x in e.absolute_path) or "(whole report)") + ": " + e.message[:160] for e in VALIDATOR.iter_errors(report)]
    if isinstance(report, dict) and isinstance(report.get("pages"), list) and isinstance(report.get("viewports"), list):
        seen = {p.get("viewport") for p in report["pages"] if isinstance(p, dict)}
        missing = [v for v in report["viewports"] if v not in seen]
        if missing:
            out.append("pages: no page was measured at width " + ", ".join(str(v) for v in missing))
    return out


BASE = {
    "schema": "so-frontend-gate/1", "generated_utc": "2026-11-25T00:00:00.000Z", "base_url": "https://example.test",
    "surface": "marketing", "viewports": [375, 1440],
    "pages": [{"path": "/", "viewport": 375, "status": 200}, {"path": "/", "viewport": 1440, "status": 200}],
    "site": {"llms_txt": True}, "skipped_checks": [], "findings": [], "passed": True,
}
FINDING = {"id": "C6", "path": "/", "viewport": 1440, "detail": "only 3 style rules; the page is not styled"}


def selftest():
    def make(**kw):
        r = copy.deepcopy(BASE)
        r.update(kw)
        return r

    cases = [
        ("a clean pass", make(), True),
        ("a fail with a finding", make(findings=[FINDING], passed=False), True),
        ("not a pass because a check was skipped", make(skipped_checks=["S3"], passed=False), True),
        ("passed although a finding is listed", make(findings=[FINDING], passed=True), False),
        ("passed although a check was skipped", make(skipped_checks=["S3"], passed=True), False),
        ("failed with nothing wrong and nothing skipped", make(passed=False), False),
        ("unknown check id", make(findings=[dict(FINDING, id="Z9")], passed=False), False),
        ("a width that was never measured", make(viewports=[375, 768, 1440]), False),
        ("no pages measured", make(pages=[]), False),
        ("extra field", make(score=100), False),
    ]
    fails = 0
    for name, report, valid in cases:
        ok = (not problems(report)) == valid
        print(("ok   " if ok else "FAIL ") + ("accepts " if valid else "refuses ") + name)
        fails += 0 if ok else 1
    print(("SELF-TEST RED" if fails else "SELF-TEST GREEN") + ": " + str(fails) + " failure(s)")
    return 1 if fails else 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    if not argv:
        print(__doc__, file=sys.stderr)
        return 1
    bad = 0
    for name in argv:
        errs = problems(json.loads(pathlib.Path(name).read_text(encoding="utf-8")))
        print(name + ": " + ("valid" if not errs else "INVALID"))
        for e in errs:
            print("  " + e)
        bad += 1 if errs else 0
    return 2 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:
        print("check_report error: " + repr(e), file=sys.stderr)
        sys.exit(1)
