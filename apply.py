#!/usr/bin/env python3
"""Two-phase claim protocol for the applications tracker.

    python apply.py claim '<json row>'   claim a vacancy before sending (pushed to the remote)
    python apply.py done <url> <proof>   record the send: claim + row + log, pushed
    python apply.py pending              list claims still in 'sending'
    python apply.py correct <url> <date> change named fields (company, title, description,
                                         date, url) on one existing row, its log line and its
                                         status entries, together
    python apply.py status <url> <date> <status> --source "..."  record a status change with its timestamp
    python apply.py history <url> <date> <status> --source "..." --at "..."  backfill one dated entry

A claim is a file in claims/, committed and pushed, so the exclusive create is a
real lock across lanes: the claim is only valid once it is on the remote.
Pull before claiming, and never force-push.

Exit codes: 0 pass, 1 fail, 2 bad usage.
"""

import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

import checks

HERE = os.path.dirname(os.path.abspath(__file__))
CLAIMS = os.path.join(HERE, checks.CLAIMS_DIR)


def claim_file(url):
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()[:16] + ".json"


def claim_names(url):
    """Both the raw and the normalised hash, so existing claim files keep resolving."""
    raw = claim_file(url)
    normalised = claim_file(checks.normalise_url(url))
    return [raw] if raw == normalised else [raw, normalised]


def claim_path(name):
    return os.path.join(CLAIMS, name)


def existing_claim(url):
    for name in claim_names(url):
        path = claim_path(name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                return name, handle.read()
    return None, None


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def git_env():
    """Run git with a clean environment: inherited GIT_* overrides break repo-local commands."""
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def git(*args):
    return subprocess.run(["git"] + list(args), cwd=HERE, capture_output=True, text=True,
                          env=git_env())


def pull():
    result = git("pull", "--ff-only")
    if result.returncode != 0:
        result = git("pull", "--rebase")
    detail = (result.stderr or result.stdout or "").strip().splitlines()
    return result.returncode == 0, (detail[0] if detail else "")


def push():
    result = git("push")
    detail = (result.stderr or result.stdout or "").strip().splitlines()
    return result.returncode == 0, (detail[0] if detail else "")


def undo_last_commit():
    """Drop our own last commit, leaving the tree as it was before it."""
    return git("reset", "--hard", "HEAD~1")


def normalise_row(raw):
    """Accept the row JSON with an ISO date or a tracker date ('Dec 28')."""
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("row must be a JSON object")
    fields = {
        "company": str(data.get("company") or data.get("c") or "").strip(),
        "title": str(data.get("title") or data.get("role") or data.get("r") or "").strip(),
        "url": str(data.get("url") or data.get("u") or "").strip(),
        "track": str(data.get("track") or data.get("t") or "").strip(),
    }
    date_value = str(data.get("date") or data.get("d") or datetime.date.today().isoformat()).strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_value):
        raise ValueError("date %r must be YYYY-MM-DD (this is the only accepted format)" % date_value)
    try:
        as_date = datetime.date.fromisoformat(date_value)
    except ValueError:
        raise ValueError("date %r is not a real calendar date" % date_value)
    fields["iso_date"] = date_value
    fields["date"] = "%s %d" % (checks.MONTHS[as_date.month - 1], as_date.day)
    for key in ("platform", "description", "letter", "letter_label", "status"):
        if data.get(key):
            fields[key] = str(data[key])
    return fields


