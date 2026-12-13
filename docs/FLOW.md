# 흐름 엔진 (실험 기능)

> **실험 기능.** 흐름은 아직 보드 화면(목록)에 나오지 않는다 — 명령으로 띄운다. 엔진은 **Python 3.11 이상**이
> 필요하다(`tomllib`). 3.10 에서는 `python -m agent_board.flow …` 가 그 사실 한 문장으로 끝나고, 보드 자체는
> 3.10 에서도 그대로 돈다(보드의 모듈은 엔진 패키지를 import 하지 않는다).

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
python -m agent_board.flow serve <이름>              # 흐름 인스턴스 — 화면 http://127.0.0.1:<lab.toml 의 port>
FORGE_FLOW=<이름> FORGE_ROLE=human FORGE_CASE=<건> python -m agent_board.flow accept   # 사람의 결정 (return FILE, drop FILE)
```

흐름 이름·역할·건 번호는 **환경 값에서만** 읽는다(`FORGE_FLOW`·`FORGE_ROLE`·`FORGE_CASE`). 방 폴더의 표식
파일은 없다. 전역 명령 `forge` 는 설치하지 않는다 — 흐름의 방 안에서만 `forge` 가 잡힌다(아래).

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

### 스크립트 계약

- **입력**: 표준 입력으로 JSON 한 덩어리 — 사실만. `flow`(흐름 이름), `template`(템플릿 이름), `flow_dir`(흐름 폴더),
  `repo`(bare 저장소), `seed`(`lab.toml` 의 원본 주소), `base_branch`(`"main"`).
- **결과**: 종료 코드 0 이면 성공. 0 이 아니면 실패이고, **표준 오류의 마지막 줄이 이유**다(한 줄, 영어).
- **시간 상한**: 300초(엔진의 `SCRIPT_TIMEOUT_S`). 넘으면 실패이고 이유는 `<script> timed out after 300 s`.
- 스크립트는 건의 상태를 바꾸지 않는다 — 엔진이 성공·실패를 보고 자기 규칙대로 한다. 엔진은 스크립트가 무엇을
  하는지 모른다.

### 병합이냐 덮어쓰기냐는 흐름이 정한다

두 템플릿에 예 스크립트 둘이 들어 있고, 템플릿은 `pull-merge` 를 가리킨다.

| 스크립트 | 하는 일 |
|---|---|
| `scripts/pull-merge` | 원본의 최신 `main` 을 실험실 `main` 에 **병합**한다. 실험실에만 있는 커밋은 남는다. 깨끗하게 병합되지 않으면 실패하고 이유에 충돌 파일을 적는다. 이미 최신이면 아무것도 안 한다 |
| `scripts/pull-reset` | 실험실 `main` 을 원본의 최신과 **똑같이** 만든다. 실험실 `main` 에만 있던 커밋은 빠진다 |

덮어쓰려면 그 흐름의 `flow/flow.toml` 에서 `start = ["scripts/pull-reset"]`, 당기지 않으려면 `start` 줄을 지운다.
둘 다 표준 라이브러리만 쓰는 파이썬 실행 파일이고, bare 저장소에서 작업 트리 없이 한다.

## 흐름의 방

- 흐름 인스턴스가 방을 만들 때 글에 **소속**을 기록한다: `POST /api/posts` 의 선택 필드 `flow` =
  `{"name", "role", "case"}`. `GET /api/posts` 가 그대로 돌려주고, 인스턴스는 제목이 아니라 이것으로 자기 방을
  찾는다. 제목(`<이름> #<건> <역할>`)은 사람이 읽는 표시일 뿐이다. 일반 글에는 `flow` 가 없다.
- 보드는 그 방을 띄울 때 환경에 `FORGE_FLOW`·`FORGE_ROLE`·`FORGE_CASE`·`AGENT_BOARD_FLOWS`(`<data_dir>/flows`)를
  넣고, `PATH` 앞에 `<data_dir>/flow-bin` 을 둔다. 그 폴더에는 `forge` 하나만 있고, 보드를 돌리는 그 파이썬으로
  `python -m agent_board.flow "$@"` 를 부른다. 모델은 지금처럼 `forge next`·`forge submit FILE` … 을 친다.
- 새 방의 준비는 엔진이 한다: 글의 `workspace`(작업 폴더의 절대 경로 — 모든 글의 JSON 에 있다)에 `ROLE.md`
  (`forge role-text`)와 `repo/`(`forge setup`), `tmp/` 를 만들고, 방을 띄워 준비될 때까지 기다린 뒤 깨운다.

## 흐름 인스턴스

`python -m agent_board.flow serve <이름>` — 흐름 하나 = 프로세스 하나. 한 프로세스가 배차 바퀴(1분마다: 닫힌
건의 방을 지우고, 방이 일하는 중이면 기다리고, 아니면 가장 오래된 건의 방을 깨우고, 할 일이 없을 때만 새 건을
시작), 스크립트 판정(`forge ci-run`), 화면(흐름 화면 `/`, 건 화면 `/case/<n>`, `GET /api/state`, 사람의 명령
`POST /case/<n>/<command>`, `POST /start`·`/stop`)을 함께 돈다. `state/started` 가 배차의 스위치다.
`lab.toml` 의 `port`(화면)와 `board`(보드 주소)는 아직 손으로 적는다. 흐름 화면도 보드와 같은 요청 출처 규칙을
본다(같은 판정 함수, 같은 설정 `AGENT_BOARD_ALLOWED_HOSTS`).

## 표 — 단계의 한 줄

단계는 두 종류: 만들기(`kind = "make"`, 한 역할이 무언가를 만들어 넘긴다)와 판정(`kind = "judge"`, `by` 가
`"model"`·`"script"`·`"human"`). 상태·차례·명령(`submit`·`nothing`·`escalate`, `accept`·`return`·`drop`)·
되돌림·상한은 엔진이 단계에서 만들어 낸다. 마지막 단계는 사람의 판정이다. 자세한 규칙은
`agent_board/flow/flow.py` 머리의 설명과 두 템플릿을 본다.

## 건 화면의 결정

사람 차례인 건의 화면에는 사유 칸 하나와 엔진이 지금 허용하는 명령의 버튼들이 한 줄로 있다(`Accept` 가 주 버튼).
사유는 글을 받는 명령(`return`·`drop`)에만 넘어간다 — 비었으면 엔진이 거절한다(409).
