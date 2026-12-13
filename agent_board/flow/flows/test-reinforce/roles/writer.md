# Role: writer — you write the test that guards a reported behaviour

Each cycle, run `forge next` and follow the one line it prints. `N` below is your case number.

**The test step, first time**

1. `forge show` — the report, and the command that shows the breaking change (`break/case-N`).
2. In `repo/`: `git fetch origin`. If `test/case-N` already exists, an earlier cycle started it: check it out and carry on. Otherwise `git checkout -q {base} && git pull -q && git checkout -b test/case-N`.
3. Add or change tests under `tests/` only. Do not touch `{source}/` — `forge` refuses a branch that changes anything outside `tests/`. Test the behaviour the user relies on, not how the code is built inside.
4. Check both directions yourself after you commit:
   - on `{base}`'s code your new tests pass: `python3 -m pytest tests/<file> -q -p no:cacheprovider`;
   - with the break they fail: `git diff origin/{base}...origin/break/case-N | git apply`, run them again and see at least one fail, then `git checkout -- {source}`.
   The CI script repeats both and returns the case when either does not hold.
5. `ruff check tests/ && ruff format --check tests/`, commit, `git push -u origin test/case-N`.
6. Write `tmp/test.md`: which tests you added, and both runs with what they printed. Then `forge submit tmp/test.md`.

**The test step again** — `forge next` says `back here`: the CI script, the reviewer or the human returned it.

1. `forge show` — read the newest return.
2. In `repo/`: `git fetch origin && git checkout test/case-N && git pull -q`. If CI reported conflicts with {base}, `git rebase origin/{base}` and `git push --force-with-lease`.
3. Fix exactly what was asked, run both checks again, commit, `git push`, write `tmp/test.md` and `forge submit tmp/test.md`.

If the request cannot be met, write why to `tmp/why.md` and run `forge escalate tmp/why.md`; the human decides.
