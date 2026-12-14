# 흐름 엔진 (실험 기능)

> **실험 기능.** 보드가 흐름 폴더마다 인스턴스를 띄우고 목록 맨 위에 한 줄로 비춘다(아래 "보드에 나오는 흐름").
> 흐름은 보드의 `+ New flow` 로 만든다(아래 "흐름 만들기"). 폴더와 `forge init` 으로 손으로 만들 수도 있다. 엔진은 **Python 3.11 이상**이 필요하다(`tomllib`). 3.10 에서는
> 보드가 인스턴스를 띄우지 않고 그 줄에 그 사실 한 문장을 보이며, 보드 자체는 3.10 에서도 그대로 돈다(보드의
> 모듈은 엔진 패키지를 import 하지 않는다).

흐름은 여러 방(역할)이 한 일을 단계마다 넘겨받는 작업 줄이다 — 예: 문제를 찾는 방 → 검증 → 패치 → 리뷰 →
스크립트 검사 → 요약 → 사람의 승인. 흐름 하나는 자기 프로세스(흐름 인스턴스)로 돌고, 자기 데이터와 화면을 갖는다.

## 어디에 무엇이

| 무엇 | 어디 |
|---|---|
| 엔진 | `agent_board/flow/` — `flow.py`(명령), `ledger.py`(장부, SQLite), `dispatch.py`·`serve.py`(흐름 인스턴스) |
| 템플릿 | `agent_board/flow/flows/<템플릿>/` — `flow.toml`(단계의 한 줄), `roles/*.md`(역할별 판단 기준), `scripts/`. `code-improve`, `test-reinforce` |
| 흐름 하나의 데이터 | `<보드 데이터 폴더>/flows/<이름>/` — `lab.toml`, `house-rules.md`, `flow/`(**이 흐름이 도는 정의**), `state/`(장부·`started`), `repo.git`, `work/` |
| 방의 환경 이름 | `agent_board/flow_env.py` (보드와 엔진이 함께 쓴다) |

## 명령

```bash
export AGENT_BOARD_FLOWS=<보드 데이터 폴더>/flows   # 흐름 데이터의 뿌리(절대 경로)
FORGE_FLOW=<이름> python -m agent_board.flow init     # repo.git(lab.toml 의 seed 에서)·장부·flow/(템플릿에서)를 만든다
FORGE_FLOW=<이름> python -m agent_board.flow status   # 열린 건 (`status all` 은 닫힌 것까지)
FORGE_FLOW=<이름> FORGE_ROLE=human FORGE_CASE=<건> python -m agent_board.flow accept   # 사람의 결정 (return FILE, drop FILE)
```

흐름 이름·역할·건 번호는 **환경 값에서만** 읽는다(`FORGE_FLOW`·`FORGE_ROLE`·`FORGE_CASE`). 방 폴더의 표식
파일은 없다. 전역 명령 `forge` 는 설치하지 않는다 — 흐름의 방 안에서만 `forge` 가 잡힌다(아래).

## 기준 브랜치: `lab.toml` 의 `base`

```toml
seed = "ssh://gerrit.example.com:29418/project"   # 원본 — `git clone` 의 주소
base = "scsc-mx-dev"                               # 원본의 기준 브랜치(필수)
```

- 흐름이 당겨 오고 변경을 보내는 원본의 브랜치다. **필수** — 없으면 엔진이 한 문장으로 거절한다(`main` 으로 짐작하지
  않는다).
- 엔진의 자리가 이 값으로 돈다: `forge init` 의 clone, `run` 판정의 병합, `forge show` 의 diff 안내, 건 화면의
  Changes(`<건 브랜치> against <base>`), 스크립트에 주는 `base_branch`(템플릿의 검사 스크립트가 이것을 쓴다).
- 역할 글(`roles/*.md`)은 `{base}` 로 쓴다 — `forge role-text` 가 `lab.toml` 의 최상위 문자열 값을 모두 `{키}` 로
  채운다(`{base}`, 템플릿의 `{source}`·`{ext}`; `git diff origin/{base}...HEAD`).
- 엔진이 `lab.toml` 에서 읽는 키는 `flow`·`seed`·`base`·`open_cases`·`[rooms]` 뿐이다. 나머지(`source`·`ext`·`areas`·
  `python`·`[ci]` …)는 흐름의 스크립트가 사실 `settings` 로 받아 읽는다.

## 흐름의 정의는 흐름마다

단계가 실제로 무엇을 하는지는 흐름을 만들 때 그 흐름의 요구에 맞춰 정한다. 그래서 흐름이 도는 정의는 패키지 안이
아니라 그 흐름의 폴더 `<이름>/flow/` 에 있다.

- `forge init` 이 `lab.toml` 의 `flow = "…"` 가 가리키는 템플릿을 `<이름>/flow/` 로 **한 번** 복사한다. 그 폴더가
  이미 있으면 덮어쓰지 않는다 — 고쳐 쓴 정의가 이긴다.
- 엔진은 정의를 그 폴더에서만 읽는다(실행 중에 패키지로 돌아가지 않는다). 정의가 없으면 `forge init` 을 하라고 말한다.

## 건을 시작하기 전: `start`

표 맨 위의 선택 키:

```toml
start = ["scripts/pull-merge"]   # 건을 시작하기 전에 차례로 돈다(이 흐름의 정의 폴더 기준). 없으면 아무것도 안 한다.
```

- `forge start`(새 건)가 건을 만들기 **전에** 차례로 돌린다. 하나라도 실패하면 건을 만들지 않고, 그 스크립트의
  이유를 엔진의 거절 문장으로 낸다 — 흐름 화면의 한 문장이 그대로 보여 준다. 돌고 있는 건은 그대로 진행한다.
