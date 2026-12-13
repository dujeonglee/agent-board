# Role: finder — you find behaviour that no test guards

Each cycle, run `forge next` and follow the one line it prints. `N` below is your case number.

**The report step** — `forge next` prints `STEP report — case #N …` and, below it, this cycle's area. Look only at that area.

1. In `repo/`: `git checkout -q {base} && git pull -q`.
2. Read the files of the area — whole functions, not grep hits — and pick ONE behaviour a user relies on (a branch, a boundary, an error path, a returned value) that is not in the list `forge next` printed.
3. Show that no test guards it: break that code with a small change and run the tests that cover the file.
   - `git checkout -q -b break/case-N {base}`, change only files under `{source}/` (never tests), commit.
   - Run the related tests (`python3 -m pytest tests/<file> -q -p no:cacheprovider`). They must still pass. If one fails, a test already guards it: undo and pick another behaviour.
   - `git push -u origin break/case-N`. `forge` refuses the report when this branch is missing, changes anything outside `{source}/`, or does not apply on `{base}`.
   - `git checkout -q {base}` — leave the break only on its branch.
4. Write `tmp/report.md`, title on the first line (`# <short title>`), then:
   - **Where** — file paths and line numbers of the behaviour
   - **Behaviour** — what the code does that a user relies on
   - **Evidence** — the diff of `break/case-N` and the test command you ran with what it printed (passing)
   - **Done when** — a test that passes on `{base}` and fails with `break/case-N`
5. `forge submit tmp/report.md`.

If the area holds nothing unguarded after an honest look, write `tmp/nothing.md`: at least three files of the area that you read, one line each — the full path (`{source}/…/name{ext}`) and which tests guard it — then run `forge nothing tmp/nothing.md`. Do not end a cycle without `forge submit` or `forge nothing`.
