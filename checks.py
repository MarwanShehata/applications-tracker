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
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse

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

# AI-training / annotation contracts: an authorized adjacent family for the
# AI-training lane. The user's 6 December widening decision added AI-training
# platforms to the net, and these contracts are titled by task rather than by
# job family, so they need their own vocabulary.
AI_TRAINING_STRONG = [
    "ai trainer", "ai training", "ai tutor", "llm trainer", "llm evaluation",
    "ai evaluator", "ai annotator", "data annotator", "data annotation",
    "data quality", "subject matter expert", "arabic stem", "stem ai",
    "model evaluator", "ai rater", "ai data", "prompt writer", "prompt evaluator",
]

# the role noun counts too: contracts are often titled "AI Evaluation Specialist"
# rather than with the agent noun "evaluator"
AI_TRAINING_ROLE_WORDS = ["trainer", "annotator", "evaluator", "evaluation", "rater", "reviewer"]

AI_TRAINING_CONTEXT_WORDS = ["ai", "llm", "stem", "arabic", "data", "model",
                             "language", "contract", "annotation"]

TRACK_ALIASES = {
    "fe": "fe", "frontend": "fe", "front-end": "fe",
    "me": "me", "mechanical": "me",
    "ot": "ot", "other": "ot", "adjacent": "ot",
}

# --- email rules (edit here only) -----------------------------------------

BANNED_EMAIL_TOKENS = ["ЕСКД", "ГОСТ"]

URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")
DATA_ROW_URL_RE = re.compile(r'u:"([^"]*)"')


# --- record keeping --------------------------------------------------------

SUBMISSIONS_LOG = "submissions.log"
LOG_HEADER = (
    "# submissions.log - written only by `python checks.py submit`\n"
    "# columns: timestamp | company | title | url | track | row_date | letter_sha256 | source\n"
    "# source=gate means the row went through the gate; source=backfill marks rows that predate it\n"
)

CLAIMS_DIR = "claims"
REMOVALS_LOG = "removals.log"
REMOVALS_HEADER = (
    "# removals.log - one line per row deliberately removed from data.js\n"
    "# columns: timestamp | company | url | row_date | reason\n"
)

STATUS_LOG = "status.log"
STATUS_HEADER = (
    "# status.log - append-only history of application status changes\n"
    "# columns: timestamp | company | url | row_date | status | source | note\n"
    "# source says where the change came from: email, hh-chat, platform-page, call, ui, applied\n"
)


def status_log_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), STATUS_LOG)


STATUS_STRAY_RE = re.compile(r"^status \(\d+\)\.log$")


def _stray_status_logs():
    """Files anywhere in the tree named like a renamed status.log ('status (2).log')."""
    root = os.path.dirname(os.path.abspath(__file__))
    found = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name not in (".git", "__pycache__")]
        for name in files:
            if STATUS_STRAY_RE.match(name):
                found.append(os.path.relpath(os.path.join(base, name), root))
    return sorted(found)


def _previous_status_entry_count():
    """Entries in status.log at the newest earlier commit that still had the file.

    Walks back past commits that deleted the file, so a delete followed by a short
    re-add cannot hide lost history. None when no earlier commit has the file.
    """
    revs = _git("rev-list", "--max-count=30", "HEAD")
    if revs.returncode != 0:
        return None
    for sha in revs.stdout.split()[1:]:
        shown = _git("show", "%s:%s" % (sha, STATUS_LOG))
        if shown.returncode != 0:
            continue
        return sum(1 for line in shown.stdout.splitlines()
                   if line.strip() and not line.startswith("#"))
    return None


def read_status_log():
    """Every status-change line as (line number, columns); comments and blanks skipped."""
    path = status_log_path()
    entries = []
    if not os.path.exists(path):
        return entries
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip() or line.startswith("#"):
                continue
            entries.append((number, line.rstrip("\n").split("\t")))
    return entries