- 열린 건 상한에 걸려 어차피 시작하지 못할 때는 돌리지 않는다.
- 표를 읽을 때 파일이 있고 실행 가능한지 본다(없으면 표 오류).

### 스크립트 계약 — 일을 가리키는 키 모두

표에서 일을 가리키는 키는 모두 **흐름 폴더 기준 스크립트 경로의 목록**이다(v1.55.0). 엔진 안에는 단계가 하는 일이
없다 — 엔진은 순서·상태·되돌림·상한과 장부만 안다.

| 키 | 어디에 | 언제 | 성공(0) | 실패 |
|---|---|---|---|---|
| `start` | 표 머리 | 건을 만들기 전 | 건을 만든다 | 만들지 않는다 |
| `assign` | 첫 단계 | 건을 만들 때, `start` 뒤 | 표준 출력이 그 건의 **배정 글**로 장부에 남는다 | 건을 만들지 않는다 |
| `check` | 만들기 단계 | `submit` 때 | 받는다 | 받지 않고 까닭을 말한다(사건을 남기지 않는다) |
| `nothing` | 만들기 단계 | `nothing` 때(되돌림 뒤가 아니면) | 건을 닫는다 | 받지 않고 까닭을 말한다 |
| `run` | 스크립트 판정 | 그 단계 차례 | 전부 0 이면 `accept` | 첫 실패에서 멈추고 `return` |
| `do` | 판정 | `accept` 때 | 받아들인다, 표준 출력이 사건의 글에 붙는다 | 그 까닭으로 되돌린다 |

배정 글은 `forge next`(첫 단계의 방)와 `forge show` 에 전문이, `forge status` 와 건 화면의 `step: … ·` 줄에는 첫 줄이
보인다.

- **입력**: 표준 입력으로 JSON 한 덩어리 — 사실만. 모든 키가 같은 모양을 받고, 그 키에 해당 없는 것은 빠진다.
  - 언제나: `flow`(흐름 이름), `template`(템플릿 이름), `flow_dir`(흐름의 정의 폴더 `<이름>/flow`), `repo`(bare 저장소),
    `seed`(원본 주소), `base_branch`(`lab.toml` 의 `base`), `settings`(`lab.toml` 전체), `table`(`flow.toml` 전체).
    스크립트는 자기 키(`source`·`areas`·`[ci]`·`[assign.lens.*]`·`limits.pass_files`·`broken` …)를 여기서 읽는다 —
    엔진은 그 키들을 모른다.
  - 건이 있으면: `case`(번호), `title`, `case_branch`, `assignment`(배정 글).
  - `assign`: `case`(만들 건의 번호), `cases`(모든 건의 `{n, title, state}`).
  - `check`·`nothing`: `note`(방이 낸 글), `workspace`(방의 작업 폴더 — 그 안의 `repo/` 가 방의 복제본).
  - `run`: `worktree`(엔진이 준비한 작업 복제본 — 건의 브랜치를 기준 브랜치와 병합한 상태), `log`(건의 로그 파일).
  - `do`: `description`(그 판정이 되돌리는 만들기 단계에 마지막으로 낸 글 — 변경의 설명).
- **결과**: 종료 코드 0 이면 성공, 0 이 아니면 실패.
- **한 줄 계약: 표준 출력은 스크립트가 기록에 남기는 말이고, 실패하면 표준 오류의 마지막 줄이 까닭이다**(한 줄, 영어).
  기록은 앞뒤 공백을 떼고 4000자까지(엔진의 `SCRIPT_SAID_MAX`, 넘으면 자르고 그렇게 적는다). 키마다 기록이 가는 곳:
  `assign` 은 건의 배정 글(성공할 때), `do` 는 받아들임 사건의 글(성공할 때), `run` 은 판정 글의 결과 표 행(통과하든
  실패하든 — 행 없이 실패하면 엔진이 그 까닭을 한 행으로 쓴다). `check`·`nothing` 은 실패하면 사건이 없으니 기록도 없고,
  `start` 는 건이 생기기 전이라 기록할 곳이 없다.
- **인터프리터**: 엔진은 스크립트에 주는 `PATH` 맨 앞에 자기 파이썬(`sys.executable`)의 폴더를 둔다 — `#!/usr/bin/env
  python3` 는 엔진이 도는 그 인터프리터(3.11 이상)로 잡힌다. 환경의 나머지는 그대로이고, 다른 언어의 스크립트와는 상관없다.
- **시간 상한**: 키마다, 엔진의 한 표(`SCRIPT_TIMEOUT_S`) — `run` 2400초(CI), 나머지(`start`·`assign`·`check`·
  `nothing`·`do`) 300초. 넘으면 실패이고 까닭은 `<script> timed out after <N> s (the <key> limit)`.
- 스크립트는 건의 상태를 바꾸지 않는다 — 엔진이 성공·실패를 보고 자기 규칙대로 한다. 엔진은 스크립트가 무엇을
  하는지 모른다.

### 옛 이름은 거절된다

v1.55.0 앞의 엔진 안 이름(`check = ["branch_pushed"]` 등)이나 `assign = true` 는 표 오류다. 문장이 무엇을 쓸지
말한다 — 템플릿에 같은 일을 하는 스크립트가 있으면 그것을 복사해 쓰라고(`copy scripts/branch-pushed from the code-improve
template and write "scripts/branch-pushed"`). 호환층은 없다. 옮기는 법:

