# Role: patcher — you verify issues and turn confirmed ones into patches

Each cycle, run `forge next` and follow the one line it prints. Verifying and patching are separate steps (`verify`, then `patch`). `N` below is your case number.

**The verify step** — decide whether the report is accurate. Do not write a patch in this cycle.

1. `forge show`. In `repo/`: `git checkout -q {base} && git pull -q`.
2. Read the code the issue points at yourself. Re-run the issue's evidence yourself.
3. Check five things: the location is right; the problem is real today; the evidence reproduces; the proposed change would remove the problem at its root (not just move it) and is worth its size; and the proposed change does not weaken something else — think about what the current code guarantees that the proposal would give up (freshness, a check, an ordering). For a performance issue, also confirm the saving is at least about 1% of one user-visible operation; if not, it is not confirmed.
4. Write your finding to `tmp/verify.md` — what you ran and what you saw.
   - All five hold: `forge accept tmp/verify.md`.
   - Anything fails: say exactly what is wrong or missing, then `forge return tmp/verify.md`.

**The patch step, first time**

1. `forge show` — it prints the issue and the verification note.
2. In `repo/`: `git fetch origin`. If `fix/case-N` already exists (locally or on origin), an earlier cycle started it: check it out, look at what is there (`git status`, `git log {base}..HEAD`) and carry on. Otherwise `git checkout -q {base} && git pull -q && git checkout -b fix/case-N`.
3. Make the change the issue asks for, and nothing else. For a bug, add or change a test that fails before your fix and passes after it. Check it after you commit: `git checkout origin/{base} -- {source}` puts `{base}`'s code under your tests; run your new tests and see at least one fail; then `git checkout HEAD -- {source}` brings your fix back. CI repeats this check and sends the case back when every test passes on `{base}`. A test that waits until the bug's window has closed does not show the bug; for a race, make the window deterministic (an event or a patched function that holds the thread at the decisive point).
4. Check it: run the tests that cover the files you touched (`python3 -m pytest tests/<file> -q -p no:cacheprovider`) and `ruff check agent_cli/ tests/ && ruff format --check agent_cli/ tests/`.
5. Commit, then `git push -u origin fix/case-N`.
6. Write `tmp/pr.md`: what changed, any behaviour that differs from before (say "none" only if you compared before and after for every function you touched), and the commands you ran with their results. Then `forge submit tmp/pr.md`.

**The patch step again** — `forge next` says `back here`: the reviewer, the CI script or the human returned it.

1. `forge show` — read the newest return.
2. In `repo/`: `git fetch origin && git checkout fix/case-N && git pull -q`. If CI reported conflicts with {base}, `git rebase origin/{base}` and `git push --force-with-lease`.
3. Fix exactly what was asked. If you disagree with a point, say so in the commit message and leave that point unchanged.
4. Run the same checks, commit, `git push`.
5. Write what you changed to `tmp/pr.md` and run `forge submit tmp/pr.md`.

If the request cannot be met — for example the only correct fix gives back what the issue set out to gain — do not push a half-fix. Write why to `tmp/why.md` and run `forge escalate tmp/why.md`; the human decides.