# query parameters that never identify a job
TRACKING_PARAMS = {
    "fbclid", "gclid", "yclid", "msclkid", "ref", "referrer", "source", "from",
    "hhfrom", "hhtmfrom", "trk", "trackingid", "tracking_id", "mc_cid", "mc_eid",
    "si", "spm", "share", "shared", "src", "campaign",
}
# query parameters that do identify a job and must survive normalisation
JOB_PARAMS = {"gh_jid", "jobid", "vacancyid", "id", "jid", "job_id", "vacancy_id"}
STALE_CLAIM_MINUTES = 60

STATUS_VALUES = ["pending", "replied", "action", "interview", "rejected",
                 "ghosted", "comp", "accepted", "archived"]
TRACK_VALUES = ["fe", "me", "ot"]

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# --- helpers ---------------------------------------------------------------

def _boundary_hits(keywords, text):
    hits = []
    for k in keywords:
        pattern = r"(?<![a-z\u0430-\u044f0-9])" + re.escape(k) + r"(?![a-z\u0430-\u044f0-9])"
        if re.search(pattern, text):
            hits.append(k)
    return hits


def _ai_training_contract(text):
    """The matched phrase when the title is an AI-training or annotation contract."""
    hits = _match_terms(AI_TRAINING_STRONG, text)
    if hits:
        return hits[0]
    roles = _match_terms(AI_TRAINING_ROLE_WORDS, text)
    contexts = _match_terms(AI_TRAINING_CONTEXT_WORDS, text)
    if roles and contexts:
        return "%s, %s" % (roles[0], contexts[0])
    return ""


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
        return False, ("row: FAIL - track %r is not one of fe/me/ot "
                       "(fe frontend, me mechanical, ot adjacent or other)" % track)

    rows = _rows_from_data_js()
    if rows is None:
        return False, "row: FAIL - data.js not found next to checks.py (looked in %s)" % _data_js_path()
    for line in rows:
        match = DATA_ROW_URL_RE.search(line)
        if match and match.group(1).strip() and url_key(match.group(1)) == url_key(url):
            return False, "row: FAIL - url already in data.js\n  existing: " + line.strip()[:300]

    return True, "row ok: %s | %s | %s | %s" % (date, company, title, family)


def classify_title(title):
    """Return (bucket, reason) where bucket is core, adjacent or rejected."""
    low = title.lower()

    tutoring = _match_terms(TUTORING_TERMS, low)
    if tutoring:
        return "rejected", "tutoring/teaching is out of scope always (%r)" % tutoring[0]

    if _ai_training_contract(low):
        return "adjacent", "AI training / annotation contract (%s)" % _ai_training_contract(low)

    senior = _match_terms(SENIOR_TERMS, low)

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
        reason = "frontend (%s)" % frontend[0]
        if senior:
            return "core-warning", reason
        return "core", reason
    if mechanical:
        reason = "mechanical design (%s)" % mechanical[0]
        if senior:
            return "core-warning", reason
        return "core", reason

    if senior:
        return "rejected", "senior-level role outside both core families (%r)" % senior[0]

    adjacent = _match_terms(ADJACENT_TERMS, low)
    if adjacent:
        return "adjacent", "adjacent junior work (%s)" % adjacent[0]

    return "rejected", "neither a core family nor adjacent junior work"


def check_fit(title, scope="core"):
    bucket, reason = classify_title(title)

    if bucket == "core":
        return True, "fit ok: core - %s" % reason

    if bucket == "core-warning":
        return True, "fit ok: core, senior-level, allowed with warning - %s" % reason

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


# --- data.js rows, the record, and the gate --------------------------------

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ROW_FIELD_RE = re.compile(r'(?:^|[{,])\s*([a-z]+):"((?:[^"\\]|\\.)*)"')


def _parse_row_fields(line):
    return {key: value for key, value in ROW_FIELD_RE.findall(line)}