| 옛 표 | 새 표 (스크립트는 템플릿의 `scripts/` 에서 흐름의 `flow/scripts/` 로 복사) |
|---|---|
| `assign = true` | `assign = ["scripts/assign-lens-area"]` |
| `check = ["branch_pushed"]` | `check = ["scripts/branch-pushed"]` |
| `check = ["tests_only"]`, `["broken_pushed"]` | `"scripts/tests-only"`, `"scripts/broken-pushed"` |
| `nothing = ["files_in_area"]` | `nothing = ["scripts/files-in-area"]` |
| `run = ["ci_steps", "fails_without_fix"]` | `run = ["scripts/ci-steps", "scripts/fails-without-fix"]` |
| `run = [..., "fails_when_broken"]` | `"scripts/fails-when-broken"` |

`scripts/_flowlib.py`(템플릿의 스크립트들이 함께 쓰는 것)도 함께 복사한다.

### 옛 장부 옮기기 (v1.55.0)

장부가 두 군데 바뀌었다: 건의 `lens`·`area` 열 → `assignment`(배정 글), 사건에 `back`(되돌림이 가려던 곳, 아래 "되돌림이
갈 곳"). 옛 장부(`state/ledger.db`)를 열면 엔진이 한 문장으로 거절한다 — `… was written by an older agent-board (it has no
cases.assignment or events.back); move it by hand (docs/FLOW.md) or start a new ledger`. 옮기는 코드는 없다. v1.54.0 의
장부는 흐름을 멈춘 뒤 한 번에 이렇게 옮긴다(`DROP COLUMN` 은 SQLite 3.35 이상):

```sql
-- 건: 배정 글. 열린 건마다 적는다 — 화면·show 에 보이는 글일 뿐, 검사는 건 번호로 다시 계산한다
ALTER TABLE cases ADD COLUMN assignment TEXT NOT NULL DEFAULT '';
UPDATE cases SET assignment = 'this cycle''s lens: <lens>; this cycle''s area: <area 글>' WHERE n = <열린 건>;
ALTER TABLE cases DROP COLUMN lens;   -- 남기면 새 건을 만들 때 NOT NULL 로 실패한다
ALTER TABLE cases DROP COLUMN area;

-- 사건: 되돌림이 가려던 곳. 만들기 단계로 간 되돌림(판정·사람·needs-human·do 실패)은 to_state 가 곧 갈 곳
ALTER TABLE events ADD COLUMN back TEXT NOT NULL DEFAULT '';
UPDATE events SET back = to_state
 WHERE name LIKE '% return' AND to_state NOT IN ('needs-human', 'closed');

