#!/usr/bin/env python3
"""SyncedOffice frontend preflight, v1. Python standard library only: no Node, no browser.

Safe to run on the shared Windows desktop. It reads source or built files and reports
what a browser is not needed to see. Exit codes: 0 clean, 2 findings, 1 the tool failed.

  python frontend_preflight.py <folder> [--json] [--strict-claims]
  python frontend_preflight.py --selftest

PREFLIGHT_DISABLE=P1,P5 switches rules off (used by the self-test's mutation runs).
"""
import json
import os
import pathlib
import re
import sys
import tempfile

RULES = {
    "P1": "draft markers or filler text",
    "P2": "raw colour codes outside the token files",
    "P3": "image without a text alternative",
    "P4": "transition on every property",
    "P5": "focus outline removed with no visible replacement",
    "P6": "superlative or count claim that needs evidence (advisory unless --strict-claims)",
    "P7": "keyword-stuffed page title",
    "P8": "menu label that reads like a page title",
}
TEXT_EXT = {".html", ".htm", ".md", ".mdx", ".astro", ".tsx", ".jsx", ".vue", ".svelte", ".txt"}
STYLE_EXT = {".css", ".scss", ".tsx", ".jsx", ".astro", ".vue", ".svelte", ".html", ".htm"}
SKIP_DIRS = {"node_modules", ".git", ".next", ".astro", "coverage"}
TOKEN_DIRS = {"tokens", "design-tokens"}
TOKEN_FILES = ("tokens.css", "theme.css", ".tokens.json", ".tokens.css")

DRAFT = re.compile(r"\[DRAFT\]|\bDRAFT:|\(DRAFT\)|\[NEEDS_COPY|(?i:lorem ipsum)|(?i:not for publication)|(?i:\(placeholder\))")
HEX_CTX = re.compile(
    r"(?<![-\w])(?:color|background(?:-color)?|border(?:-[a-z]+)*|fill|stroke|outline(?:-color)?|box-shadow|text-shadow)"
    r"\s*[:=]\s*[^;{}\n]*?#[0-9a-fA-F]{3,8}\b|-\[#[0-9a-fA-F]{3,8}\]"
)
IMG = re.compile(r"<img\b[^>]*>", re.I | re.S)
ALT = re.compile(r"\balt\s*=", re.I)
TRANSITION_ALL = re.compile(r"\btransition(?:-property)?\s*:\s*all\b|(?<![\w-])transition-all(?![\w-])")
CSS_BLOCK = re.compile(r"([^{}]+)\{([^{}]*)\}")
OUTLINE_OFF = re.compile(r"\boutline\s*:\s*(?:none|0)\b")
FOCUS_REPLACEMENT = re.compile(r":focus-visible[^{}]*\{[^{}]*(?:outline\s*:\s*(?!none|0\b)[^;}]+|box-shadow\s*:\s*(?!none)[^;}]+)")
CLASS_ATTR = re.compile(r"class(?:Name)?\s*=\s*[\"'{`]+([^\"'`}]*)", re.S)
SUPERLATIVE = re.compile(r"#1\b|\bNo\.? ?1\b|\b(?:best|top-rated|top rated|leading|guaranteed|trusted by|award-winning)\b", re.I)
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
PHONE = re.compile(r"\(?\b\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b")
NAV = re.compile(r"<nav\b[^>]*>(.*?)</nav>", re.I | re.S)
LINK = re.compile(r"<a\b[^>]*>(.*?)</a>", re.I | re.S)
TAG = re.compile(r"<[^>]+>")


def disabled():
    return {x for x in os.environ.get("PREFLIGHT_DISABLE", "").split(",") if x}


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def unescape(s):
    return re.sub(r"\s+", " ", TAG.sub("", s)).replace("&amp;", "&").strip()


def is_token_file(p):
    return any(part in TOKEN_DIRS for part in p.parts) or p.name.endswith(TOKEN_FILES)


