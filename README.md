# applications-tracker


## Pre-flight checks

`checks.py` is a deterministic guard for the three mistakes that keep slipping through: a mistyped portfolio link, a duplicate posting, and a required field left empty. Standard library Python only, nothing to install.

    python checks.py url  "https://github.com/MarwanShehata"
    python checks.py row  '{"date":"2026-12-28","company":"Acme","title":"Frontend Developer","url":"https://example.com/jobs/1","track":"fe"}'
    python checks.py fit  "Junior Front-End Software Engineer"
    python checks.py fit --scope any "Специалист технической поддержки"
    python checks.py email letter.txt

`fit` prints the bucket it landed in: core (frontend/JS or mechanical design), adjacent (junior support, helpdesk, QA, technical writing, data analyst, operations, assistants and coordinators, data entry, annotation, and AI-training or annotation contracts - AI trainer, evaluator, rater, annotator, subject-matter expert, data quality) or rejected (senior titles, out-of-track families, tutoring). The AI-training family is the adjacent family the AI-training lane works in, added on 28 December because those contracts are titled by task rather than by job family. Plain `fit` passes only core; `--scope any` also passes adjacent work.

Exit code 0 means pass, 1 means fail, 2 means bad usage. `row` reads `data.js` from the repo copy next to the script, so run it from a checkout. The canonical URLs, the job-family keywords and the banned email tokens all sit at the top of `checks.py`.

Tests: `python test_checks.py` (68 cases, about three seconds).

## The gate: apply.py

Rows are written only by the gate. A hand-written row fails CI.

**Dates: every command takes YYYY-MM-DD and nothing else.** data.js stores the display form ("Dec 28") and the tools convert on the way in and out.
**Tracks: fe = frontend, me = mechanical design, ot = adjacent or other** (support, QA, analyst, writer, coordinator).
`claim --allow-outside "<reason>"` records a deliberate out-of-family exception: the reason is stored in the claim, and validate rejects an outside-family override that carries no reason. Use it only for a title the gate rejects on its wording while the posting itself is in scope.

**Never edit a claim file.** If claim or done fails, report it and leave the claim open; editing a claim to get past done defeats the gate.
**Never force-push**, and never edit a row in data.js by hand.

    git pull
    python apply.py claim --inbox-check "outlook: no confirmation for Acme or the url" '{"company":"Acme","title":"Junior Front-End Developer","url":"https://example.com/jobs/1","track":"fe","date":"2026-12-28"}'
    # ... send the application ...
    python apply.py done "https://example.com/jobs/1" "You have applied"
    python apply.py pending
    git push

`claim` pulls, runs the checks (fit --scope any, the row against data.js), writes `claims/<sha256(url)[:16]>.json` with status `sending`, commits and pushes, and prints "claimed, you may send" only once the push succeeds. The claim is not valid until it is on the remote. If the push is rejected it undoes its own commit, pulls, and retries once, then STOPs.

Before claiming, search the inbox for an existing confirmation for the same url, or the same company plus title. `claim` refuses without `--inbox-check "<what you searched>"`, so the duplicate guard does not depend on the tracker being current.

`done` pulls, writes the tracker row and the submissions.log line, flips the claim to `sent`, commits and pushes. A done that does not reach the remote is not recorded, and it says so. `done` refuses a row without the Arabic job description: the text comes from the `description` field of the claim row, or from `done --description "<Arabic description>" <url> <proof>` when the claim was opened without one. Without it nothing is written and the lane is told the field is empty.

## Status history

Every status change is recorded with its timestamp in `status.log`, so the order and the rate of change stay readable later.

- One line per change, tab-separated: `timestamp | company | url | row_date | status | source | note`. The timestamp is ISO 8601 with an offset, `source` says where the change came from (email, hh-chat, platform-page, call, ui, applied), and `note` is optional.
- `python apply.py status <url> <row date> <new status> --source "<where>" [--note "..."] [--at "<ISO>"]` appends the line and sets the row's current status in the same commit. It refuses an unknown status, a missing source, a row it cannot find or one it finds twice, and a status the row already has.
- `done` writes the opening `pending` / `applied` entry when it records a row, so every new application starts its history. When the record arrives after the send, `done --applied-at "<ISO timestamp>"` stamps that entry with the time the application actually went out. For a row whose first known event is not the application itself, `done --opening-status rejected --opening-source email --applied-at "<ISO>"` opens the history with that event instead, and the row's current status matches it.
- validate fails on a status line with the wrong number of columns, an unreadable timestamp, a timestamp with no offset, an unknown status, an empty source, a line whose company/url/date match no row, timestamps out of order for the same row, and a row whose current status disagrees with the last line for it.
- validate also fails when `status.log` is missing, has no entries, or holds fewer entries than the newest earlier commit that still had the file, so the history cannot be lost or shrink silently; and it fails on any stray file named like a renamed status log, such as `status (2).log`, which is what an upload that landed under the wrong name leaves behind.
- The page shows a small timeline under the status of each row, read from `status.log` and merged with changes made in the browser, which are timestamped and kept in local storage.
- Rows that predate this have no history and are left alone; validate only checks rows that have entries.

`correct <url> <row date> [--company "<name>"] [--title "<role>"] [--description "<Arabic>"] [--date YYYY-MM-DD] [--url "<new url>"]` changes only the named fields on one existing row, in one commit. When a field that is part of the row key changes (company, date, url) the log line, the status entries and any claim move with it, so the row never loses its history. It refuses a row it cannot find, a row date that matches more than one row, a value the row already holds, a failed validate and a rejected push, and it never touches a field you did not name. The row date is YYYY-MM-DD like every other command.

`abandon <url> "<reason>"` closes a claim that will not be sent: status `abandoned` with the reason, no row and no log line. It stops counting as stale and `pending` stops listing it. An abandoned claim does not block the job: `claim` accepts the same url again and replaces the abandoned file, which stays in git history.

`--allow-senior` on claim records a deliberate exception (`"override": {"kind": "senior-in-family", ...}`) and only works when the title is inside a core family. CI accepts a recorded override and still fails one on a title outside both families.

### Who claims

Lanes do not claim directly. A lane sends its claim request (company, title, url, track, date, one line on the fit) up to main, main passes it here, and this agent runs `claim` and replies `CLAIM PUSHED <url> <claim file>` or `STOP <reason>`. Nothing else counts as permission. After sending, the lane returns the confirmation text and gets `RECORDED <url>`. No reply means no send.

### URL identity

URLs are normalised before hashing and before duplicate comparison: scheme and host lowercased, tracking parameters dropped (utm_*, fbclid, gclid, ref, source, from, hhFrom, hhtmFrom, trk, trackingId and similar), job identifiers kept (gh_jid, jobId, vacancyId, id, jid), trailing slash and fragment dropped. Claim files are written under the normalised hash; on claim both the raw hash and the normalised hash are checked, so claim files created before normalisation still resolve.

CI (`.github/workflows/validate.yml`) runs on every push and hourly, runs the test suite and `python checks.py validate`, and fails on: data.js not parsing as JavaScript (checked first, with `node --check` when node is available), a bad row (schema, date, track, status, an empty Arabic description, or a duplicate posting), a row containing an email address, a sent claim with no matching row, a row with no matching claim, a claim left `sending` for more than 60 minutes, a senior override on a title outside both families, and a row that disappears without a matching line in `removals.log`.

`submissions.log` lines with `source=backfill` cover the 545 rows that predate the gate; everything after it comes from `apply.py done`.