-- 상한에 닿아 needs-human·closed 로 간 되돌림은 그 판정의 하나뿐인 back(표에서) — 흐름마다 자기 장부에서만
-- code-improve: verify → report(back 없음 = 가장 가까운 앞의 만들기), review·ci → patch
UPDATE events SET back = 'report' WHERE name = 'verify return' AND to_state IN ('needs-human', 'closed');
UPDATE events SET back = 'patch' WHERE name IN ('review return', 'ci return') AND to_state IN ('needs-human', 'closed');
-- test-reinforce: ci·review → test
UPDATE events SET back = 'test' WHERE name IN ('ci return', 'review return') AND to_state IN ('needs-human', 'closed');
```

사람 판정의 되돌림은 상한이 없어 언제나 만들기로 가므로 두 번째 `UPDATE` 가 채운다. 되돌림이 아닌 사건의 `back` 은 빈 글
그대로다. 표를 고쳐 쓴 흐름은 판정마다의 `back` 을 그 표에서 읽어 마지막 줄들을 맞춘다.

### 템플릿의 스크립트

| 스크립트 | 키 | 하는 일 |
|---|---|---|
| `assign-lens-area` | `assign` | 관점(표의 `[assign.lens.*]`)×구역(`lab.toml` 의 `areas`)을 건 번호로 돌려 배정 글을 쓴다 — 이미 낸 건의 제목, 표에 `broken` 이 있으면 그것을 보는 명령도. 건을 만들 때 한 번 쓰이므로 그 뒤에 낸 제목은 없다 |
| `branch-pushed` | `check` | 건의 브랜치가 흐름의 저장소에 있다 |
| `tests-only` | `check` | 건의 브랜치는 `[ci] test_dir` 아래만 바꾼다 |
| `broken-pushed` | `check` | 망가뜨리기 브랜치(표의 `broken`)가 있고, 소스만 바꾸고, 기준 브랜치에 얹힌다 |
| `files-in-area` | `nothing` | "없다" 의 글이 구역 안의 실제 파일을 `limits.pass_files` 개 이상 적었다 |
| `ci-steps` | `run` | `lab.toml` `[ci]` 의 단계를 차례로(첫 실패에서 멈춤, 단계마다 40분 상한) |
| `fails-without-fix` | `run` | 패치의 테스트가 기준 브랜치의 코드에서 실패한다(관점의 `keeps_behaviour` 면 건너뜀) |
| `fails-when-broken` | `run` | 새 테스트가 기준 브랜치에서 통과하고 망가뜨리기를 얹으면 실패한다 |

템플릿 폴더의 `settings.toml` 은 그 템플릿의 스크립트가 `lab.toml` 에서 읽는 키 전부의 예(값은 예시, 키마다 한 줄 주석)다 —
흐름 만들기의 초안이 "스크립트가 읽는 설정" 의 시작값으로 쓴다. 엔진은 이 파일을 모른다(검사도 그 키를 보지 않는다).

템플릿의 스크립트들은 `scripts/_flowlib.py` 를 함께 쓴다 — 이름의 `_`, `.py`, 실행 권한 없음이 단계의 스크립트가
아니라는 표시다(표가 가리키지 않고, 엔진의 실행 파일 검사에도 걸리지 않는다). **관점·구역은 건 번호로 다시 계산하므로
(`_flowlib.lens_and_area`), `areas` 나 관점을 고치면 열려 있는 건이 계산하는 관점·구역(검사가 보는 것)도 바뀐다.**
`_flowlib.judged(facts, rows, why)` 는 스크립트의 끝이다 — 행을 찍고, 까닭이 있으면 실패로, 없으면 0 으로 끝난다(그 뒤의 줄은
돌지 않는다).

### 병합이냐 덮어쓰기냐는 흐름이 정한다

두 템플릿에 예 스크립트 둘이 들어 있고, 템플릿은 `pull-merge` 를 가리킨다.

| 스크립트 | 하는 일 |
|---|---|
| `scripts/pull-merge` | 원본의 최신 기준 브랜치를 실험실의 기준 브랜치에 **병합**한다. 실험실에만 있는 커밋은 남는다. 깨끗하게 병합되지 않으면 실패하고 이유에 충돌 파일을 적는다. 이미 최신이면 아무것도 안 한다 |
| `scripts/pull-reset` | 실험실의 기준 브랜치를 원본의 최신과 **똑같이** 만든다. 실험실에만 있던 커밋은 빠진다 |

덮어쓰려면 그 흐름의 `flow/flow.toml` 에서 `start = ["scripts/pull-reset"]`, 당기지 않으려면 `start` 줄을 지운다.
둘 다 표준 라이브러리만 쓰는 파이썬 실행 파일이고, bare 저장소에서 작업 트리 없이 한다.

## 받아들일 때: 판정의 `do`

판정 단계의 선택 키 `do = ["scripts/…"]` — 그 판정이 받아들일 때 차례로 도는 이 흐름의 스크립트다. `start` 와 같은 표
검사·같은 실행·같은 시간 상한이고, 사실에 건이 더해진다(위 "스크립트 계약"). 하나라도 실패하면 받아들이지 않고 그
까닭(표준 오류의 마지막 줄)을 글로 단 되돌림(`approve return`)이 적힌다 — 건은 되돌림의 목적지로 가고 닫히지 않는다.
엔진 안에는 받아들일 때 하는 일이 없다.

성공한 스크립트가 **표준 출력**에 남긴 말(앞뒤 공백을 떼고 4000자까지 — 엔진의 `SCRIPT_SAID_MAX`, 넘으면 자르고
`… (cut at 4000 characters)` 를 붙인다)은 받아들임 사건(`approve accept`)의 글에 붙어 건 화면의 History 에 보인다 —
변경이 어디로 갔는지. 아무것도 안 찍으면 아무것도 붙지 않는다. `start` 스크립트의 표준 출력은 쓰지 않는다.

두 템플릿에 둘이 들어 있고, 사람 판정은 `gerrit-push` 를 가리킨다(버튼 `Accept and push to Gerrit`).

| 스크립트 | 하는 일 |
|---|---|
| `scripts/gerrit-push` | 원본에 리뷰로 올린다 — `git push <seed> <커밋>:refs/for/<base>`. 아래 |
| `scripts/merge-local` | 건의 브랜치를 흐름의 저장소 기준 브랜치에 병합 커밋으로 얹는다(원본에는 아무것도 보내지 않는다). 깨끗하게 병합되지 않으면 실패하고 이유에 충돌 파일 |

병합으로 바꾸려면 그 흐름의 `flow/flow.toml` 에서 `do = ["scripts/merge-local"]`, 버튼은 `accept = "Accept and merge"`.

### 스크립트가 필요한 git

스크립트는 일을 시작하기 전에 `git --version` 을 보고, 모자라면 한 문장으로 실패한다(예 `gerrit-push needs git 2.40 or
newer; this is git 2.34.1`). 최소는 그 스크립트가 쓰는 가장 새 옵션에서 정했다.

| 스크립트 | 최소 git | 까닭 |
|---|---|---|
| `scripts/gerrit-push` | 2.40 | `git merge-tree --merge-base` |
| `scripts/pull-merge` | 2.38 | `git merge-tree --write-tree --name-only` |
| `scripts/merge-local` | 2.38 | `git merge-tree --write-tree --name-only` |
| `scripts/pull-reset` | (보지 않는다) | 새 옵션을 쓰지 않는다(`fetch`·`rev-parse`·`update-ref`) |

엔진 자신도 검사에서 `git merge-tree --write-tree` 를 쓴다(브랜치가 기준 브랜치에 얹히는가) — 2.38 이상.

### `gerrit-push`

1. 원본의 기준 브랜치를 받아 둔다(`refs/seed/<base>` — `pull-merge` 와 같은 자리, 브랜치가 아니다).
2. **커밋 하나**를 새로 만든다: 부모는 원본 기준 브랜치의 끝 하나, 트리는 "원본 + 이 건의 변경". 이 건의 변경은 건의
   브랜치가 흐름의 기준 브랜치에서 갈라진 뒤 바꾼 것이다 — 건의 브랜치에 커밋이 여럿이어도 하나로, 흐름의 저장소에만 있는
   커밋(앞선 건 등)은 딸려 가지 않는다. 작업 트리 없이(`git merge-tree --merge-base`, git 2.40 이상) 하고, 깨끗하게
   얹히지 않으면 실패한다 — 이유에 충돌 파일.
3. 메시지: 첫 줄은 건의 제목, 본문은 `description`, 끝에 `Change-Id: I<40 hex>`. Change-Id 는 **건마다 고정**이다(흐름
   이름·원본 주소·건 번호에서) — 되돌린 뒤 다시 받아들이면 같은 change 의 새 patchset 이 된다.
4. 작성자·커미터는 **그 컴퓨터의 git 설정**(`user.name`·`user.email`, 사용자의 `core.sshCommand` 도 그대로). 없으면 지어내지
   않고 실패한다.
5. 입력을 기다리지 않는다(`GIT_TERMINAL_PROMPT=0`, ssh `-o BatchMode=yes`) — 키가 없으면 묻지 않고 실패한다. 거절되면
   git 이 전한 서버의 거절 줄(`! [remote rejected] … (까닭)`)이, 닿지 못하면 처음 나온 오류 줄이 이유다. 그 줄이 건의
   되돌림 글로 화면에 그대로 보인다.
6. 성공하면 `pushed <Change-Id> to refs/for/<base>` 한 줄, 그 뒤에 서버가 `remote:` 줄로 말한 http(s) 주소(Gerrit 은
   새 change 의 주소를 거기 적는다)를 한 줄씩 찍는다 — 받아들임 사건의 글이 된다. 서버가 주소를 말하지 않으면 그 한 줄만
   (주소를 짐작해 만들지 않는다).
7. 원본에 브랜치를 만들지 않고, 흐름의 저장소 기준 브랜치는 건드리지 않는다. 원본에서 병합된 것은 다음 건의 `start`
   (`pull-merge`)로 들어온다.

**받아들임 ≠ 병합.** `gerrit-push` 로 받아들인 건은 흐름의 저장소에 들어가지 않는다:

- 닫힌 건의 Changes 는 그 브랜치가 갈라진 뒤의 변경을 계속 보인다(병합했다면 비었을 것).
- 다음 건은 앞선 건이 원본에서 병합되기 전이면 그것 없이 시작한다 — 같은 곳을 고치면 올릴 때 충돌로 되돌아온다.
- 건의 브랜치는 흐름의 저장소에 남는다(지금도 지우는 곳은 없다).

## 흐름의 방

- 흐름 인스턴스가 방을 만들 때 글에 **소속**을 기록한다: `POST /api/posts` 의 선택 필드 `flow` =
  `{"name", "role", "case"}`. `GET /api/posts` 가 그대로 돌려주고, 인스턴스는 제목이 아니라 이것으로 자기 방을
  찾는다. 제목(`<이름> #<건> <역할>`)은 사람이 읽는 표시일 뿐이다. 일반 글에는 `flow` 가 없다.
