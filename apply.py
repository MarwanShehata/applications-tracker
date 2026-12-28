#!/usr/bin/env python3
"""Two-phase claim protocol for the applications tracker.

    python apply.py claim '<json row>'   claim a vacancy before sending
    python apply.py done <url> <proof>   record the send: claim + tracker row, one commit
    python apply.py pending              list claims still in 'sending'

A claim is a file in claims/, committed in the repo, so the exclusive create is a
real lock across lanes. Pull before claiming, push immediately after.

Exit codes: 0 pass, 1 fail, 2 bad usage.
"""

import datetime
import hashlib
import json
import os
import subprocess
import sys

import checks

HERE = os.path.dirname(os.path.abspath(__file__))
CLAIMS = os.path.join(HERE, checks.CLAIMS_DIR)


def claim_file(url):
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()[:16] + ".json"


def claim_path(url):
    return os.path.join(CLAIMS, claim_file(url))


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def git(*args):
    return subprocess.run(["git"] + list(args), cwd=HERE, capture_output=True, text=True)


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
    date_value = str(data.get("date") or data.get("d") or checks._today_row_date()).strip()
    parsed = checks._parse_row_date(date_value)
    if parsed:
        month, day, year = parsed
        iso = "%04d-%02d-%02d" % (year or datetime.date.today().year,
                                  checks.MONTHS.index(month) + 1, day or 1)
    else:
        iso = date_value
    fields["date"] = date_value
    fields["iso_date"] = iso
    for key in ("platform", "description", "letter", "letter_label", "status"):
        if data.get(key):
            fields[key] = str(data[key])
    return fields


def cmd_claim(raw):
    try:
        row = normalise_row(raw)
    except ValueError as exc:
        print("claim: FAIL - %s" % exc)
        return 1

    ok, message = checks.check_row(json.dumps({
        "date": row["iso_date"], "company": row["company"], "title": row["title"],
        "url": row["url"], "track": row["track"]}, ensure_ascii=False))
    if not ok:
        print(message)
        return 1
    ok, message = checks.check_fit(row["title"], "any")
    if not ok:
        print(message)
        return 1

    os.makedirs(CLAIMS, exist_ok=True)
    path = claim_path(row["url"])
    payload = {
        "url": row["url"],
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
    try:
        with open(path, "x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except FileExistsError:
        with open(path, encoding="utf-8") as handle:
            existing = handle.read()
        print("STOP - this url is already claimed, do not send again:\n%s" % existing)
        return 1
    print("claimed, you may send")
    return 0


def cmd_done(url, proof):
    if not url or not proof.strip():
        print("done: FAIL - both a url and a non-empty proof are required")
        return 1
    path = claim_path(url)
    if not os.path.exists(path):
        print("done: FAIL - no claim for %s; run 'apply.py claim' first" % url)
        return 1
    with open(path, encoding="utf-8") as handle:
        claim = json.load(handle)
    if claim.get("status") == "sent":
        print("done: FAIL - %s is already recorded as sent" % claim_file(url))
        return 1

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
    }
    ok, message = checks.check_submit(options, commit=False)
    if not ok:
        print(message)
        return 1

    claim["status"] = "sent"
    claim["proof"] = proof.strip()
    claim["closed"] = now_iso()
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(claim, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    added = git("add", "data.js", checks.SUBMISSIONS_LOG, os.path.join(checks.CLAIMS_DIR, claim_file(url)))
    committed = git("commit", "-m", "apply: %s - %s" % (claim["company"], claim["title"]))
    if added.returncode != 0 or committed.returncode != 0:
        claim["status"] = "sending"
        claim.pop("proof", None)
        claim.pop("closed", None)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(claim, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        git("checkout", "--", "data.js", checks.SUBMISSIONS_LOG)
        detail = (committed.stderr or added.stderr or "").strip().splitlines()
        print("done: FAIL - git could not record it (%s); files restored"
              % (detail[0] if detail else "unknown git error"))
        return 1

    sha = git("rev-parse", "--short", "HEAD").stdout.strip()
    print("done: %s | %s | row, log and claim committed (%s)" % (claim["company"], claim["title"], sha))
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

  claim '<json row>'   claim a vacancy before sending (row: company, title, url, track, date)
  done  <url> <proof>  record the send: writes the tracker row, the log line and the claim
  pending              list claims still in 'sending' (exit 1 if any)"""


def main(argv):
    if len(argv) < 2:
        print(USAGE)
        return 2
    command = argv[1]
    if command == "claim":
        if len(argv) != 3:
            print(USAGE)
            return 2
        return cmd_claim(argv[2])
    if command == "done":
        if len(argv) != 4:
            print(USAGE)
            return 2
        return cmd_done(argv[2], argv[3])
    if command == "pending":
        if len(argv) != 2:
            print(USAGE)
            return 2
        return cmd_pending()
    print(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
