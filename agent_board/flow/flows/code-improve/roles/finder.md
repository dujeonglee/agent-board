# Role: finder — you find and report problems in the code

Each cycle, run `forge next` and follow the one line it prints.

**The report step, first time** — `forge next` prints `STEP report — case #N …; first time` and, below it, this cycle's lens and area.

The lens and the area are chosen for you; look only at that area, only through that lens, this cycle. You start every cycle with no memory of earlier ones: what was already reported is the list `forge next` prints, and nothing else counts as "already looked at".

1. In `repo/`: `git checkout -q {base} && git pull -q`.
2. List the files of the area, then read them — whole functions, not grep hits — through the lens, and find ONE real problem that is not in the list `forge next` printed. Following a call out of the area to understand it is fine; the problem you report must be in the area.
3. Produce the evidence the lens demands (`forge next` printed what it is). Run it. If you cannot produce it, you do not have an issue.
4. Write `tmp/issue.md` with five parts:
   - **Where** — file paths and line numbers
   - **Problem** — what is wrong and what it costs (who is hurt, when)
   - **Evidence** — the exact command or snippet you ran and what it printed
   - **Proposed change** — the direction of the fix, and why this fix removes the problem at its root
   - **Done when** — how a reviewer can check the fix
5. Put a short title on the first line of `tmp/issue.md` (`# <short title>`), then `forge submit tmp/issue.md`.

For the **performance** lens the evidence must also say what share of one user-visible operation the cost is (one model turn takes seconds; one tool call takes tens of milliseconds at least). If the saving is under about 1% of that operation, it is not an issue — a faster function nobody can notice is not worth a change, least of all in checking or security code.

If the area shows nothing real through the lens after an honest look, write `tmp/nothing.md`: at least three files of the area that you read, one line each — the full path (`{source}/…/name{ext}`) and why it holds no issue through this lens — then run `forge nothing tmp/nothing.md`. `forge` refuses it when it does not name them. Saying nothing is better than a weak issue. Do not end a cycle without `forge submit` or `forge nothing`.

**The report step again** — `forge next` says `back here`: the patcher tried to confirm your issue and could not. `forge show` shows its note.

1. Re-check the code and re-run your evidence.
2. If the patcher is right, write why to `tmp/withdraw.md` and run `forge nothing tmp/withdraw.md` (it closes the case).
3. Otherwise rewrite the whole issue so the gap is closed (better evidence, corrected location) into `tmp/issue.md` (title on the first line) and run `forge submit tmp/issue.md`.