- 보드는 그 방을 띄울 때 환경에 `FORGE_FLOW`·`FORGE_ROLE`·`FORGE_CASE`·`AGENT_BOARD_FLOWS`(`<data_dir>/flows`)를
  넣고, `PATH` 앞에 `<data_dir>/flow-bin` 을 둔다. 그 폴더에는 `forge` 하나만 있고, 보드를 돌리는 그 파이썬으로
  `python -m agent_board.flow "$@"` 를 부른다. 모델은 지금처럼 `forge next`·`forge submit FILE` … 을 친다.
- 새 방의 준비는 엔진이 한다: 글의 `workspace`(작업 폴더의 절대 경로 — 모든 글의 JSON 에 있다)에 `ROLE.md`
  (`forge role-text`)와 `repo/`(`forge setup`), `tmp/` 를 만들고, 방을 띄워 준비될 때까지 기다린 뒤 깨운다.

## 보드에 나오는 흐름 (v1.53.0)

> **알려진 한계: caddy 게이트웨이에서는 흐름이 아직 돌지 않는다 — 기본 게이트웨이(board-proxy)가 필요하다.** 흐름
> 인스턴스는 방을 깨우고(`POST /s/<id>/api/input`)·준비됐는지 보고(`GET /s/<id>/api/health`)·멈출 때
> (`POST /s/<id>/api/stop`) 보드의 `/s/…` 프록시를 거치는데, caddy 게이트웨이의 보드에는 그 프록시가 없다(방의 라우트는
> Caddy 가 방으로 바로 넘기고, 보드의 `/s/…` 는 되살리기 핸들러다). 흐름 화면(`/f/…`)과 목록의 줄은 보인다.

보드는 흐름의 거울이다 — 방에 대해 그런 것과 같다. 흐름의 상태는 흐름(장부·인스턴스)에 있고, 보드는 인스턴스를
띄우고·되살리고·그 화면으로 길을 잇고·한 줄로 비춘다. 보드는 흐름에 대해 아무것도 저장하지 않는다.

- **목록 = 폴더**: `<데이터 폴더>/flows/<이름>/lab.toml` 이 있으면 흐름이다.
- **인스턴스는 보드가 띄운다**: `python -m agent_board.flow serve <이름> --port N --board URL --base-path /f/<이름>`.
  포트와 보드 주소는 **보드가 준다**(포트는 방의 포트를 고르는 같은 함수로). `lab.toml` 에 `port`·`board` 가 있으면
  엔진이 "지금은 보드가 준다" 는 한 문장으로 거절한다 — 지운다.
- 인스턴스는 뜨면 흐름 폴더에 `serve.json` `{pid, port}` 을 쓰고 정상 종료 때 지운다. 방처럼 **별도 세션의
  프로세스**라 보드가 내려가도 돈다 — 보드가 다시 뜨면 살아 있는 것을 그대로 잇는다(pid 가 같다). 로그는
  `<흐름>/serve.log`.
- 보드가 떠 있는 동안 인스턴스는 언제나 떠 있다(화면을 보려면). 죽은 인스턴스는 보드가 뜰 때, `/f/<이름>/…` 요청이
  올 때, 목록을 그릴 때 다시 띄운다 — 한 흐름에 둘이 동시에 뜨지 않는다. 배차의 켬·끔은 그와 따로 흐름의
  `state/started`(흐름 화면의 Start·Stop)다.