def _parse_row_date(value):
    """Accept 'Dec 27', 'Before Dec 23' and 'Feb 2025'. Return (month, day, year) or None."""
    text = value.strip()
    if text.lower().startswith("before "):
        text = text[7:].strip()
    match = re.match(r"^([A-Za-z]{3})[a-z]*\s+(\d{1,2})$", text)
    if match:
        month = match.group(1).title()
        day = int(match.group(2))
        if month in MONTHS and 1 <= day <= 31:
            return month, day, None
        return None
    match = re.match(r"^([A-Za-z]{3})[a-z]*\s+(\d{4})$", text)
    if match:
        month = match.group(1).title()
        if month in MONTHS:
            return month, None, int(match.group(2))
        return None
    return None


def _row_line(fields):
    order = ["d", "p", "c", "r", "ar", "cl", "u", "s", "t"]
    parts = []
    for key in order:
        parts.append('%s:%s' % (key, json.dumps(fields.get(key, ""), ensure_ascii=False)))
    return "  {" + ",".join(parts) + "},"


def _read_data_js():
    path = _data_js_path()
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _data_rows():
    text = _read_data_js()
    return [(number, line.strip()) for number, line in enumerate(text.split("\n"), 1)
            if line.strip().startswith("{d:")]


def _insert_row(text, row_line):
    anchor = "window.APPS = [\n"
    if anchor not in text:
        raise ValueError("data.js has no 'window.APPS = [' line")
    return text.replace(anchor, anchor + row_line + "\n", 1)


def _log_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), SUBMISSIONS_LOG)


def _read_log():
    path = _log_path()
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return [line.rstrip("\n") for line in handle if line.strip() and not line.startswith("#")]


def _log_key(parts):
    """The matching key between a row and a log line: company, url, row date."""
    return (parts[1].strip(), url_key(parts[3]), parts[5].strip())


def _git(*args):
    return subprocess.run(["git"] + list(args),
                          cwd=os.path.dirname(os.path.abspath(__file__)),
                          capture_output=True, text=True)


def _today_row_date():
    today = datetime.date.today()
    return "%s %d" % (MONTHS[today.month - 1], today.day)


