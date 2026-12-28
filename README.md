# applications-tracker


## Pre-flight checks

`checks.py` is a deterministic guard for the three mistakes that keep slipping through: a mistyped portfolio link, a duplicate posting, and a required field left empty. Standard library Python only, nothing to install.

    python checks.py url  "https://github.com/MarwanShehata"
    python checks.py row  '{"date":"2026-12-28","company":"Acme","title":"Frontend Developer","url":"https://example.com/jobs/1","track":"fe"}'
    python checks.py fit  "Junior Front-End Software Engineer"
    python checks.py email letter.txt

Exit code 0 means pass, 1 means fail, 2 means bad usage. `row` reads `data.js` from the repo copy next to the script, so run it from a checkout. The canonical URLs, the job-family keywords and the banned email tokens all sit at the top of `checks.py`.

Tests: `python test_checks.py` (26 cases, about half a second).