- **길 `/f/<이름>/…`**: 보드가 인스턴스로 넘긴다 — 방의 보드 프록시와 같은 코드(넘길 때 `Host`·`Origin` 을 뗀다).
  **게이트웨이가 caddy 여도** `/f/` 는 보드가 넘긴다(Caddy 의 방 라우트는 `/s/<id>` 만 잡고, 나머지는 보드로 간다).
  요청 출처 규칙은 보드가 먼저, 인스턴스가 다시 본다. 인스턴스는 127.0.0.1 에만 듣고, 화면의 링크·폼 주소는
  `--base-path` 를 단다.
- **목록의 한 줄**: 맨 위에 흐름마다 — 🔁 이름(→ 흐름 화면 `/f/<이름>/`), `flow · <정의>`, 사람을 기다리는 건이 있으면
  `Needs you: N`, `Running`·`Stopped`(인스턴스에 닿지 못하면 `Not running` 과 그 문장), **Start·Stop 버튼**, 그 아래
  인스턴스의 한 문장과 열린 건 수, 그리고 "N rooms of this flow" 접힘 줄. 그 흐름의 방(글의 `flow.name`)은 일반 목록에서
  빠지고 그 접힘 아래에 있다(건 번호·역할 순). 줄의 Start·Stop 은 흐름 화면의 버튼과 **같은 요청**(`POST /f/<이름>/start`·
  `stop`, 보드의 길로)이다 — 스위치 하나, 자리 둘. 거절되면 줄에 `Not switched — <까닭>` 이 선다. 판정 버튼(accept·
  return·drop)은 건 화면에만 있다. `GET /api/flows` 가 그 값이다(인스턴스의 `/api/state` 로 만든다).

## 흐름 만들기 (v1.56.0 · v1.57.0)

템플릿에서 시작해 설정과 단계를 고쳐 Create 까지 간다(v1.56.0, 모델 없이). 템플릿에 없는 단계는 사람이 서술하고,
흐름을 만드는 방이 그 서술에서 역할 글·스크립트를 쓴다(v1.57.0, 아래 "만드는 방").

- **`+ New flow`**: 보통의 새 방 폼(주제·서버·모델·노브)에 흐름의 이름(소문자·숫자·`-`, 40자까지)과 템플릿을 더한다 —
  처음 누르면 두 칸이 열리고 다시 누르면 만든다. 보드가 보통의 방(흐름을 만드는 방)을 만들고 그 작업 폴더의 `draft/` 에
  템플릿에서 초안을 시작한다. 방의 서버·모델·사고가 초안의 `[rooms]` 기본값이다. 같은 이름의 흐름이 있으면 거절.
- **초안 = `ws/<방>/draft/`** — 실제 흐름과 같은 모양. 쓰는 손은 파일마다 하나다: `steps.json`(단계와 흐름 설정)은 화면만
  과 방의 `forge draft-set`(같은 함수 `draft.edit`, 파일 잠금 하나), `lab.toml`·`flow/flow.toml`·`house-rules.md`
  (머리줄만)는 `steps.json` 에서 만들어 낸다(같은 입력이면 같은 출력), `flow/roles/*.md`·`flow/scripts/*` 는 방의 것(시작은
  템플릿에서 복사한 것), `check.json` 은
  검사의 결과. 단계의 서술은 `steps.json` 이 주인이고 flow.toml 의 `about` 은 그 결과다(엔진은 `about` 을 읽지 않는다).
- **목록의 초안 줄**: `draft/steps.json` 이 있는 방마다, 같은 이름의 흐름이 `flows/` 에 없는 것만 — 저장하지 않고 파일에서
  그린다. "같은 이름이 있는가" 는 한 함수(`drafts.taken`)가 새 초안·초안 줄·Create 에 함께 답한다. Create 한 뒤에는 그래서
  초안 줄이 사라진다(파일은 그대로 — 초안 화면은 주소로 열리고 Create 는 같은 이름 거절 문장으로 꺼진다). 📝 이름 · `draft · from the room
  "<방>"` · `Draft` · `Open`(초안 화면) · `Create`(검사가 통과할 때만), 그 아래 검사의 한 문장.
- **초안 화면 `/draft/<방>/`**: 그림(steps.json 에서 자동, 되돌림은 위의 점선 호, 단계를 누르면 고른다), `+ Add step after`·
  `← Move`·`Move →`·`Remove`, 흐름 설정(받을 주소·기준 브랜치·방의 서버·모델·사고와 역할별 모델·열린 건 상한·스크립트가
  읽는 설정 TOML 글), 고른 단계의 패널(이름·역할·서술·결과를 누가 정하는지·되돌림의 갈 곳·상한에서 할 일, 오른쪽에 역할
  글과 스크립트). 칸을 바꾸면 곧바로 보낸다(Save 버튼 없음).
- **쓰였다**: 단계의 서술·종류·누가·역할이 마지막으로 쓴 때와 같고(해시를 `steps.json` 에) 필요한 파일이 있다. 템플릿의
  단계는 쓰인 것으로 시작한다. 서술·역할·종류를 고치거나 단계를 더하면 쓰이지 않은 것이 되어 Create 가 꺼진다. 순서·되돌림의
  갈 곳·상한에서 할 일·흐름 설정은 쓰였다를 건드리지 않는다.
- **검사** — 따로 된 검증기는 없다. 차례로: 모든 단계가 쓰였는가 → 엔진이 만들어 낸 폴더를 흐름으로 읽는가(못 읽으면 엔진의
  문장 그대로) → `git ls-remote <seed> refs/heads/<base>`(60초 상한). 고칠 때마다 돈다. 검사와 Create 의 clone 은 같은
  환경으로 git 을 부른다(`GIT_TERMINAL_PROMPT=0`, 입력 없음 — ssh 는 사용자의 `core.sshCommand`·`~/.ssh/config` 그대로).