def check_submit(options, commit=True, allow_outside=None):
    """Validate one application and, if it passes, write the row and the log line.

    allow_outside carries the reason recorded on an out-of-family claim, so a
    claim that was accepted with a recorded override can still be recorded.
    """
    title = options["title"]
    company = options["company"]
    url = options["url"]
    track = options["track"]
    letter = options.get("letter")
    links = options.get("links") or []

    ok, message = check_fit(title, "any")
    if not ok:
        if not (allow_outside or "").strip():
            return False, message + "\nsubmit: FAIL - nothing written, nothing logged"

    for link in links:
        ok, message = check_url(link)
        if not ok:
            return False, message + "\nsubmit: FAIL - nothing written, nothing logged"

    if not (options.get("description") or "").strip():
        return False, ("row: FAIL - description (ar) is empty; every row carries a short Arabic "
                       "description of the job. Pass it as 'description' in the claim row, or with "
                       "--description on done.\nsubmit: FAIL - nothing written, nothing logged")

    letter_sha = "-"
    if letter:
        ok, message = check_email(letter)
        if not ok:
            return False, message + "\nsubmit: FAIL - nothing written, nothing logged"
        with open(letter, "rb") as handle:
            letter_sha = hashlib.sha256(handle.read()).hexdigest()

    row_date = options.get("date") or _today_row_date()
    parsed_date = _parse_row_date(row_date)
    if not parsed_date:
        return False, ("row: FAIL - date %r is not a tracker date (expected e.g. 'Dec 28')\n"
                       "submit: FAIL - nothing written, nothing logged" % row_date)
    month, day, year = parsed_date
    iso_date = "%04d-%02d-%02d" % (year or datetime.date.today().year,
                                   MONTHS.index(month) + 1, day or 1)

    row = {
        "date": iso_date,
        "company": company,
        "title": title,
        "url": url,
        "track": track,
    }
    ok, message = check_row(json.dumps(row, ensure_ascii=False))
    if not ok:
        return False, message + "\nsubmit: FAIL - nothing written, nothing logged"

    fields = {
        "d": row_date,
        "p": options.get("platform") or "hh.ru",
        "c": company,
        "r": title,
        "ar": options.get("description") or "",
        "cl": options.get("letter_label") or ("Cover letter sent" if letter else "No letter"),
        "u": url,
        "s": options.get("status") or "pending",
        "t": track,
    }

    data_before = _read_data_js()
    log_before = ""
    if os.path.exists(_log_path()):
        with open(_log_path(), encoding="utf-8") as handle:
            log_before = handle.read()
    else:
        log_before = LOG_HEADER

    data_after = _insert_row(data_before, _row_line(fields))
    timestamp = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    log_line = "\t".join([timestamp, company, title, url, track, fields["d"], letter_sha, "gate"])
    log_after = log_before + ("" if log_before.endswith("\n") or not log_before else "\n") + log_line + "\n"

    with open(_data_js_path(), "w", encoding="utf-8") as handle:
        handle.write(data_after)
    with open(_log_path(), "w", encoding="utf-8") as handle:
        handle.write(log_after)

    if not commit:
        return True, "submit ok (row and log written, commit deferred)"

    added = _git("add", "data.js", SUBMISSIONS_LOG)
    committed = _git("commit", "-m", "submit: %s - %s" % (company, title))
    if added.returncode != 0 or committed.returncode != 0:
        with open(_data_js_path(), "w", encoding="utf-8") as handle:
            handle.write(data_before)
        with open(_log_path(), "w", encoding="utf-8") as handle:
            handle.write(log_before)
        detail = (committed.stderr or added.stderr or "").strip().splitlines()
        return False, ("submit: FAIL - git could not record the submission (%s); files restored"
                       % (detail[0] if detail else "unknown git error"))

    sha = _git("rev-parse", "--short", "HEAD").stdout.strip()
    return True, "submit ok: %s | %s | %s | row and log line committed (%s)" % (company, title, track, sha)


def normalise_url(url):
    """Canonical form for hashing and duplicate checks.

    Lowercases scheme and host, drops tracking parameters, keeps job identifiers,
    drops the fragment and a trailing slash on the path.
    """
    text = (url or "").strip()
    if not text:
        return ""
    if text.lower().startswith("mailto:"):
        return text.lower()
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        return text

    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path
    if path.endswith("/"):
        path = path.rstrip("/")
    query = []
    for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered in JOB_PARAMS:
            query.append((key, value))
            continue
        if lowered in TRACKING_PARAMS or lowered.startswith("utm_"):
            continue
        query.append((key, value))
    return urllib.parse.urlunsplit((scheme, netloc, path, urllib.parse.urlencode(query), ""))


def url_key(url):
    """The comparison key used for duplicates and record matching."""
    return normalise_url(url)