def scan_text(rel, p, text, strict_claims=False):
    off = disabled()
    out = []

    def add(rule, pos, msg, severity="error"):
        if rule not in off:
            out.append({"rule": rule, "file": rel, "line": line_of(text, pos), "severity": severity, "message": msg})

    ext = p.suffix.lower()
    if ext in TEXT_EXT:
        for m in DRAFT.finditer(text):
            add("P1", m.start(), "draft or filler text: " + m.group(0))
        for m in IMG.finditer(text):
            if not ALT.search(m.group(0)):
                add("P3", m.start(), "<img> has no alt attribute")
        for m in TITLE.finditer(text):
            t = unescape(m.group(1))
            if t.count("|") > 1 or PHONE.search(t) or len(t) > 65:
                add("P7", m.start(), "title is stuffed or too long: " + t[:80])
        for nav in NAV.finditer(text):
            for a in LINK.finditer(nav.group(1)):
                label = unescape(a.group(1))
                if label and (len(label) > 28 or "|" in label or PHONE.search(label)):
                    add("P8", nav.start(1) + a.start(), "menu label reads like a page title: " + label[:80])
        if ext in {".html", ".htm", ".md", ".mdx", ".astro"}:
            visible = re.sub(r"<(script|style)\b.*?</\1>", lambda m: " " * len(m.group(0)), text, flags=re.I | re.S)
            for m in SUPERLATIVE.finditer(visible):
                add("P6", m.start(), "claim needs evidence in the claims register: " + m.group(0), "error" if strict_claims else "advisory")
    if ext in STYLE_EXT:
        if not is_token_file(p):
            for m in HEX_CTX.finditer(text):
                add("P2", m.start(), "raw colour code; use a token variable: " + m.group(0)[-24:].strip())
        for m in TRANSITION_ALL.finditer(text):
            add("P4", m.start(), "animate named properties, not all")
        has_replacement = bool(FOCUS_REPLACEMENT.search(text))
        for m in CSS_BLOCK.finditer(text):
            selector, body = m.group(1), m.group(2)
            if OUTLINE_OFF.search(body) and ":focus:not(:focus-visible)" not in selector and not has_replacement:
                add("P5", m.start(2), "outline removed and no :focus-visible style replaces it")
        for m in CLASS_ATTR.finditer(text):
            tokens = m.group(1).split()
            if any(t.split(":")[-1] == "outline-none" for t in tokens) and not any(t.startswith("focus-visible:") for t in tokens):
                add("P5", m.start(1), "outline-none with no focus-visible: class beside it")
    return out


def scan_tree(root, strict_claims=False):
    root = pathlib.Path(root)
    findings, files = [], 0
    for p in sorted(root.rglob("*")):
        if not p.is_file() or any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.suffix.lower() not in TEXT_EXT | STYLE_EXT:
            continue
        files += 1
        text = p.read_text(encoding="utf-8", errors="replace")
        findings.extend(scan_text(p.relative_to(root).as_posix(), p, text, strict_claims))
    errors = [f for f in findings if f["severity"] == "error"]
    return {"schema": "so-frontend-preflight/1", "files_scanned": files, "errors": len(errors),
            "advisories": len(findings) - len(errors), "rules_off": sorted(disabled()), "findings": findings,
            "passed": not errors and not disabled()}


