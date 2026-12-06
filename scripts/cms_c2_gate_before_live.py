#!/usr/bin/env python3
"""CMS v0 test C2 (chat order fix-1205b, SO-D586): an edit that fails gate v1.2 never goes live.

Live half one, the rules: main of the site repository must require a pull request AND the gate v1.2
check, through rulesets whose bypass list is empty. Read with `gh api` (GET only), so it runs where a
read token for the private site repository exists: on the CI-gates host, not in this repository's CI.

    python3 scripts/cms_c2_gate_before_live.py [--repo HSD-Org/site-headstartdigital]

Exit 0 PASS, 1 FAIL, 3 NOT-RUN (the rules could not be read: never a pass).

Live half two, the plant (a pull request carrying one page that fails the gate must show the gate red
and must not be mergeable), is dated Wed 9 Dec: it needs the gate v1.2 job on the site repository and
confirmed hosted minutes, because a pull request there starts the site's CI.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Callable

REPO = "HSD-Org/site-headstartdigital"
#: The check name the site's gate v1.2 job must carry. It does not exist yet (CI-gates' commit, Tue 8 Dec).
GATE_CONTEXT = "gate v1.2"

Get = Callable[[str], object]


class NotRun(Exception):
    pass


def gh_get(path: str) -> object:
    try:
        p = subprocess.run(["gh", "api", path], capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise NotRun(f"gh api {path} did not run: {type(e).__name__}") from e
    if p.returncode != 0:
        raise NotRun(f"gh api {path} gave rc {p.returncode}")
    try:
        return json.loads(p.stdout.decode("utf-8"))
    except ValueError as e:
        raise NotRun(f"gh api {path} gave no JSON") from e


def ruleset_path(rule: dict, repo: str) -> str:
    src, rid = rule.get("ruleset_source_type"), rule.get("ruleset_id")
    if not isinstance(rid, int):
        raise NotRun(f"a {rule.get('type')} rule names no ruleset id")
    if src == "Repository":
        return f"repos/{repo}/rulesets/{rid}"
    if src == "Organization":
        return f"orgs/{repo.split('/')[0]}/rulesets/{rid}"
    raise NotRun(f"a {rule.get('type')} rule comes from an unknown source {src!r}")


def check(repo: str, get: Get) -> tuple[int, str]:
    """(exit code, reason). Every rule that carries the verdict must come from a ruleset with no bypass."""
    try:
        rules = get(f"repos/{repo}/rules/branches/main")
        if not isinstance(rules, list):
            raise NotRun("the rules for main are not a list")
        pr = [r for r in rules if isinstance(r, dict) and r.get("type") == "pull_request"]
        if not pr:
            return 1, "main does not require a pull request"
        gate = []
        for r in rules:
            if not (isinstance(r, dict) and r.get("type") == "required_status_checks"):
                continue
            checks = (r.get("parameters") or {}).get("required_status_checks") or []
            if any(isinstance(c, dict) and c.get("context") == GATE_CONTEXT for c in checks):
                gate.append(r)
        if not gate:
            return 1, f"main does not require the {GATE_CONTEXT!r} check"
        for r in pr + gate:
            rs = get(ruleset_path(r, repo))
            # rule 10: omitted and null are not "no bypass"; only a list, read, can be empty
            if not isinstance(rs, dict) or not isinstance(rs.get("bypass_actors"), list):
                raise NotRun(f"ruleset {r.get('ruleset_id')}'s bypass list cannot be read")
            if rs["bypass_actors"]:
                return 1, f"ruleset {r.get('ruleset_id')} lets {len(rs['bypass_actors'])} actor(s) bypass it"
            if rs.get("enforcement") != "active":
                return 1, f"ruleset {r.get('ruleset_id')} is {rs.get('enforcement')!r}, not active"
    except NotRun as e:
        return 3, str(e)
    return 0, f"main requires a pull request and {GATE_CONTEXT!r}, with no bypass"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=REPO)
    a = ap.parse_args(argv)
    rc, why = check(a.repo, gh_get)
    label = {0: "PASS   ", 1: "FAIL   ", 3: "NOT-RUN"}[rc]
    print(f"{label} C2 (edit failing gate v1.2 never goes live): {why}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