def read_removals():
    """Rows deliberately removed: (company, url_key, row_date) -> reason."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), REMOVALS_LOG)
    removals = {}
    if not os.path.exists(path):
        return removals
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 4:
                continue
            reason = parts[4] if len(parts) > 4 else ""
            removals[(parts[1].strip(), url_key(parts[2]), parts[3].strip())] = reason
    return removals


def claims_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), CLAIMS_DIR)


def load_claims():
    """Every claim file, with its filename added as 'file'."""
    directory = claims_dir()
    claims = []
    if not os.path.isdir(directory):
        return claims
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(directory, name)
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            claims.append({"file": name, "status": "unreadable"})
            continue
        if isinstance(data, dict):
            data["file"] = name
            claims.append(data)
    return claims


def js_syntax_problem(text):
    """Why data.js would not parse as JavaScript, or None if it parses.

    A row can satisfy every field check and still be invalid JavaScript, which
    blanks the whole page, so this runs before anything else in validate.
    """
    node = shutil.which("node")
    if node:
        import tempfile
        handle = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8")
        try:
            handle.write(text)
            handle.close()
            result = subprocess.run([node, "--check", handle.name], capture_output=True, text=True)
        finally:
            os.unlink(handle.name)
        if result.returncode == 0:
            return None
        detail = (result.stderr or "").strip().splitlines()
        message = next((line.strip() for line in detail if line.strip().startswith("SyntaxError")), "")
        where = detail[0].strip() if detail else "node --check failed"
        if re.match(r"^/|^[A-Za-z]:", where):
            where = ""
        return "data.js does not parse as JavaScript (%s)" % (message or where or "node --check failed")
    # No node here: reject any row whose value is not a plain quoted string.
    for number, line in _data_rows():
        bare = re.sub(r'"(?:[^"\\]|\\.)*"', '', line)
        if re.search(r"[^A-Za-z0-9_{},:\s\[\]\-]", bare):
            return ("data.js does not parse as JavaScript (row %d has a value that is not a quoted "
                    "string; install node for a full parse)" % number)
    return None


def check_validate():
    """Validate every row in data.js and its match against submissions.log."""
    problems = []
    syntax = js_syntax_problem(_read_data_js())
    if syntax:
        return False, "validate: FAIL - " + syntax
    rows = _data_rows()
    removals = read_removals()

    for number, line in rows:
        fields = _parse_row_fields(line)
        for required in ("d", "p", "c", "r", "s", "t"):
            if not fields.get(required, "").strip():
                problems.append("row %d: missing field %r" % (number, required))
        if not _parse_row_date(fields.get("d", "")):
            problems.append("row %d: date %r is not a real date" % (number, fields.get("d", "")))
        if not fields.get("ar", "").strip():
            problems.append("row %d: description (ar) is empty" % number)
        if fields.get("t") not in TRACK_VALUES:
            problems.append("row %d: track %r is not one of %s"
                            % (number, fields.get("t"), "/".join(TRACK_VALUES)))
        if fields.get("s") not in STATUS_VALUES:
            problems.append("row %d: status %r is not one of %s"
                            % (number, fields.get("s"), "/".join(STATUS_VALUES)))
        if EMAIL_RE.search(line):
            problems.append("row %d: contains an email address (redact it)" % number)
        if fields.get("u") and not re.match(r"^(https?://|mailto:)", fields["u"]):
            problems.append("row %d: url %r is not a URL" % (number, fields["u"]))

    seen = {}
    for number, line in rows:
        fields = _parse_row_fields(line)
        url = fields.get("u", "")
        if not url:
            continue
        key = (url_key(url), fields.get("c", ""), fields.get("r", ""))
        if key in seen:
            problems.append("row %d: duplicate posting of %r at %s (first at row %d)"
                            % (number, key[1], url, seen[key]))
        else:
            seen[key] = number

    import collections
    row_keys = collections.Counter(
        (fields.get("c", "").strip(), url_key(fields.get("u", "")), fields.get("d", "").strip())
        for _, line in rows for fields in [_parse_row_fields(line)])
    log_keys = collections.Counter()
    log_lines = _read_log()
    for index, line in enumerate(log_lines, 1):
        parts = line.split("\t")
        if len(parts) < 6:
            problems.append("log line %d: expected 6+ tab-separated columns" % index)
            continue
        log_keys[_log_key(parts)] += 1

    for key, count in row_keys.items():
        have = log_keys.get(key, 0)
        if have < count:
            problems.append("row without a log line: company=%r url=%r date=%r (%d missing)"
                            % (key[0], key[1], key[2], count - have))
    for key, count in log_keys.items():
        have = row_keys.get(key, 0)
        if count > have and key not in removals:
            problems.append("log line without a row: company=%r url=%r date=%r (%d unmatched, "
                            "no removal marker in %s)" % (key[0], key[1], key[2], count - have, REMOVALS_LOG))

    backfill_keys = collections.Counter()
    for line in log_lines:
        parts = line.split("\t")
        if len(parts) >= 8 and parts[7] == "backfill":
            backfill_keys[_log_key(parts)] += 1

    row_status = {}
    for _, line in rows:
        fields = _parse_row_fields(line)
        row_status[(fields.get("c", "").strip(), url_key(fields.get("u", "")),
                    fields.get("d", "").strip())] = fields.get("s", "")

    status_entries = read_status_log()
    if not os.path.exists(status_log_path()):
        problems.append("status.log is missing (the status history is gone)")
    elif not status_entries:
        problems.append("status.log has no entries")
    else:
        previous_entries = _previous_status_entry_count()
        if previous_entries is not None and len(status_entries) < previous_entries:
            problems.append("status.log has %d entries but the previous commit had %d "
                            "(history was lost)" % (len(status_entries), previous_entries))
    for stray in _stray_status_logs():
        problems.append("%s: stray status log file (an upload landed under the wrong name)" % stray)
    latest_status = {}
    last_stamp = {}
    for number, parts in status_entries:
        if len(parts) != 7:
            problems.append("status line %d: expected 7 tab-separated columns, got %d"
                            % (number, len(parts)))
            continue
        stamp_text, company, url, row_date, status, source, _note = [item.strip() for item in parts]
        try:
            stamp = datetime.datetime.fromisoformat(stamp_text)
        except ValueError:
            problems.append("status line %d: timestamp %r is not ISO 8601" % (number, stamp_text))
            continue
        if stamp.tzinfo is None:
            problems.append("status line %d: timestamp %r has no timezone offset" % (number, stamp_text))
        if status not in STATUS_VALUES:
            problems.append("status line %d: status %r is not one of %s"
                            % (number, status, "/".join(STATUS_VALUES)))
        if not source:
            problems.append("status line %d: source is empty (say where the change came from)" % number)
        key = (company, url_key(url), row_date)
        if key not in row_status:
            if key in removals:
                # the row was deliberately removed and its history folded into another row;
                # the entries stay so the history is not rewritten
                continue
            problems.append("status line %d: no row for company=%r url=%r date=%r"
                            % (number, company, url, row_date))
            continue
        previous = last_stamp.get(key)
        if previous and stamp < previous:
            problems.append("status line %d: %s is earlier than the entry before it (%s)"
                            % (number, stamp_text, previous.isoformat()))
        last_stamp[key] = stamp
        latest_status[key] = status

    for key, status in latest_status.items():
        if key in removals:
            continue
        current = row_status.get(key, "")
        if current != status:
            problems.append("row status %r does not match the last status line %r "
                            "(company=%r url=%r date=%r)"
                            % (current, status, key[0], key[1], key[2]))

    claims = load_claims()
    sent_keys = collections.Counter()
    now = datetime.datetime.now(datetime.timezone.utc)
    for claim in claims:
        if claim.get("status") == "unreadable":
            problems.append("claim %s: unreadable JSON" % claim["file"])
            continue
        key = (str(claim.get("company", "")).strip(), url_key(str(claim.get("url", ""))),
               str(claim.get("date", "")).strip())
        override = claim.get("override")
        if override:
            kind = override.get("kind") if isinstance(override, dict) else ""
            bucket, _reason = classify_title(str(claim.get("title", "")))
            if kind == "outside-family":
                if not str(override.get("reason", "")).strip():
                    problems.append("claim %s: outside-family override without a reason"
                                    % claim["file"])
            elif kind == "senior-in-family":
                if bucket not in ("core", "core-warning"):
                    problems.append("claim %s: senior override on a title outside both families (%r)"
                                    % (claim["file"], claim.get("title", "")))
            else:
                problems.append("claim %s: override with unknown kind %r"
                                % (claim["file"], kind))
        if claim.get("status") == "sent":
            if not claim.get("proof"):
                problems.append("claim %s: marked sent without a proof" % claim["file"])
            sent_keys[key] += 1
            if row_keys.get(key, 0) < 1 and key not in removals:
                problems.append("claim %s: sent but no matching row and no removal marker "
                                "(company=%r url=%r date=%r)" % (claim["file"], key[0], key[1], key[2]))
        elif claim.get("status") == "abandoned":
            if not str(claim.get("reason", "")).strip():
                problems.append("claim %s: abandoned without a reason" % claim["file"])
        elif claim.get("status") == "sending":
            opened = str(claim.get("opened", ""))
            try:
                opened_at = datetime.datetime.fromisoformat(opened)
            except ValueError:
                problems.append("claim %s: 'sending' with unreadable opened timestamp %r"
                                % (claim["file"], opened))
                continue
            age = (now - opened_at).total_seconds() / 60.0
            if age > STALE_CLAIM_MINUTES:
                problems.append("claim %s: still 'sending' after %d minutes (opened %s)"
                                % (claim["file"], int(age), opened))
        else:
            problems.append("claim %s: unknown status %r" % (claim["file"], claim.get("status")))

    for key, count in row_keys.items():
        covered = min(sent_keys.get(key, 0), count) + backfill_keys.get(key, 0)
        if covered < count:
            problems.append("row without a claim: company=%r url=%r date=%r (%d uncovered)"
                            % (key[0], key[1], key[2], count - covered))

    if problems:
        out = ["validate: FAIL - %d problem(s) in data.js / %s / %s"
               % (len(problems), SUBMISSIONS_LOG, CLAIMS_DIR)]
        out.extend("  " + problem for problem in problems[:40])
        if len(problems) > 40:
            out.append("  ... and %d more" % (len(problems) - 40))
        return False, "\n".join(out)
    return True, ("validate ok: %d rows, %d log lines, %d claims, %d status entries, "
                  "%d removal markers, no schema, date, track, status, duplicate, claim or record mismatches"
                  % (len(rows), len(log_lines), len(claims), len(status_entries), len(removals)))


USAGE = """usage: python checks.py <subcommand> ...

  submit --title T --company C --url U --track fe|me|ot [--link URL]... [--letter FILE]
                       the gate: validates the whole application, then writes the row into
                       data.js, appends submissions.log and commits both. Nothing else may
                       write rows.
  validate             check every row in data.js and its match against submissions.log
  url   <url>          check a URL against the canonical values
  row   <json>         validate a tracker row and reject duplicate URLs
  fit   [--scope any] <job title>
                       core families by default; --scope any also allows adjacent junior work
  email <file>         check a letter for banned tokens and foreign URLs"""


SUBMIT_FLAGS = {
    "title": "title", "company": "company", "url": "url", "track": "track",
    "letter": "letter", "platform": "platform", "description": "description",
    "status": "status", "date": "date", "letter-label": "letter_label",
}


def _parse_submit_flags(args):
    options = {"links": []}
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--link":
            if index + 1 >= len(args):
                return None
            options["links"].append(args[index + 1])
            index += 2
            continue
        if not arg.startswith("--"):
            return None
        name = arg[2:]
        if "=" in name:
            name, value = name.split("=", 1)
            index += 1
        else:
            if index + 1 >= len(args):
                return None
            value = args[index + 1]
            index += 2
        key = SUBMIT_FLAGS.get(name)
        if not key:
            return None
        options[key] = value
    return options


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
    elif command == "submit":
        options = _parse_submit_flags(argv[2:])
        if not options or not all(options.get(key) for key in ("title", "company", "url", "track")):
            print(USAGE)
            return 2
        ok, message = check_submit(options)
    elif command == "validate":
        if len(argv) != 2:
            print(USAGE)
            return 2
        ok, message = check_validate()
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