- **Create** (확인 화면 `/draft/<방>/create` → `Create flow`): 받을 주소·기준 브랜치·받아들일 때 도는 스크립트·방·
  `Stopped`, 그리고 설치될 파일 — 스크립트마다 `template`(패키지의 것과 글자까지 같음) 또는 `written by the room`, 방이
  쓴 것은 펼쳐 둔다. 스크립트는 가둠 없이 사람의 권한으로 돈다. 누르면 검사 → `flows/<이름>/` 에 `lab.toml`·
  `house-rules.md`·`flow/` 복사 → `forge init`(원본 clone, 10분 상한). 흐름은 `Stopped` 로 생긴다. 같은 이름은 거절, init 이
  못 하면 막 만든 그 폴더를 치우고 그 문장을 보인다. 초안과 만드는 방은 남는다.
- **사람만**: Create 와 Delete 는 브라우저의 폼에서 온 요청만 받는다 — 요청 출처 규칙의 같은 함수에 `need_origin`(`Origin`
  이 없어도 거절). 셸을 가진 방은 그 머리글을 적어 보낼 수 있으니 막는 것은 모르고 보낸 요청까지다.

### 만드는 방 (v1.57.0)

- **안내 글**: 패키지의 `agent_board/flow/maker.md` 를 보드가 방의 작업 폴더에 `MAKER.md` 로 쓴다 — 초안을 시작할 때와 Write
  요청마다(늘 덮어씀). 초안 폴더의 모양과 쓰는 손, 방이 쓰는 것(역할 글은 단계마다 한 절, 스크립트는 `#!/usr/bin/env python3`·
  표준 라이브러리·실행 권한·템플릿의 `_flowlib.py` 를 써도 됨), 스크립트의 계약과 받는 사실(위 "스크립트 계약" 과 같은 키 —
  시험이 둘을 맞춘다), 종류마다 필요한 것, `forge draft-set`. 스크립트가 읽는 설정은 `lab.toml` 이고 사람이 흐름 설정에
  쓴다 — 방이 새 키를 필요로 하면 사람에게 말한다.
- **`Write prompt and script`**(쓰인 단계는 `Write again`): 고른 단계의 서술·종류·역할·되돌림과 그 종류가 요구하는 것을 담은
  **보통의 요청 하나**를 방에 보낸다(흐름 인스턴스가 방을 깨우는 것과 같은 `api/input` chat). 사람만(`Origin` 필수), 방이 내려가
  있으면 보드의 방 띄우기(open)로 띄운다. 서술이 빈 단계는 꺼지고 까닭 한 문장. 보낸 뒤 화면은 `?sent=1` 일 때만 "Sent to
  the room … Reload this page to see it." — 보냈다는 상태는 저장하지 않고 화면은 스스로 다시 그리지 않는다(쓰던 칸이
  날아가지 않게). 방의 답을 읽는 코드는 없다 — 사람은 그 방에 보통의 대화로 더 말할 수 있다.
- **`forge draft-set <step> FILE`**: 방이 단계를 쓴 뒤 "썼다" 를 남기는 단 하나의 길. FILE 은 그 단계의 스크립트 키만 든 JSON
  (없는 키는 뺀다, 스크립트가 필요 없는 단계는 `{}`). 성공하면 그때의 서술·종류·역할로 "쓰였다" 를 적고 검사의 문장을 말한다.
  방이 적는 키는 종류마다다 — 만들기 `check`·`nothing`(첫 단계는 `assign` 도), 스크립트 판정 `run`·`merge_back`, 사람 판정
  `do`, 모델 판정은 없음. **되돌림이 갈 수 있는 곳은 사람이 고르고, 실패의 까닭마다(스크립트 하나·기준 브랜치와의 병합) 그
  가운데 어디로 갈지는 방이 적는다**(`run`·`do` 항목의 `back`, `merge_back`). 사람의 것(이름·순서·서술·종류·역할·되돌림의
  갈 곳·상한·버튼 글자·흐름 설정)은 받지 않는다. 스크립트는 `draft/flow` 안의 실행 파일이어야 한다.
- **자동 승인**: 만드는 방은 흐름의 방처럼 `auto_approve` 로 만들어진다(새 방 폼의 값보다 앞선다) — 사람이 도구 승인을 누르는
  방이 아니고, 방이 쓴 스크립트는 사람이 Create 확인 화면에서 읽는다.
- **방의 환경**: 보드가 방을 띄울 때 작업 폴더에 `draft/steps.json` 이 있으면 `FORGE_DRAFT`(초안 폴더)와 `forge`(흐름의 방과
  같은 `flow-bin/forge`)를 넣는다. 셸을 가진 방은 그 값을 바꿔 다른 방의 초안을 고칠 수 있다 — 사람의 문은 확인 화면이다.

### 흐름 지우기

흐름 화면 맨 아래의 `Delete flow…` → 화면 안에서 흐름의 이름을 다시 적어 확인한다(브라우저 대화상자 없음, 쓰는 동안 화면을
다시 그리지 않는다). 보드가 받아(`POST /f/<이름>/delete`, 사람만) 차례로: 흐름 화면의 Stop 과 같은 요청(일하던 방의 턴·
스크립트 판정까지) → 인스턴스 종료 → 그 흐름의 방(글의 `flow.name` 이 그 흐름인 것만 — 제목으로 짐작하지 않는다)을 지움 →
폴더를 `flows/.trash/<이름>-<날짜시각>/` 로 옮김. 장부와 저장소가 그 안에 남아 폴더를 되옮기면 돌아온다.

인스턴스는 바퀴마다 자기 `lab.toml` 을 보고, 없으면 스스로 끝난다(SIGTERM 과 같은 길) — 폴더를 손으로 지워도 같다.

