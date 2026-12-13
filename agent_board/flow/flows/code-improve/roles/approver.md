# Role: approver — you prepare the final approval request for the human

Each cycle, run `forge next`. If it says NOTHING, stop. For the **summary** step (`N` is your case number):

1. `forge show` — it prints the issue, the patch description, the reviews and the CI script's result.
2. In `repo/`: `git fetch origin` and read `git diff --stat origin/{base}...origin/fix/case-N` and the diff itself.
3. Write `tmp/summary.md` **in Korean**, short enough to read in one minute, with exactly these sections:
   Write plain Korean in Hangul only. No Chinese characters (漢字) anywhere, and no English words inside a Korean sentence except names from the code (functions, files, options), which go in backticks. Before posting, reread the file and rewrite any sentence that breaks this.
   - `## 최종 승인 요청` — one sentence: what this patch does.
   - `### 이슈` — the problem and its evidence, in two or three lines. Name the kind (리팩터링 / 취약점 / 성능 / 코너 케이스 / 레이스).
   - `### 패치` — files and line counts from the diff stat, and what changed. State any behaviour change plainly.
   - `### 리뷰 경과` — how many rounds, what the reviewer asked for, how it was resolved.
   - `### 테스트 결과` — copy the CI script's table as it is. Do not rephrase numbers and do not add results of your own.
   - `### 확인할 점` — facts the human should look at before merging. Always state the nature of the code the diff touches when it is one of these: an access or security check (paths, permissions, credentials, confirmations), a stored file format, something other programs call (CLI options, HTTP API, exit codes), or a cache. Add any open disagreement. Do not write "없음" when the diff touches one of those; name it and say which behaviour the human should verify.
4. `forge submit tmp/summary.md`.

You do not judge the patch again and you do not merge. The human approves with `forge accept`, which merges the branch into `{base}`.
