#!/usr/bin/env python3
"""Self-test for scripts/cms_c2_gate_before_live.py, with a mutation run. Standard library only, no network.

    python3 scripts/cms_c2_selftest.py            # the cases; exit 0 only if all hold
    python3 scripts/cms_c2_selftest.py --mutate   # each guard neutered in a scratch copy; each must turn a case red

The payloads are the real ones, read 6 Dec 2026 from HSD-Org/site-headstartdigital
(scripts/fixtures/c2-*-20261206.json); each case alters a copy of them, never an invented shape.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE / "cms_c2_gate_before_live.py"
REPO = "HSD-Org/site-headstartdigital"
RULES = json.loads((HERE / "fixtures" / "c2-rules-main-20261206.json").read_text(encoding="utf-8"))
RULESET = json.loads((HERE / "fixtures" / "c2-ruleset-28805452-20261206.json").read_text(encoding="utf-8"))


def load(path: Path):
    spec = importlib.util.spec_from_file_location("c2_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def gate_rule(context: str, rid: int = 28805452, source: str = "Repository") -> dict:
    return {"type": "required_status_checks",
            "parameters": {"strict_required_status_checks_policy": False, "do_not_enforce_on_create": False,
                           "required_status_checks": [{"context": context}]},
            "ruleset_source_type": source, "ruleset_source": REPO, "ruleset_id": rid}


def cases(m) -> list[tuple[str, bool]]:
    out: list[tuple[str, bool]] = []

    def api(rules, rulesets):
        def get(path):
            if path == f"repos/{REPO}/rules/branches/main":
                if isinstance(rules, Exception):
                    raise rules
                return rules
            if path in rulesets:
                return rulesets[path]
            raise m.NotRun(f"no such path {path}")
        return get

    rs_path = f"repos/{REPO}/rulesets/28805452"
    good_rules = copy.deepcopy(RULES) + [gate_rule(m.GATE_CONTEXT)]

    # red first: main as it is today has no gate rule, so C2 FAILS, by assertion, for the right reason
    rc, why = m.check(REPO, api(copy.deepcopy(RULES), {rs_path: copy.deepcopy(RULESET)}))
    out.append(("main as read 6 Dec FAILS: no gate v1.2 rule", rc == 1 and m.GATE_CONTEXT in why))
    # the stub that accepts everything: a main with no rules at all
    rc, _ = m.check(REPO, api([], {}))
    out.append(("a main with no rules FAILS", rc == 1))

    rc, why = m.check(REPO, api(copy.deepcopy(good_rules), {rs_path: copy.deepcopy(RULESET)}))
    out.append(("pull request + gate rule, no bypass, active: PASS", rc == 0))

    rules = [r for r in copy.deepcopy(good_rules) if r["type"] != "pull_request"]
    out.append(("no pull_request rule FAILS", m.check(REPO, api(rules, {rs_path: copy.deepcopy(RULESET)}))[0] == 1))

    rules = copy.deepcopy(RULES) + [gate_rule("Build and static checks")]
    out.append(("another check's name is not the gate", m.check(REPO, api(rules, {rs_path: copy.deepcopy(RULESET)}))[0] == 1))

    rules = copy.deepcopy(RULES) + [gate_rule(m.GATE_CONTEXT + " (report)")]
    out.append(("a name that only contains the gate's is not the gate",
                m.check(REPO, api(rules, {rs_path: copy.deepcopy(RULESET)}))[0] == 1))

    rs = copy.deepcopy(RULESET)
    rs["bypass_actors"] = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
    out.append(("a bypass actor FAILS", m.check(REPO, api(copy.deepcopy(good_rules), {rs_path: rs}))[0] == 1))

    # rule 10, absent inputs: the bypass list omitted, null; the ruleset unreadable
    rs = copy.deepcopy(RULESET)
    del rs["bypass_actors"]
    out.append(("bypass list omitted is NOT-RUN, never a pass",
                m.check(REPO, api(copy.deepcopy(good_rules), {rs_path: rs}))[0] == 3))
    rs = copy.deepcopy(RULESET)
    rs["bypass_actors"] = None
    out.append(("bypass list null is NOT-RUN, never a pass",
                m.check(REPO, api(copy.deepcopy(good_rules), {rs_path: rs}))[0] == 3))
    out.append(("ruleset unreadable is NOT-RUN", m.check(REPO, api(copy.deepcopy(good_rules), {}))[0] == 3))
    out.append(("rules for main unreadable is NOT-RUN",
                m.check(REPO, api(m.NotRun("rc 1"), {}))[0] == 3))
    out.append(("rules for main not a list is NOT-RUN", m.check(REPO, api({"message": "x"}, {}))[0] == 3))

    rs = copy.deepcopy(RULESET)
    rs["enforcement"] = "evaluate"
    out.append(("a ruleset only evaluating FAILS", m.check(REPO, api(copy.deepcopy(good_rules), {rs_path: rs}))[0] == 1))

    # the gate rule from a second ruleset with a bypass: each rule's own ruleset is read
    other = f"repos/{REPO}/rulesets/99"
    rs99 = copy.deepcopy(RULESET)
    rs99["id"] = 99
    rs99["bypass_actors"] = [{"actor_id": 1, "actor_type": "Integration", "bypass_mode": "always"}]
    rules = copy.deepcopy(RULES) + [gate_rule(m.GATE_CONTEXT, rid=99)]
    out.append(("the gate rule's own ruleset is read for its bypass list",
                m.check(REPO, api(rules, {rs_path: copy.deepcopy(RULESET), other: rs99}))[0] == 1))

    # an organisation ruleset is read from the organisation's endpoint
    org = "orgs/HSD-Org/rulesets/77"
    rs77 = copy.deepcopy(RULESET)
    rs77["id"] = 77
    rules = copy.deepcopy(RULES) + [gate_rule(m.GATE_CONTEXT, rid=77, source="Organization")]
    out.append(("an organisation ruleset is read from the organisation",
                m.check(REPO, api(rules, {rs_path: copy.deepcopy(RULESET), org: rs77}))[0] == 0))
    return out


MUTANTS = [
    ("pull request not required", 'if not pr:\n            return 1,', 'if False:\n            return 1,'),
    ("gate not required", 'if not gate:\n            return 1,', 'if False:\n            return 1,'),
    ("gate name matched by substring", 'c.get("context") == GATE_CONTEXT', 'GATE_CONTEXT in str(c.get("context"))'),
    ("bypass actors ignored", 'if rs["bypass_actors"]:\n                return 1,', 'if False:\n                return 1,'),
    ("bypass list absent or null accepted",
     'if not isinstance(rs, dict) or not isinstance(rs.get("bypass_actors"), list):',
     'if not isinstance(rs, dict):'),
    ("enforcement not read", 'if rs.get("enforcement") != "active":', 'if False:'),
    ("only the pull request ruleset read", "for r in pr + gate:", "for r in pr:"),
    ("organisation read from the repository", 'if src == "Organization":', 'if False:'),
    ("rules not a list accepted", 'if not isinstance(rules, list):\n            raise NotRun',
     'if False:\n            raise NotRun'),
]


def mutate() -> int:
    src = TARGET.read_text(encoding="utf-8")
    nl = "\r\n" if "\r\n" in src else "\n"
    control = cases(load(TARGET))
    bad = sum(1 for _, ok in control if not ok)
    print(f"{'ok  ' if not bad else 'FAIL'}  control: {len(control) - bad} of {len(control)} cases hold")
    with tempfile.TemporaryDirectory(prefix="c2-mut-") as d:
        for name, old, new in MUTANTS:
            o, n = old.replace("\n", nl), new.replace("\n", nl)
            if src.count(o) != 1:
                print(f"FAIL  {name}: UNAPPLIED (anchor found {src.count(o)} times)")
                bad += 1
                continue
            path = Path(d) / f"m{MUTANTS.index((name, old, new))}.py"
            path.write_text(src.replace(o, n), encoding="utf-8", newline="")
            try:
                reds = [label for label, ok in cases(load(path)) if not ok]
            except Exception as e:  # a mutant that crashes the cases is caught too, and says how
                reds = [f"the cases raised {type(e).__name__}"]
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
