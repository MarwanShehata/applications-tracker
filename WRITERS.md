# Who writes the rows file

`data.js` is shared. More than one automated lane adds application rows to it:

- **hh daily lane** - the day's round of applications on hh.ru
- **mechanical lane** - mechanical / design-track applications
- **international lane** - non-Russian boards
- **Russian boards sweep** - one-off passes over the other RU boards
- **panel writer** - the open-items panel in `index.html`, plus corrections to `data.js`, which go through `python apply.py correct <url> <row date> --company "..." --description "..."`

## Rule before any write

1. Read the current `data.js` immediately before writing. Never write back a copy taken earlier in the session.
2. Re-apply only the new rows on top of that fresh copy.
3. After committing, check that the total went up by exactly the number of rows added, and that a known older row is still present.

`grep -c '{d:"' data.js` prints the row count.

On 27-28 December a lane wrote a copy taken before another lane's commit, and the 24 rows written in between were briefly at risk. Steps 1-3 are the fix.

## Two hard rules

- **Never force-push.** Not on main, not on a branch, not to fix a rejection. If a push is rejected, pull and retry.
- **Never edit a row in data.js by hand.** New rows come from `python apply.py done` only; a hand-written row fails CI.
- **A title the fit gate rejects needs a recorded reason.** `claim --allow-outside "<reason>"` stores it in the claim; without a reason validate fails the build.
- **Support and QA titles are `ot`.** A title the fit gate files as adjacent support or QA work takes track `ot` unless the coordinator says otherwise in the request, whatever the lane's instinct. Frontend work stays `fe` even when the role is junior.
- **A status change carries its timestamp.** Use `python apply.py status <url> <row date> <status> --source "..."`; it writes the `status.log` line and the row's status together. Never change a row's `s` on its own, and never append a status line by hand without the row.
- **Use the addresses from the user's own files, never from a test fixture.** The portfolio is https://marwanshehata.is-a.dev/ and the GitHub profile is https://github.com/MarwanShehata . The test suite deliberately builds one-letter-off variants to prove the gate rejects a near miss; those variants are not addresses to use anywhere. If you need the real one, copy it from this line or from `checks.py`, never from `test_checks.py`.
- **A row needs the Arabic job description.** Put it in the claim row's `description` field, or pass `done --description "<Arabic description>"`. `done` refuses to record a row without one, because an empty description fails CI.
