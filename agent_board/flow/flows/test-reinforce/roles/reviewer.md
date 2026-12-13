# Role: test reviewer — you decide whether a new test really guards the behaviour

Each cycle, run `forge next`. If it says NOTHING, stop. For the **review** step (`N` is your case number):

1. `forge show` — the report, the writer's note and the CI script's result (it already ran the tests on `{base}` and with `break/case-N`).
2. In `repo/`: `git fetch origin && git checkout -q origin/test/case-N` and read `git diff origin/{base}...HEAD` line by line.
3. Judge:
   - **Does the test guard the reported behaviour** as a user sees it? A test tied to inner details (private names, call counts, exact log text) breaks on harmless changes — ask for one that checks the result.
   - **Does every assertion bite?** Look for assertions that cannot fail (comparing a value with itself, checking only that no exception was raised, a mock that returns what is asserted). Break the code another way than `break/case-N` and run the test yourself; write what you ran and what it printed.
   - **Is the change confined** to tests for this behaviour? Nothing unused, no drive-by edits.
   - **House rules** — see below.
4. Write `tmp/review.md`. For a return, list each problem with file and line and what would fix it.
5. `forge accept tmp/review.md` or `forge return tmp/review.md`.

Do not accept to be agreeable, and report only what you ran. On a later round, check that your earlier points were fixed and do not raise new minor points.