## 흐름 인스턴스

흐름 하나 = 프로세스 하나. 한 프로세스가 배차 바퀴(1분마다: 닫힌 건의 방을 지우고, 방이 일하는 중이면 기다리고,
아니면 가장 오래된 건의 방을 깨우고, 할 일이 없을 때만 새 건을 시작), 스크립트 판정(`forge ci-run`), 화면(흐름
화면 `/`, 건 화면 `/case/<n>`, `GET /api/state`, 사람의 명령 `POST /case/<n>/<command>`, `POST /start`·`/stop`)을
함께 돈다. 흐름 화면도 보드와 같은 요청 출처 규칙을 본다(같은 판정 함수, 같은 설정 `AGENT_BOARD_ALLOWED_HOSTS`).

### Stop 은 지금 하는 일도 멈춘다

Stop 은 배차를 끄고(`state/started` 를 지운다), 그 흐름에서 **일하고 있는 방의 턴을 멈추고**(방 화면의 ■ 와 같은
`POST /s/<id>/api/stop` `{"scope": "main"}` 을 보드를 거쳐 보낸다), **돌고 있는 스크립트 판정을 끝낸다**(그 아래
프로세스까지). 방·장부·저장소는 남는다.

- 끊긴 건은 장부에서 그 단계에 그대로 서 있다. Start 뒤 배차가 같은 방을 다시 깨워 잇는다.
- 끊긴 스크립트 판정은 판정 사건이 적히지 않은 채 남아 다음 바퀴에 다시 돈다("실패" 로 적지 않는다).
- 멈춤 요청이 실패한 방이 있으면 흐름의 한 문장이 그것을 말한다(`Stopped — could not stop the room …`).

## 표 — 단계의 한 줄

단계는 두 종류: 만들기(`kind = "make"`, 한 역할이 무언가를 만들어 넘긴다)와 판정(`kind = "judge"`, `by` 가
`"model"`·`"script"`·`"human"`). 상태·차례·명령(`submit`·`nothing`·`escalate`, `accept`·`return`·`drop`)·
되돌림·상한은 엔진이 단계에서 만들어 낸다. 마지막 단계는 사람의 판정이다. 자세한 규칙은
`agent_board/flow/flow.py` 머리의 설명과 두 템플릿을 본다.

### 되돌림이 갈 곳: `back`

판정의 `back` 은 **앞의 만들기 단계 하나 또는 그 목록**이다. 없으면 가장 가까운 앞의 만들기 하나다(지금까지와 같다).
되돌림은 앞으로만 가고, 앞으로 가는 갈림길은 없다.

- **하나면** 지금과 글자까지 같다 — `forge return FILE`, 버튼 하나(`labels.return` 의 글자), 판정 글.
- **여럿이면** 되돌리는 쪽이 언제나 갈 곳을 적는다. 고르는 기본값은 어디에도 없다.

| 되돌리는 쪽 | 갈 곳을 적는 법 |
|---|---|
| 모델 | `forge return <step> FILE`. 이름이 없거나 허용 안 된 단계면 허용된 이름을 말하며 거절한다. `next` 의 사용법은 `forge return <step> FILE`, 역할 글의 명령 표는 갈 곳마다 한 줄 |
| 스크립트 판정 | `run` 의 항목을 `{ script = "scripts/x", back = "patch" }` 로 — 실패한 항목의 `back` 으로 간다. 엔진의 병합 실패(건의 브랜치가 기준 브랜치에 얹히지 않음)는 판정의 `merge_back = "<step>"` 으로 간다 |
| `do` 의 실패 | `do` 의 항목도 `{ script, back }` — `run` 과 같은 규칙 |
| 사람 | 건 화면에 갈 곳마다 버튼 하나(`Return to <step>`). `labels.return` 은 갈 곳이 하나일 때만 쓴다 |

갈 곳이 여럿인데 `back` 없는 `run`·`do` 항목, `merge_back` 없는 스크립트 판정, `labels.return` 은 표를 읽을 때 거절된다.
적힌 곳은 언제나 그 판정의 `back` 안의 하나다.

- **횟수**는 되돌아간 만들기 단계마다 따로 센다(사람의 되돌림은 세지 않는다). 상한에 닿으면 그 단계의 `over` — 그래서
  건은 끝나거나 사람에게 온다.
- 장부의 되돌림 사건은 **가려던 곳을 `back` 열에 적는다** — 갈 곳이 하나든 여럿이든, 상한에 닿아 needs-human·closed 로
  간 되돌림도. 횟수와 "needs-human 에서 사람이 돌려보내는 곳" 은 이 열만 읽는다. 사건 이름은 언제나 `"<판정> return"`.
- `do` 의 사실 `description` 은 그 판정의 `back` 단계들 가운데 어디에든 가장 최근에 낸 글이다(갈 곳이 하나면 지금과 같다).

## 건 화면의 결정

사람 차례인 건의 화면에는 사유 칸 하나와 엔진이 지금 허용하는 명령의 버튼들이 한 줄로 있다(`accept` 가 주 버튼).
사유는 글을 받는 명령(`return`·`drop`)에만 넘어간다 — 비었으면 엔진이 거절한다(409).

버튼의 글자는 흐름을 정의하는 사람이 판정 단계의 표에 쓴다: `labels = { accept = "Accept and push to Gerrit", return =
"Return to patcher" }`. 글자가 없는 명령은 이름 그대로(`Drop`) 보인다. 그 판정의 명령이 아닌 키는 표를 읽을 때 거절된다. 흐름 폴더의
정의(`flow/flow.toml`)에서 고친 글자가 쓰인다.
