#!/usr/bin/env python3
"""Deterministic pre-submit / pre-write checks for the applications tracker.

Standard library only. Run from a lane's workspace, with data.js next to this file:

    python checks.py url  "https://github.com/MarwanShehata"
    python checks.py row  '{"date":"2026-12-28","company":"Acme","title":"Frontend Developer","url":"https://example.com/job/1","track":"fe"}'
    python checks.py fit  "Junior Front-End Software Engineer"
    python checks.py email letter.txt

Exit codes: 0 pass, 1 fail, 2 bad usage.
"""

import datetime
import difflib
import json
import os
import re
import sys

# --- canonical values (edit here only) -------------------------------------

CANONICAL_URLS = [
    "https://marwanshehata.is-a.dev/",
    "https://github.com/MarwanShehata",
    "https://www.linkedin.com/in/MarwanShehata",
]

# --- job families (edit here only) ----------------------------------------

FRONTEND_KEYWORDS = [
    "react", "reactjs", "next.js", "nextjs", "next js", "frontend", "front-end",
    "front end", "javascript", "typescript", "web developer", "web developer",
    "vue", "angular", "svelte", "html", "css", "ui developer", "js developer",
]

MECHANICAL_KEYWORDS = [
    "конструктор", "инженер-конструктор", "инженер конструктор",
    "mechanical design", "mechanical engineer", "design engineer", "cad",
    "solidworks", "solid works", "simulation", "fea", "compressor",
    "machine design", "инженер-механик", "инженер механик", "механик",
]

# "full stack" only counts when the stack is JavaScript
FULLSTACK_KEYWORDS = ["full stack", "fullstack", "full-stack"]
FULLSTACK_JS_HINTS = ["js", "javascript", "typescript", "react", "next", "node"]

# titles that are never in his two families, whatever else they contain
REJECT_KEYWORDS = [
    "product manager", "project manager", "program manager", "data engineer",
    "ai engineer", "ml engineer", "machine learning engineer", "data scientist",
    "data analyst", "devops", "site reliability", "sales", "marketing",
    "recruiter", "talent acquisition", "accountant", "lawyer", "qa engineer",
    "test engineer", "business analyst", "system administrator",
]

TRACK_ALIASES = {
    "fe": "fe", "frontend": "fe", "front-end": "fe",
    "me": "me", "mechanical": "me",
}

# --- email rules (edit here only) -----------------------------------------

BANNED_EMAIL_TOKENS = ["ЕСКД", "ГОСТ"]

URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")
DATA_ROW_URL_RE = re.compile(r'u:"([^"]*)"')


# --- helpers ---------------------------------------------------------------

def _boundary_hits(keywords, text):
    hits = []
    for k in keywords:
        pattern = r"(?<![a-z\u0430-\u044f0-9])" + re.escape(k) + r"(?![a-z\u0430-\u044f0-9])"
        if re.search(pattern, text):
            hits.append(k)
    return hits


def _alignment(given, expected):
    width = max(len(given), len(expected))
    g = given.ljust(width)
    e = expected.ljust(width)
    marks = "".join("^" if g[i] != e[i] else " " for i in range(width))
    first = marks.find("^")
    if first < 0:
        first = 0
    start = max(0, first - 12)
    return [
        "  given:    " + g[start:],
        "  expected: " + e[start:],
        "            " + marks[start:],
    ]


def _data_js_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.js")


def _rows_from_data_js():
    """Yield (url, raw line) for every row in data.js next to this script."""
    path = _data_js_path()
    if not os.path.exists(path):
        return None
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip().startswith("{d:"):
                rows.append(line.rstrip("\n"))
    return rows


# --- checks ----------------------------------------------------------------

def check_url(value):
    if value in CANONICAL_URLS:
        return True, "url ok: matches %s" % value

    best = max(CANONICAL_URLS, key=lambda c: difflib.SequenceMatcher(None, value, c).ratio())
    lines = ["url: FAIL - %r is not a canonical URL" % value, "  closest:  " + best]
    lines.extend(_alignment(value, best))
    if value.rstrip("/") in [c.rstrip("/") for c in CANONICAL_URLS]:
        lines.append("  note: differs only by a trailing slash; the canonical value has no trailing slash here")
    return False, "\n".join(lines)


