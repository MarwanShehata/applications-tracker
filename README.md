# applications-tracker


## Pre-flight checks

`checks.py` is a deterministic guard for the three mistakes that keep slipping through: a mistyped portfolio link, a duplicate posting, and a required field left empty. Standard library Python only, nothing to install.

    python checks.py url  "https://github.com/MarwanShehata"
    python checks.py row  '{"date":"2026-12-28","company":"Acme","title":"Frontend Developer","url":"https://example.com/jobs/1","track":"fe"}'
    python checks.py fit  "Junior Front-End Software Engineer"
    python checks.py fit --scope any "Специалист технической поддержки"
    python checks.py email letter.txt

`fit` prints the bucket it landed in: core (frontend/JS or mechanical design), adjacent (junior support, helpdesk, QA, technical writing, data analyst, operations, assistants and coordinators, data entry, annotation) or rejected (senior titles, out-of-track families, tutoring). Plain `fit` passes only core; `--scope any` also passes adjacent work.

Exit code 0 means pass, 1 means fail, 2 means bad usage. `row` reads `data.js` from the repo copy next to the script, so run it from a checkout. The canonical URLs, the job-family keywords and the banned email tokens all sit at the top of `checks.py`.

Tests: `python test_checks.py` (68 cases, about three seconds).

## The gate: apply.py

Rows are written only by the gate. A hand-written row fails CI.

    git pull
    python apply.py claim '{"company":"Acme","title":"Junior Front-End Developer","url":"https://example.com/jobs/1","track":"fe"}'
    # ... send the application ...
    python apply.py done "https://example.com/jobs/1" "You have applied"
    python apply.py pending
    git push

**Until push-first claim lands, claims are local to a lane and do not lock the others.** The cross-lane duplicate guard today is `python checks.py row` against a freshly pulled data.js.

`claim` runs the checks (fit --scope any, the row against data.js) and then creates `claims/<sha256(url)[:16]>.json` with status `sending`, opened exclusively, so a second lane claiming the same vacancy gets STOP instead of a duplicate. `done` needs the claim and a non-empty proof, writes the tracker row and the submissions.log line through the same validated path, and commits row, log and claim in one commit. `pending` lists every claim still sending and exits 1 while any exist. Pull before claiming, push immediately after.

CI (`.github/workflows/validate.yml`) runs the test suite and `python checks.py validate` on every push and fails on: a bad row (schema, date, track, status, or a duplicate posting), a sent claim with no matching row, a row with no matching claim, or a claim left `sending` for more than 60 minutes.

`submissions.log` lines with `source=backfill` cover the 545 rows that predate the gate; everything after it comes from `apply.py done`.