# Each rule: a sample it must flag and a sample it must leave alone.
SAMPLES = {
    "P1": [("a.html", "<p>[DRAFT] Soon</p>"), ("a.html", "<p>We draft plans with you.</p>")],
    "P2": [("a.css", ".x{color:#ff0000}"), ("tokens/base.css", ":root{--ink:#14213d}.x{color:var(--ink)}")],
    "P3": [("a.tsx", "<img\n  src={hero}\n  className=\"w-full\"\n/>"), ("a.tsx", "<img\n  src={hero}\n  alt=\"Team at work\"\n/>")],
    "P4": [("a.css", ".x{transition: all .2s}"), ("a.css", ".x{transition: opacity .2s, transform .2s}")],
    "P5": [("a.tsx", "<button className=\"outline-none px-3\">Go</button>"),
           ("a.tsx", "<button className=\"focus-visible:ring-2 px-3 outline-none\">Go</button>")],
    "P7": [("a.html", "<title>Top SEO | Small Business SEO | (214) 555-0182</title>"), ("a.html", "<title>Northfield Studio: marketing that pays</title>")],
    "P8": [("a.html", "<nav><a href='/a'>Affordable SEO &amp; Marketing Services | (214) 555-0182</a></nav>"), ("a.html", "<nav><a href='/a'>Services</a></nav>")],
}
EXTRA = [  # (rule, file, text, must_flag): cases the first draft of this tool got wrong
    ("P5", "b.css", "button{outline:none}", True),
    ("P5", "b.css", "button{outline:none}button:focus-visible{outline:3px solid #f59e0b}", False),
    ("P2", "b.css", ".x{--brand-color:#123456}", False),
    ("P2", "b.tsx", "<a href=\"#feed\" className=\"bg-[#ff0000]\">x</a>", True),
    ("P2", "b.html", "<a href=\"#feed\">Jump</a>", False),
    ("P4", "b.tsx", "<div className=\"transition-all\">x</div>", True),
    ("P1", "b.md", "Lorem ipsum dolor sit amet", True),
]


def selftest():
    fails = 0
    off = disabled()

    def check(rule, name, text, must_flag, strict=False):
        nonlocal fails
        got = {f["rule"] for f in scan_text(name, pathlib.PurePosixPath(name), text, strict)}
        ok = (rule in got) == must_flag
        print(("ok   " if ok else "FAIL ") + rule + (" flags " if must_flag else " leaves ") + name + ": " + text[:50].replace("\n", " "))
        fails += 0 if ok else 1

    for rule, (bad, good) in SAMPLES.items():
        check(rule, bad[0], bad[1], True)
        check(rule, good[0], good[1], False)
    for rule, name, text, must in EXTRA:
        check(rule, name, text, must)
    check("P6", "c.html", "<h1>#1 Texas SEO Services</h1>", True)
    check("P6", "c.html", "<h1>SEO services for Texas firms</h1>", False)
    with tempfile.TemporaryDirectory() as d:
        pathlib.Path(d, "index.html").write_text("<title>Fine title for a test page</title><nav><a href='/'>Home</a></nav><p>Clean.</p>", encoding="utf-8")
        r = scan_tree(d)
        ok = r["passed"] is (not off) and r["errors"] == 0
        print(("ok   " if ok else "FAIL ") + "clean folder: passed=" + str(r["passed"]) + ", rules off=" + str(r["rules_off"]))
        fails += 0 if ok else 1
        pathlib.Path(d, "claim.html").write_text("<p>The best agency in Texas</p>", encoding="utf-8")
        a, s = scan_tree(d), scan_tree(d, strict_claims=True)
        ok = ("P6" in off) or (a["errors"] == 0 and a["advisories"] == 1 and s["errors"] == 1)
        print(("ok   " if ok else "FAIL ") + "a claim is advisory by default and an error with --strict-claims")
        fails += 0 if ok else 1
    print(("SELF-TEST RED" if fails else "SELF-TEST GREEN") + ": " + str(fails) + " failure(s)" + (", with " + ",".join(sorted(off)) + " switched off" if off else ""))
    return 1 if fails else 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1 or not pathlib.Path(args[0]).is_dir():
        print("usage: frontend_preflight.py <folder> [--json] [--strict-claims]", file=sys.stderr)
        return 1
    r = scan_tree(args[0], "--strict-claims" in argv)
    if "--json" in argv:
        print(json.dumps(r, indent=2))
    else:
        for f in r["findings"]:
            print(f["rule"] + " " + f["severity"] + " " + f["file"] + ":" + str(f["line"]) + " " + f["message"])
        print("PASS" if r["passed"] else ("FAIL, " + str(r["errors"]) + " error(s)" if r["errors"] else "NOT A PASS: rules were switched off"))
    return 0 if r["passed"] else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:  # a crash must never read as a pass
        print("preflight error: " + repr(e), file=sys.stderr)
        sys.exit(1)