def check_row(raw):
    try:
        data = json.loads(raw)
    except ValueError as exc:
        return False, "row: FAIL - argument is not valid JSON (%s)" % exc
    if not isinstance(data, dict):
        return False, "row: FAIL - argument must be a JSON object"

    def pick(*keys):
        for key in keys:
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    date = pick("date", "d")
    company = pick("company", "c")
    title = pick("title", "role", "r")
    url = pick("url", "u")
    track = pick("track", "t")

    missing = [name for name, value in
               [("date", date), ("company", company), ("title", title), ("url", url), ("track", track)]
               if not value]
    if missing:
        return False, "row: FAIL - missing field(s): %s" % ", ".join(missing)

    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        return False, "row: FAIL - date %r is not YYYY-MM-DD" % date
    try:
        parsed = datetime.date.fromisoformat(date)
    except ValueError:
        return False, "row: FAIL - date %r is not a real calendar date" % date
    today = datetime.date.today()
    if parsed > today:
        return False, "row: FAIL - date %s is in the future (today is %s)" % (date, today.isoformat())

    family = TRACK_ALIASES.get(track.lower())
    if not family:
        return False, "row: FAIL - track %r is not one of fe/me (his two families)" % track

    rows = _rows_from_data_js()
    if rows is None:
        return False, "row: FAIL - data.js not found next to checks.py (looked in %s)" % _data_js_path()
    for line in rows:
        match = DATA_ROW_URL_RE.search(line)
        if match and match.group(1).strip() == url:
            return False, "row: FAIL - url already in data.js\n  existing: " + line.strip()[:300]

    return True, "row ok: %s | %s | %s | %s" % (date, company, title, family)


def check_fit(title):
    low = title.lower()

    rejected = _boundary_hits(REJECT_KEYWORDS, low)
    if rejected:
        return False, ("fit: FAIL - %r is outside his two families (rejected on %r: senior/other-track roles "
                       "like Product Manager, AI Engineer, Data Engineer are not a fit)" % (title, rejected[0]))

    frontend = _boundary_hits(FRONTEND_KEYWORDS, low)
    mechanical = _boundary_hits(MECHANICAL_KEYWORDS, low)

    fullstack = _boundary_hits(FULLSTACK_KEYWORDS, low)
    if fullstack and not frontend:
        js_hits = _boundary_hits(FULLSTACK_JS_HINTS, low)
        if js_hits:
            frontend = frontend + ["full stack (" + js_hits[0] + ")"]

    if frontend:
        return True, "fit ok: frontend (%s)" % frontend[0]
    if mechanical:
        return True, "fit ok: mechanical design (%s)" % mechanical[0]
    return False, "fit: FAIL - %r is in neither family (frontend/JS or mechanical design)" % title


def check_email(path):
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError as exc:
        return False, "email: FAIL - cannot read %s (%s)" % (path, exc)

    problems = []
    for number, line in enumerate(lines, 1):
        for token in BANNED_EMAIL_TOKENS:
            if token in line:
                problems.append((number, token, line.strip()))
        for match in URL_RE.finditer(line):
            found = match.group(0).rstrip(".,;:")
            if found not in CANONICAL_URLS:
                problems.append((number, found, line.strip()))

    if problems:
        out = ["email: FAIL - %d offending line(s) in %s" % (len(problems), path)]
        for number, why, line in problems:
            out.append("  line %d: [%s] %s" % (number, why, line[:160]))
        return False, "\n".join(out)
    return True, "email ok: %s (%d lines, no banned tokens, no foreign URLs)" % (path, len(lines))


USAGE = """usage: python checks.py <subcommand> ...

  url   <url>          check a URL against the canonical values
  row   <json>         validate a tracker row and reject duplicate URLs
  fit   <job title>    check the title is in one of his two families
  email <file>         check a letter for banned tokens and foreign URLs"""


def main(argv):
    if len(argv) < 2:
        print(USAGE)
        return 2
    command = argv[1]

    if command == "url":
        if len(argv) != 3:
            print(USAGE)
            return 2
        ok, message = check_url(argv[2])
    elif command == "row":
        if len(argv) != 3:
            print(USAGE)
            return 2
        ok, message = check_row(argv[2])
    elif command == "fit":
        if len(argv) < 3:
            print(USAGE)
            return 2
        ok, message = check_fit(" ".join(argv[2:]))
    elif command == "email":
        if len(argv) != 3:
            print(USAGE)
            return 2
        ok, message = check_email(argv[2])
    else:
        print(USAGE)
        return 2

    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
