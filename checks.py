#!/usr/bin/env python3
"""Deterministic pre-submit / pre-write checks for the applications tracker.

Standard library only. Run from a lane's workspace, with data.js next to this file:

    python checks.py url  "https://github.com/MarwanShehata"
    python checks.py row  '{"date":"2026-12-28","company":"Acme","title":"Frontend Developer","url":"https://example.com/job/1","track":"fe"}'
    python checks.py fit  "Junior Front-End Software Engineer"
    python checks.py fit --scope any "Специалист технической поддержки"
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

# core family 1: frontend / JS
FRONTEND_KEYWORDS = [
    "react", "reactjs", "next.js", "nextjs", "next js", "frontend", "front-end",
    "front end", "javascript", "typescript", "web developer",
    "vue", "angular", "svelte", "html", "css", "ui developer", "js developer",
]

# core family 2: mechanical design
MECHANICAL_KEYWORDS = [
    "конструктор", "инженер-конструктор", "инженер конструктор",
    "mechanical design", "mechanical engineer", "design engineer", "cad",
    "solidworks", "solid works", "simulation", "fea",
    "machine design", "инженер-механик", "инженер механик", "механик",
]

# "full stack" counts as frontend by default (the lane confirms the stack in the body)
FULLSTACK_KEYWORDS = ["full stack", "fullstack", "full-stack"]
FULLSTACK_JS_HINTS = ["js", "javascript", "typescript", "react", "next", "node"]

# adjacent junior work: inside his standing scope since 6 Dec (any junior or
# CV-adjacent remote role), but not one of the two core families.
# Cyrillic entries are stems and are matched as substrings.
ADJACENT_TERMS = [
    "support", "helpdesk", "help desk", "service desk", "customer support",
    "technical support", "поддержк", "поддержка", "сопровожд",
    "qa", "manual testing", "manual qa", "tester", "testing", "тестировщик",
    "тестирование", "контроль качества",
    "technical writer", "технический писатель", "техписател", "документац",
    "project assistant", "project coordinator", "product assistant",
    "operations assistant", "operations associate", "operations specialist",
    "operations coordinator", "product engineer", "product developer",
    "data analyst",
    "assistant", "ассистент", "помощник",
    "data entry", "ввод данных", "annotation", "annotator", "аннотац", "разметк",
    "operator", "оператор",
]

# junior qualifiers: with one of these, an out-of-track family below is treated
# as adjacent junior work instead of rejected
JUNIOR_TERMS = ["junior", "jr", "intern", "internship", "trainee", "graduate",
                "стажер", "стажёр", "младший"]

JUNIOR_OK_ADJACENT = ["product manager"]

# always rejected, whatever else the title says
SENIOR_TERMS = [
    "senior", "sr", "lead", "team lead", "tech lead", "principal", "staff",
    "head of", "director", "chief", "expert", "ведущий", "старший", "руководитель",
]

# job families outside both tracks
OUT_OF_TRACK_TERMS = [
    "product manager", "project manager", "program manager", "product owner",
    "data engineer", "data scientist", "analytics engineer",
    "ai engineer", "ml engineer", "machine learning engineer",
    "devops", "site reliability", "sre", "sales", "marketing", "recruiter",
    "recruiting", "talent acquisition", "finance", "financial", "accountant",
    "lawyer", "legal", "procurement", "business development",
]

# tutoring and teaching are out of scope always
TUTORING_TERMS = [
    "tutor", "tutoring", "teacher", "teaching", "репетитор", "преподавател",
    "учител", "препод",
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


def _match_terms(terms, text):
    """Match Latin terms on word boundaries and Cyrillic terms as stems."""
    hits = []
    for term in terms:
        if re.search(r"[\u0430-\u044f\u0451]", term):
            if term in text:
                hits.append(term)
        elif re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text):
            hits.append(term)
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


def classify_title(title):
    """Return (bucket, reason) where bucket is core, adjacent or rejected."""
    low = title.lower()

    tutoring = _match_terms(TUTORING_TERMS, low)
    if tutoring:
        return "rejected", "tutoring/teaching is out of scope always (%r)" % tutoring[0]

    senior = _match_terms(SENIOR_TERMS, low)
    if senior:
        return "rejected", "senior-level role (%r)" % senior[0]

    junior = _match_terms(JUNIOR_TERMS, low)
    if junior:
        for phrase in JUNIOR_OK_ADJACENT:
            if re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", low):
                return "adjacent", "junior adjacent work (%s, %s)" % (phrase, junior[0])

    outside = _match_terms(OUT_OF_TRACK_TERMS, low)
    if outside:
        return "rejected", "job family outside both tracks (%r)" % outside[0]

    frontend = _boundary_hits(FRONTEND_KEYWORDS, low)
    mechanical = _boundary_hits(MECHANICAL_KEYWORDS, low)

    if not frontend:
        # full stack counts as frontend by default; the lane still reads the
        # posting body to confirm the stack is JavaScript
        fullstack = _boundary_hits(FULLSTACK_KEYWORDS, low)
        if fullstack:
            js_hits = _boundary_hits(FULLSTACK_JS_HINTS, low)
            suffix = " (" + js_hits[0] + ")" if js_hits else ""
            frontend = ["full stack" + suffix]

    if frontend:
        return "core", "frontend (%s)" % frontend[0]
    if mechanical:
        return "core", "mechanical design (%s)" % mechanical[0]

    adjacent = _match_terms(ADJACENT_TERMS, low)
    if adjacent:
        return "adjacent", "adjacent junior work (%s)" % adjacent[0]

    return "rejected", "neither a core family nor adjacent junior work"


def check_fit(title, scope="core"):
    bucket, reason = classify_title(title)

    if bucket == "core":
        return True, "fit ok: core - %s" % reason

    if bucket == "adjacent":
        if scope == "any":
            return True, "fit ok: adjacent - %s" % reason
        return False, ("fit: FAIL - %r is adjacent, not core (%s); it passes only with --scope any"
                       % (title, reason))

    return False, "fit: FAIL - %r is rejected: %s" % (title, reason)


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
  fit   [--scope any] <job title>
                       core families by default; --scope any also allows adjacent junior work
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
        args = argv[2:]
        scope = "core"
        if args and (args[0] == "--scope" or args[0].startswith("--scope=")):
            if args[0].startswith("--scope="):
                scope = args[0].split("=", 1)[1]
                args = args[1:]
            else:
                if len(args) < 2:
                    print(USAGE)
                    return 2
                scope = args[1]
                args = args[2:]
            if scope not in ("core", "any"):
                print(USAGE)
                return 2
        if not args:
            print(USAGE)
            return 2
        ok, message = check_fit(" ".join(args), scope)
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