def write_claim(row, override=None, inbox_check=None):
    os.makedirs(CLAIMS, exist_ok=True)
    name = claim_file(checks.normalise_url(row["url"]))
    payload = {
        "url": row["url"],
        "url_key": checks.normalise_url(row["url"]),
        "company": row["company"],
        "title": row["title"],
        "track": row["track"],
        "date": row["date"],
        "platform": row.get("platform", "hh.ru"),
        "description": row.get("description", ""),
        "letter": row.get("letter", ""),
        "letter_label": row.get("letter_label", ""),
        "status": "sending",
        "opened": now_iso(),
    }
    if override:
        payload["override"] = override
    if inbox_check:
        payload["inbox_check"] = inbox_check
    try:
        with open(claim_path(name), "x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except FileExistsError:
        with open(claim_path(name), encoding="utf-8") as handle:
            return name, handle.read()
    return name, None


def cmd_claim(raw, allow_senior=False, inbox_check=None, allow_outside=None):
    try:
        row = normalise_row(raw)
    except ValueError as exc:
        print("claim: FAIL - %s" % exc)
        return 1

    ok, detail = pull()
    if not ok:
        print("STOP - could not pull before claiming (%s); nothing claimed" % detail)
        return 1

    ok, message = checks.check_row(json.dumps({
        "date": row["iso_date"], "company": row["company"], "title": row["title"],
        "url": row["url"], "track": row["track"]}, ensure_ascii=False))
    if not ok:
        print(message)
        return 1
    ok, message = checks.check_fit(row["title"], "any")
    if not ok:
        if allow_outside is None:
            print(message)
            return 1
        if not allow_outside.strip():
            print("claim: FAIL - --allow-outside needs a reason; nothing claimed")
            return 1

    if not inbox_check or not inbox_check.strip():
        print("claim: FAIL - inbox duplicate search not recorded; pass --inbox-check \"<what you searched>\"")
        return 1

    bucket, _reason = checks.classify_title(row["title"])
    override = None
    if allow_outside:
        override = {"kind": "outside-family", "reason": allow_outside.strip(),
                    "title_as_posted": row["title"], "fit_bucket": bucket}
    if allow_senior:
        if bucket not in ("core", "core-warning"):
            print("claim: FAIL - --allow-senior only applies inside a core family; %r is %s"
                  % (row["title"], bucket))
            return 1
        override = {"kind": "senior-in-family", "title_as_posted": row["title"]}

    name, existing = existing_claim(row["url"])
    if existing:
        status = ""
        try:
            status = json.loads(existing).get("status", "")
        except ValueError:
            status = ""
        if status != "abandoned":
            print("STOP - this url is already claimed, do not send again (%s):\n%s" % (name, existing))
            return 1
        # an abandoned claim can be claimed again: the old file is replaced here and
        # stays in git history, so a parked job never blocks its own re-claim
        os.remove(claim_path(name))

    name, clash = write_claim(row, override, inbox_check)
    if clash:
        print("STOP - this url is already claimed, do not send again (%s):\n%s" % (name, clash))
        return 1

    git("add", os.path.join(checks.CLAIMS_DIR, name))
    committed = git("commit", "-m", "claim: %s - %s" % (row["company"], row["title"]))
    if committed.returncode != 0:
        undo_last_commit()
        detail = (committed.stderr or committed.stdout or "").strip().splitlines()
        print("STOP - could not commit the claim (%s); nothing claimed" % (detail[0] if detail else "git error"))
        return 1

    pushed, detail = push()
    if not pushed:
        undo_last_commit()
        ok, pull_detail = pull()
        if not ok:
            print("STOP - push rejected (%s) and the pull after it failed (%s); nothing claimed"
                  % (detail, pull_detail))
            return 1
        name, existing = existing_claim(row["url"])
        if existing:
            print("STOP - this url is already claimed, do not send again (%s):\n%s" % (name, existing))
            return 1
        name, clash = write_claim(row, override, inbox_check)
        if clash:
            print("STOP - this url is already claimed, do not send again (%s):\n%s" % (name, clash))
            return 1
        git("add", os.path.join(checks.CLAIMS_DIR, name))
        git("commit", "-m", "claim: %s - %s" % (row["company"], row["title"]))
        pushed, detail = push()
        if not pushed:
            undo_last_commit()
            print("STOP - push rejected twice (%s); nothing claimed" % detail)
            return 1

    print("claimed, you may send")
    return 0


def append_status(company, url, row_date, status, source, note="", only_if_missing=False, at=None):
    """Append one line to status.log, creating it with its header when absent."""
    key = (company.strip(), checks.url_key(url), row_date.strip())
    if only_if_missing:
        for _number, parts in checks.read_status_log():
            if len(parts) == 7 and (parts[1].strip(), checks.url_key(parts[2]), parts[3].strip()) == key:
                return False
    path = checks.status_log_path()
    header = ""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        header = checks.STATUS_HEADER
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(header)
        handle.write("\t".join([at or now_iso(), company, url, row_date, status, source, note]) + "\n")
    return True


def cmd_history(url, row_date, status, source, note=None, at=None):
    """Append one status.log entry without touching the row's current status."""
    if not url or not row_date or not status:
        print("history: FAIL - a url, a row date and a status are required")
        return 1
    if not (source or "").strip():
        print("history: FAIL - say where the event came from with --source")
        return 1
    if status not in checks.STATUS_VALUES:
        print("history: FAIL - %r is not one of %s" % (status, "/".join(checks.STATUS_VALUES)))
        return 1
    if not at:
        print("history: FAIL - --at is required: a backfilled entry needs the real timestamp")
        return 1
    try:
        stamp = datetime.datetime.fromisoformat(at.strip())
    except ValueError:
        print("history: FAIL - --at %r is not ISO 8601" % at)
        return 1
    if stamp.tzinfo is None:
        print("history: FAIL - --at %r needs a timezone offset" % at)
        return 1
    try:
        as_date = datetime.date.fromisoformat(row_date.strip())
    except ValueError:
        print("history: FAIL - row date %r must be YYYY-MM-DD" % row_date)
        return 1
    tracker_date = "%s %d" % (checks.MONTHS[as_date.month - 1], as_date.day)

    def attempt():
        key = checks.url_key(url)
        matches = []
        for number, line in checks._data_rows():
            fields = checks._parse_row_fields(line)
            if checks.url_key(fields.get("u", "")) == key and fields.get("d", "").strip() == tracker_date:
                matches.append((number, fields))
        if not matches:
            print("history: FAIL - no row for %s dated %s" % (url, tracker_date))
            return False
        if len(matches) > 1:
            print("history: FAIL - %d rows match %s dated %s; refusing to guess" % (len(matches), url, tracker_date))
            return False
        number, fields = matches[0]
        current = fields.get("s", "").strip()
        if current != status:
            print("history: FAIL - row %d is %r, this entry says %r; history does not change a row's status. "
                  "Use `status` for a change, or reconcile the two first." % (number, current, status))
            return False
        company = fields.get("c", "").strip()
        existing = [(n, parts) for n, parts in checks.read_status_log()
                    if len(parts) == 7 and parts[1].strip() == company
                    and checks.url_key(parts[2]) == key and parts[3].strip() == tracker_date]
        if existing:
            last = existing[-1][1][0].strip()
            try:
                last_stamp = datetime.datetime.fromisoformat(last)
            except ValueError:
                last_stamp = None
            if last_stamp and stamp < last_stamp:
                print("history: FAIL - %s is earlier than the last entry for this row (%s)" % (at, last))
                return False
        path = checks.status_log_path()
        before = ""
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                before = handle.read()
        append_status(company, fields.get("u", ""), tracker_date, status, source.strip(),
                      (note or "").strip(), at=stamp.isoformat())
        ok, message = checks.check_validate()
        if not ok:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(before)
            print(message)
            print("history: FAIL - validate refused the entry; restored")
            return False
        git("add", checks.STATUS_LOG)
        committed = git("commit", "-m", "history: %s - %s - %s" % (company, status, at.strip()))
        if committed.returncode != 0:
            git("reset", "--hard", "HEAD")
            print("history: FAIL - git could not record the entry")
            return False
        pushed, detail = push()
        if not pushed:
            undo_last_commit()
            print("history: push rejected (%s)" % detail)
            return False
        print("history ok: %s | %s | %s | committed" % (company, status, at.strip()))
        return True

    ok, detail = pull()
    if not ok:
        print("history: FAIL - could not pull before recording (%s); nothing changed" % detail)
        return 1
    if attempt():
        return 0
    ok, detail = pull()
    if not ok:
        print("history: FAIL - retry could not pull (%s); nothing changed" % detail)
        return 1
    return 0 if attempt() else 1


def cmd_status(url, row_date, new_status, source, note=None, at=None):
    """Record a status change: one status.log line and the row's current status, together."""
    if not url or not row_date or not new_status:
        print("status: FAIL - a url, a row date and the new status are required")
        return 1
    if not (source or "").strip():
        print("status: FAIL - say where the change came from with --source")
        return 1
    if new_status not in checks.STATUS_VALUES:
        print("status: FAIL - %r is not one of %s" % (new_status, "/".join(checks.STATUS_VALUES)))
        return 1
    try:
        as_date = datetime.date.fromisoformat(row_date.strip())
    except ValueError:
        print("status: FAIL - row date %r must be YYYY-MM-DD" % row_date)
        return 1
    tracker_date = "%s %d" % (checks.MONTHS[as_date.month - 1], as_date.day)
    stamp = at.strip() if at else now_iso()
    try:
        parsed = datetime.datetime.fromisoformat(stamp)
    except ValueError:
        print("status: FAIL - timestamp %r is not ISO 8601" % stamp)
        return 1
    if parsed.tzinfo is None:
        print("status: FAIL - timestamp %r needs a timezone offset" % stamp)
        return 1

    def attempt():
        text = checks._read_data_js()
        key = checks.url_key(url)
        matches = []
        for number, line in checks._data_rows():
            fields = checks._parse_row_fields(line)
            if checks.url_key(fields.get("u", "")) == key and fields.get("d", "").strip() == tracker_date:
                matches.append((number, line, fields))
        if not matches:
            print("status: FAIL - no row for %s dated %s; nothing recorded" % (url, tracker_date))
            return False
        if len(matches) > 1:
            print("status: FAIL - %d rows match %s dated %s; refusing to guess"
                  % (len(matches), url, tracker_date))
            return False
        number, line, fields = matches[0]
        if fields.get("s", "").strip() == new_status:
            print("status: FAIL - row %d is already %r; nothing recorded" % (number, new_status))
            return False
        changed = dict(fields)
        changed["s"] = new_status
        new_line = checks._row_line(changed).lstrip()
        new_text = text.replace(line, new_line, 1)

        log_before = ""
        path = checks.status_log_path()
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                log_before = handle.read()

        append_status(fields.get("c", "").strip(), fields.get("u", ""), tracker_date,
                      new_status, source.strip(), (note or "").strip(), at=stamp)
        with open(checks._data_js_path(), "w", encoding="utf-8") as handle:
            handle.write(new_text)

        ok, message = checks.check_validate()
        if not ok:
            with open(checks._data_js_path(), "w", encoding="utf-8") as handle:
                handle.write(text)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(log_before)
            print(message)
            print("status: FAIL - validate refused the change; files restored")
            return False

        git("add", "data.js", checks.STATUS_LOG)
        committed = git("commit", "-m", "status: %s - %s - %s"
                        % (fields.get("c", "").strip(), new_status, url))
        if committed.returncode != 0:
            git("reset", "--hard", "HEAD")
            detail = (committed.stderr or committed.stdout or "").strip().splitlines()
            print("status: FAIL - git could not record the change (%s); files restored"
                  % (detail[0] if detail else "git error"))
            return False
        pushed, detail = push()
        if not pushed:
            undo_last_commit()
            print("status: push rejected (%s)" % detail)
            return False
        sha = git("rev-parse", "--short", "HEAD").stdout.strip()
        print("status ok: %s | %s -> %s | %s | committed (%s)"
              % (fields.get("c", "").strip(), fields.get("s", ""), new_status, stamp, sha))
        return True

    ok, detail = pull()
    if not ok:
        print("status: FAIL - could not pull before recording (%s); nothing changed" % detail)
        return 1
    if attempt():
        return 0
    ok, detail = pull()
    if not ok:
        print("status: FAIL - retry could not pull (%s); nothing changed" % detail)
        return 1
    return 0 if attempt() else 1


def record(claim, name, proof, applied_at=None, opening_status="pending", opening_source="applied"):
    """Write the row and the log line, and flip the claim to sent."""
    override = claim.get("override") or {}
    allow_outside = None
    if isinstance(override, dict) and override.get("kind") == "outside-family":
        allow_outside = override.get("reason")
    options = {
        "title": claim["title"],
        "company": claim["company"],
        "url": claim["url"],
        "track": claim["track"],
        "date": claim.get("date"),
        "platform": claim.get("platform"),
        "description": claim.get("description"),
        "letter": claim.get("letter") or None,
        "letter_label": claim.get("letter_label") or None,
        "status": opening_status,
    }
    ok, message = checks.check_submit(options, commit=False, allow_outside=allow_outside)
    if not ok:
        return False, message

    claim["status"] = "sent"
    claim["proof"] = proof
    claim["closed"] = now_iso()
    with open(claim_path(name), "w", encoding="utf-8") as handle:
        json.dump(claim, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    append_status(claim["company"], claim["url"], claim.get("date", ""),
                  opening_status, opening_source,
                  "first known event for this application", only_if_missing=True,
                  at=applied_at)
    return True, "recorded"


def cmd_done(url, proof, description=None, applied_at=None, opening_status="pending", opening_source="applied"):
    if not url or not proof.strip():
        print("done: FAIL - both a url and a non-empty proof are required")
        return 1

    ok, detail = pull()
    if not ok:
        print("done: FAIL - could not pull before recording (%s)" % detail)
        return 1

    name, existing = existing_claim(url)
    if not existing:
        print("done: FAIL - no claim for %s; run 'apply.py claim' first" % url)
        return 1
    claim = json.loads(existing)
    if claim.get("status") == "sent":
        print("done: FAIL - %s is already recorded as sent" % name)
        return 1

    if description and description.strip():
        claim["description"] = description.strip()

    if applied_at:
        try:
            parsed = datetime.datetime.fromisoformat(applied_at.strip())
        except ValueError:
            print("done: FAIL - --applied-at %r is not ISO 8601" % applied_at)
            return 1
        if parsed.tzinfo is None:
            print("done: FAIL - --applied-at %r needs a timezone offset" % applied_at)
            return 1
        applied_at = applied_at.strip()
    if opening_status not in checks.STATUS_VALUES:
        print("done: FAIL - --opening-status %r is not one of %s"
              % (opening_status, "/".join(checks.STATUS_VALUES)))
        return 1
    if not (opening_source or "").strip():
        print("done: FAIL - --opening-source cannot be empty")
        return 1
    claim["status"] = opening_status
    ok, message = record(claim, name, proof.strip(), applied_at, opening_status, opening_source.strip())
    if not ok:
        print(message)
        return 1

    git("add", "data.js", checks.SUBMISSIONS_LOG, checks.STATUS_LOG, os.path.join(checks.CLAIMS_DIR, name))
    git("commit", "-m", "apply: %s - %s" % (claim["company"], claim["title"]))
    pushed, detail = push()
    if not pushed:
        undo_last_commit()
        ok, pull_detail = pull()
        if not ok:
            print("done: FAIL - push rejected (%s) and the pull after it failed (%s); nothing recorded"
                  % (detail, pull_detail))
            return 1
        name, existing = existing_claim(url)
        if not existing:
            print("done: FAIL - push rejected and the claim disappeared after the pull; run claim again")
            return 1
        claim = json.loads(existing)
        if claim.get("status") == "sent":
            print("done: already recorded on the remote (%s)" % name)
            return 0
        ok, message = record(claim, name, proof.strip())
        if not ok:
            print(message)
            return 1
        git("add", "data.js", checks.SUBMISSIONS_LOG, checks.STATUS_LOG, os.path.join(checks.CLAIMS_DIR, name))
        git("commit", "-m", "apply: %s - %s" % (claim["company"], claim["title"]))
        pushed, detail = push()
        if not pushed:
            print("done: FAIL - PUSH REJECTED TWICE (%s). The row is committed locally but NOT on the "
                  "remote, so it is not recorded. Push by hand before doing anything else." % detail)
            return 1

    sha = git("rev-parse", "--short", "HEAD").stdout.strip()
    print("done: %s | %s | row, log and claim committed and pushed (%s)"
          % (claim["company"], claim["title"], sha))
    return 0


def cmd_correct(url, row_date, company=None, description=None, new_url=None,
                title=None, new_date=None, track=None):
    """Change named fields on one existing row and its log line, together."""
    if not url or not row_date:
        print("correct: FAIL - a url and a row date are required")
        return 1
    new_company = company.strip() if company else None
    new_description = description.strip() if description else None
    new_url = new_url.strip() if new_url else None
    new_title = title.strip() if title else None
    new_track = track.strip() if track else None
    if new_track and new_track not in checks.TRACK_VALUES:
        print("correct: FAIL - --track %r is not one of %s"
              % (new_track, "/".join(checks.TRACK_VALUES)))
        return 1
    if new_url and not re.match(r"^https?://", new_url):
        print("correct: FAIL - --url %r is not an http(s) URL" % new_url)
        return 1
    if not (new_company or new_description or new_url or new_title or new_date or new_track):
        print("correct: FAIL - nothing to change; pass --company, --title, --description, "
              "--date, --track and/or --url")
        return 1
    try:
        as_date = datetime.date.fromisoformat(row_date.strip())
    except ValueError:
        print("correct: FAIL - row date %r must be YYYY-MM-DD" % row_date)
        return 1
    tracker_date = "%s %d" % (checks.MONTHS[as_date.month - 1], as_date.day)
    new_tracker_date = None
    if new_date:
        try:
            as_new_date = datetime.date.fromisoformat(new_date.strip())
        except ValueError:
            print("correct: FAIL - new date %r must be YYYY-MM-DD" % new_date)
            return 1
        new_tracker_date = "%s %d" % (checks.MONTHS[as_new_date.month - 1], as_new_date.day)

    def attempt():
        text = checks._read_data_js()
        key = checks.url_key(url)
        matches = []
        for number, line in checks._data_rows():
            fields = checks._parse_row_fields(line)
            if checks.url_key(fields.get("u", "")) == key and fields.get("d", "").strip() == tracker_date:
                matches.append((number, line, fields))
        if not matches:
            print("correct: FAIL - no row for %s dated %s; nothing changed" % (url, tracker_date))
            return False
        if len(matches) > 1:
            print("correct: FAIL - %d rows match %s dated %s (rows %s); refusing to guess"
                  % (len(matches), url, tracker_date,
                     ", ".join(str(number) for number, _, _ in matches)))
            return False
        number, line, fields = matches[0]
        old_company = fields.get("c", "").strip()
        old_title = fields.get("r", "").strip()
        changed = dict(fields)
        if new_company:
            changed["c"] = new_company
        if new_title:
            changed["r"] = new_title
        if new_description:
            changed["ar"] = new_description
        if new_url:
            if any(checks.url_key(checks._parse_row_fields(other).get("u", "")) == checks.url_key(new_url)
                   for _n, other in checks._data_rows()):
                print("correct: FAIL - %s is already another row's url; nothing changed" % new_url)
                return False
            changed["u"] = new_url
        if new_tracker_date:
            changed["d"] = new_tracker_date
        if new_track:
            changed["t"] = new_track
        if changed == fields:
            print("correct: FAIL - row %d already holds those values; nothing changed" % number)
            return False
        new_line = checks._row_line(changed).lstrip()
        if line not in text:
            print("correct: FAIL - could not locate row %d in data.js; nothing changed" % number)
            return False
        new_text = text.replace(line, new_line, 1)

        submissions_path = checks._log_path()
        submissions_before = None
        if new_track and os.path.exists(submissions_path):
            with open(submissions_path, encoding="utf-8") as handle:
                submissions_before = handle.read()
            rows_log = submissions_before.split("\n")
            hit = None
            for index, entry in enumerate(rows_log):
                if not entry.strip() or entry.startswith("#"):
                    continue
                parts = entry.split("\t")
                if len(parts) >= 6 and checks._log_key(parts) == (old_company, key, tracker_date):
                    hit = index
                    break
            if hit is None:
                print("correct: FAIL - no submissions.log line for %s %s %s; nothing changed"
                      % (old_company, url, tracker_date))
                return False
            parts = rows_log[hit].split("\t")
            parts[4] = new_track
            rows_log[hit] = "\t".join(parts)
            with open(submissions_path, "w", encoding="utf-8") as handle:
                handle.write("\n".join(rows_log))

        log_path = checks._log_path()
        log_before = ""
        if os.path.exists(log_path):
            with open(log_path, encoding="utf-8") as handle:
                log_before = handle.read()
        log_lines = log_before.split("\n")
        hits = [index for index, entry in enumerate(log_lines)
                if entry.strip() and not entry.startswith("#")
                and checks._log_key(entry.split("\t")) == (old_company, key, tracker_date)]
        log_touch = bool(new_company or new_url or new_title or new_tracker_date)
        if log_touch and len(hits) != 1:
            print("correct: FAIL - %d log lines match the row (%s %s %s); refusing to guess"
                  % (len(hits), old_company, url, tracker_date))
            return False
        log_after = log_before
        if log_touch:
            parts = log_lines[hits[0]].split("\t")
            if new_company:
                parts[1] = new_company
            if new_title:
                parts[2] = new_title
            if new_url:
                parts[3] = new_url
            if new_tracker_date:
                parts[5] = new_tracker_date
            log_lines[hits[0]] = "\t".join(parts)
            log_after = "\n".join(log_lines)

        with open(checks._data_js_path(), "w", encoding="utf-8") as handle:
            handle.write(new_text)
        if log_touch:
            with open(log_path, "w", encoding="utf-8") as handle:
                handle.write(log_after)

        claim_path_touched = None
        claim_before = None
        for name in sorted(os.listdir(CLAIMS)):
            if not name.endswith(".json"):
                continue
            candidate = os.path.join(CLAIMS, name)
            try:
                with open(candidate, encoding="utf-8") as handle:
                    data = json.load(handle)
            except (OSError, ValueError):
                continue
            if (checks.url_key(str(data.get("url", ""))) == key
                    and str(data.get("company", "")).strip() == old_company):
                claim_path_touched = candidate
                with open(candidate, encoding="utf-8") as handle:
                    claim_before = handle.read()
                if new_url:
                    data["url"] = new_url
                    data["url_key"] = checks.url_key(new_url)
                if new_company:
                    data["company"] = new_company
                if new_title:
                    data["title"] = new_title
                if new_tracker_date:
                    data["date"] = new_tracker_date
                if new_track:
                    data["track"] = new_track
                with open(candidate, "w", encoding="utf-8") as handle:
                    json.dump(data, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
                break

        status_path = checks.status_log_path()
        status_before = None
        status_touch = bool(new_company or new_url or new_tracker_date)
        if status_touch and os.path.exists(status_path):
            with open(status_path, encoding="utf-8") as handle:
                status_before = handle.read()
            lines = status_before.split("\n")
            touched = False
            for index, entry in enumerate(lines):
                if not entry.strip() or entry.startswith("#"):
                    continue
                parts = entry.split("\t")
                if (len(parts) == 7 and parts[1].strip() == old_company
                        and checks.url_key(parts[2]) == key
                        and parts[3].strip() == tracker_date):
                    if new_company:
                        parts[1] = new_company
                    if new_url:
                        parts[2] = new_url
                    if new_tracker_date:
                        parts[3] = new_tracker_date
                    lines[index] = "\t".join(parts)
                    touched = True
            if touched:
                with open(status_path, "w", encoding="utf-8") as handle:
                    handle.write("\n".join(lines))
        ok, message = checks.check_validate()
        if not ok:
            with open(checks._data_js_path(), "w", encoding="utf-8") as handle:
                handle.write(text)
            with open(log_path, "w", encoding="utf-8") as handle:
                handle.write(log_before)
            if submissions_before is not None:
                with open(submissions_path, "w", encoding="utf-8") as handle:
                    handle.write(submissions_before)
            if claim_path_touched and claim_before is not None:
                with open(claim_path_touched, "w", encoding="utf-8") as handle:
                    handle.write(claim_before)
            if status_before is not None:
                with open(status_path, "w", encoding="utf-8") as handle:
                    handle.write(status_before)
            print(message)
            print("correct: FAIL - validate refused the change; files restored")
            return False

        git("add", "data.js", checks.SUBMISSIONS_LOG)
        if status_touch:
            git("add", checks.STATUS_LOG)
        if claim_path_touched:
            git("add", os.path.join(checks.CLAIMS_DIR, os.path.basename(claim_path_touched)))
        label = new_company or old_company
        if new_track:
            label = "%s - track %s" % (label, new_track)
        committed = git("commit", "-m", "correct: %s - %s" % (label, url))
        if committed.returncode != 0:
            git("reset", "--hard", "HEAD")
            detail = (committed.stderr or committed.stdout or "").strip().splitlines()
            print("correct: FAIL - git could not record the change (%s); files restored"
                  % (detail[0] if detail else "git error"))
            return False
        pushed, detail = push()
        if not pushed:
            undo_last_commit()
            print("correct: push rejected (%s)" % detail)
            return False
        sha = git("rev-parse", "--short", "HEAD").stdout.strip()
        print("correct ok: %s | %s -> %s | row %d | committed (%s)"
              % (new_company or old_company, old_title if new_title else tracker_date,
                 new_tracker_date or tracker_date, number, sha))
        return True

    ok, detail = pull()
    if not ok:
        print("correct: FAIL - could not pull before correcting (%s); nothing changed" % detail)
        return 1
    if attempt():
        return 0
    ok, detail = pull()
    if not ok:
        print("correct: FAIL - retry could not pull (%s); nothing changed" % detail)
        return 1
    return 0 if attempt() else 1


def cmd_abandon(url, reason):
    if not url or not reason.strip():
        print("abandon: FAIL - both a url and a non-empty reason are required")
        return 1

    ok, detail = pull()
    if not ok:
        print("abandon: FAIL - could not pull before recording (%s)" % detail)
        return 1

    name, existing = existing_claim(url)
    if not existing:
        print("abandon: FAIL - no claim for %s; nothing to abandon" % url)
        return 1
    claim = json.loads(existing)
    if claim.get("status") in ("sent", "abandoned"):
        print("abandon: FAIL - %s is already %s" % (name, claim.get("status")))
        return 1

    claim["status"] = "abandoned"
    claim["reason"] = reason.strip()
    claim["closed"] = now_iso()
    with open(claim_path(name), "w", encoding="utf-8") as handle:
        json.dump(claim, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    git("add", os.path.join(checks.CLAIMS_DIR, name))
    git("commit", "-m", "abandon: %s - %s" % (claim.get("company", ""), claim.get("title", "")))
    pushed, detail = push()
    if not pushed:
        undo_last_commit()
        ok, pull_detail = pull()
        if not ok:
            print("abandon: FAIL - push rejected (%s) and the pull after it failed (%s)" % (detail, pull_detail))
            return 1
        name, existing = existing_claim(url)
        if not existing:
            print("abandon: FAIL - the claim disappeared after the pull")
            return 1
        claim = json.loads(existing)
        claim["status"] = "abandoned"
        claim["reason"] = reason.strip()
        claim["closed"] = now_iso()
        with open(claim_path(name), "w", encoding="utf-8") as handle:
            json.dump(claim, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        git("add", os.path.join(checks.CLAIMS_DIR, name))
        git("commit", "-m", "abandon: %s - %s" % (claim.get("company", ""), claim.get("title", "")))
        pushed, detail = push()
        if not pushed:
            print("abandon: FAIL - PUSH REJECTED TWICE (%s); the claim is still open" % detail)
            return 1

    print("abandoned: %s | %s | %s" % (claim.get("company", ""), claim.get("title", ""), reason.strip()))
    return 0


def cmd_pending():
    sending = [claim for claim in checks.load_claims() if claim.get("status") == "sending"]
    if not sending:
        print("pending: none")
        return 0
    print("pending: %d claim(s) still sending" % len(sending))
    for claim in sending:
        print("  %s\t%s\t%s\topened %s"
              % (claim["file"], claim.get("company", ""), claim.get("url", ""), claim.get("opened", "")))
    return 1


USAGE = """usage: python apply.py <command> ...

  claim [--allow-senior] --inbox-check "<what you searched>" '<json row>'
                       claim a vacancy before sending (row: company, title, url, track, date).
                       --inbox-check is required: the inbox was searched for an existing
                       confirmation for this url or company+title
                       --allow-senior records a deliberate senior-in-family exception
                       --allow-outside "<reason>" records a deliberate out-of-family exception
                       with its reason; validate rejects one that carries no reason
  done  [--description "<Arabic description>"] [--applied-at "<ISO timestamp>"]
        [--opening-status <status>] [--opening-source "<where>"] <url> <proof>
                       --applied-at stamps the opening status entry with when the application
                       actually went out, for a record that arrives later than the send.
                       --opening-status and --opening-source are for a row whose first known
                       event is not the application itself (default: pending / applied).
                       record the send: writes the row, the log line and the claim, then pushes.
                       The row needs the Arabic job description: it comes from the claim row, or
                       from --description when the claim was opened without one. Without it, done
                       refuses and nothing is written.
  correct <url> <row date> [--company "<name>"] [--title "<role>"] [--description "<Arabic>"]
        [--date YYYY-MM-DD] [--track fe|me|ot] [--url "<new url>"]
                       change only the named fields on one existing row and its log line,
                       in one commit, after validate; refuses a missing or ambiguous row.
                       --track also moves the row's track in submissions.log and in its claim.
                       The row date is YYYY-MM-DD, as everywhere else.
  status <url> <row date> <new status> --source "<email|hh-chat|platform-page|call|ui|lane>" [--note "..."] [--at "<ISO>"]
                       record a status change: appends one status.log line and sets the row's
                       current status, in one commit, after validate. Refuses an unknown status,
                       a missing source, a row it cannot find, an ambiguous row, and a status the
                       row already has. The row date is YYYY-MM-DD.
  history <url> <row date> <status> --source "<where>" --at "<ISO>" [--note "..."]
                       append one status.log entry without changing the row's current status,
                       for backfilling an event we can date. Refuses an entry whose status
                       differs from the row's current one, and one out of order.
  abandon <url> <reason>
                       close a claim without recording it (no row, no log line)
  pending              list claims still in 'sending' (exit 1 if any)"""


def main(argv):
    if len(argv) < 2:
        print(USAGE)
        return 2
    command = argv[1]
    if command == "claim":
        args = argv[2:]
        allow_senior = False
        allow_outside = None
        inbox_check = None
        while args and args[0].startswith("--"):
            if args[0] == "--allow-senior":
                allow_senior = True
                args = args[1:]
            elif args[0] == "--allow-outside" and len(args) > 1:
                allow_outside = args[1]
                args = args[2:]
            elif args[0] == "--inbox-check" and len(args) > 1:
                inbox_check = args[1]
                args = args[2:]
            else:
                print(USAGE)
                return 2
        if len(args) != 1:
            print(USAGE)
            return 2
        return cmd_claim(args[0], allow_senior, inbox_check, allow_outside)
    if command == "done":
        args = argv[2:]
        description = None
        applied_at = None
        opening_status = "pending"
        opening_source = "applied"
        positional = []
        index = 0
        while index < len(args):
            if args[index] == "--description" and index + 1 < len(args):
                description = args[index + 1]
                index += 2
            elif args[index] == "--applied-at" and index + 1 < len(args):
                applied_at = args[index + 1]
                index += 2
            elif args[index] == "--opening-status" and index + 1 < len(args):
                opening_status = args[index + 1]
                index += 2
            elif args[index] == "--opening-source" and index + 1 < len(args):
                opening_source = args[index + 1]
                index += 2
            elif args[index].startswith("--"):
                print(USAGE)
                return 2
            else:
                positional.append(args[index])
                index += 1
        if len(positional) != 2:
            print(USAGE)
            return 2
        return cmd_done(positional[0], positional[1], description, applied_at,
                        opening_status, opening_source)
    if command == "correct":
        company = None
        description = None
        new_url = None
        title = None
        new_date = None
        new_track = None
        positional = []
        args = argv[2:]
        index = 0
        while index < len(args):
            if args[index] == "--company" and index + 1 < len(args):
                company = args[index + 1]
                index += 2
            elif args[index] == "--description" and index + 1 < len(args):
                description = args[index + 1]
                index += 2
            elif args[index] == "--url" and index + 1 < len(args):
                new_url = args[index + 1]
                index += 2
            elif args[index] == "--title" and index + 1 < len(args):
                title = args[index + 1]
                index += 2
            elif args[index] == "--date" and index + 1 < len(args):
                new_date = args[index + 1]
                index += 2
            elif args[index] == "--track" and index + 1 < len(args):
                new_track = args[index + 1]
                index += 2
            elif args[index].startswith("--"):
                print(USAGE)
                return 2
            else:
                positional.append(args[index])
                index += 1
        if len(positional) != 2:
            print(USAGE)
            return 2
        return cmd_correct(positional[0], positional[1], company, description, new_url,
                           title, new_date, new_track)
    if command == "status":
        args = argv[2:]
        source = None
        note = None
        at = None
        positional = []
        index = 0
        while index < len(args):
            if args[index] == "--source" and index + 1 < len(args):
                source = args[index + 1]
                index += 2
            elif args[index] == "--note" and index + 1 < len(args):
                note = args[index + 1]
                index += 2
            elif args[index] == "--at" and index + 1 < len(args):
                at = args[index + 1]
                index += 2
            elif args[index].startswith("--"):
                print(USAGE)
                return 2
            else:
                positional.append(args[index])
                index += 1
        if len(positional) != 3:
            print(USAGE)
            return 2
        return cmd_status(positional[0], positional[1], positional[2], source, note, at)
    if command == "history":
        args = argv[2:]
        source = None
        note = None
        at = None
        positional = []
        index = 0
        while index < len(args):
            if args[index] == "--source" and index + 1 < len(args):
                source = args[index + 1]
                index += 2
            elif args[index] == "--note" and index + 1 < len(args):
                note = args[index + 1]
                index += 2
            elif args[index] == "--at" and index + 1 < len(args):
                at = args[index + 1]
                index += 2
            elif args[index].startswith("--"):
                print(USAGE)
                return 2
            else:
                positional.append(args[index])
                index += 1
        if len(positional) != 3:
            print(USAGE)
            return 2
        return cmd_history(positional[0], positional[1], positional[2], source, note, at)
    if command == "abandon":
        if len(argv) != 4:
            print(USAGE)
            return 2
        return cmd_abandon(argv[2], argv[3])
    if command == "pending":
        if len(argv) != 2:
            print(USAGE)
            return 2
        return cmd_pending()
    print(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
