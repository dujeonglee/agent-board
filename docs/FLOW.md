# 흐름 (실험 기능)

> **v1.57.0 이하의 흐름은 읽지 않는다.** 그 폴더(`lab.toml` 이 있던 것)는 목록에 나오지 않고 지워지지도 않는다.
> 옛 흐름의 방(글의 `flow` 가 `{name, role, case}` 인 방)은 열면 오류가 난다(그 모양을 읽는 코드가 없다) — **새 판으로 올리기
> 전에 보드 목록에서 지운다.** 남겨 둔 채 같은 이름의 새 흐름을 만들면 그 흐름의 배차가 멈추고 보드 목록이 그려지지 않는다.

> **v1.64.0 이하의 흐름·초안·내 프리셋은 새 판에서 맞지 않는 정의다**(모델 단계에 `models` 가 없다 —
> `Step 1 (write) needs at least one model.`). 옛 모양을 읽는 코드는 없다. 흐름을 그대로 살리려면 아래 "옛 흐름 옮기기".

흐름은 **단계마다 프롬프트 하나와 보낼 곳 목록** 이다. 일(task) 하나가 단계를 차례로 지나고, 모델 단계마다 방 하나가
그 단계의 프롬프트대로 일하고 일을 다음 곳으로 보낸다. 한 단계에 모델을 여럿 둘 수도 있다 — 저마다 자기 방에서 같은
일을 하고, 모두 보내면 그 글이 전부 다음 단계로 가거나(머지), 서로의 결과를 읽고 표를 내 모든 표가 간 결과 하나가 간다(투표).
사람 단계에서는 사람이 버튼으로 보낸다.

규칙은 하나다: **단계는 일을 마치면 건을 자기 갈 곳 가운데 한 곳으로 보낸다. 곳이 하나면 그곳, 여럿이면 보내는 쪽이
적는다.** 스크립트·되돌림 상한·열린 건 상한은 없다. 저장소를 함께 쓰는 건에서도 git 은 방이 실행한다 — 보드가 실행하는 것은 닫힌 건의 빈 브랜치를 지우는 일과, 목표의 일이다: 원본 폴더를 흐름의 git 사본에 가져오고, 목표의 모델에게 보일 커밋을 임시 폴더에 푼다.

## 어디에 무엇이

| 무엇 | 어디 |
|---|---|
| 정의 판정·갈 곳·그림 | `agent_board/flow/definition.py` — 부수효과 없음, 보드·엔진·인스턴스가 함께 쓴다 |
| 엔진(방 안의 `flow`) | `agent_board/flow/flow.py`(명령), `rounds.py`(장부의 사건을 읽는 규칙 — 방문·바퀴·지금 누가 무엇을 낼 차례인가), `ledger.py`(장부, SQLite), `agent_board/repo.py`(git 저장소를 파일로 읽는다 — 보드·인스턴스와 함께 쓴다), `compare.py`(두 폴더의 차이 — 인스턴스의 화면과 함께 쓴다), `common.md`(모든 방의 `STEP.md` 에 붙는 글), `several.md`·`vote.md`(모델이 여럿인 단계의 방에만 더 붙는 글 — 머지·투표) |
| 흐름 인스턴스 | `agent_board/flow/serve.py`(바퀴·화면), `dispatch.py`(보드·엔진에 말하는 길), `look.py`(화면의 생김새) |
| 감사 | `agent_board/flow/audit.py`, 질의 `flow/audit.md` |
| 목표 | `agent_board/flow/goal.py`, 원본 폴더의 git 사본 `flow/copies.py`, 질의 `flow/goal.md` |
| wiki | `agent_board/wikis.py`(폴더 읽기 — 보드와 함께 쓴다), `flow/bundle.py`(닫힌 건의 메모를 사람의 결정과 함께 넘기기), `flow/tidy.py`(커밋과 정리), `flow/after.py`(정리와 감사와 목표가 함께 쓰는 스레드) |
| 옆 실행 | `agent_board/side_run.py` — 감사와 목표와 프롬프트 자동 작성이 모델에게 한 번 묻는 길, wiki 를 정리하고 커밋하는 길 |
| 초안 | `agent_board/drafts.py`, 화면 `static/flow-new.js` |
| 글 자동 작성 | `agent_board/writer.py`, 두 화면이 함께 쓰는 버튼 `static/flow-pick.js`, 질의의 틀 `flow/write_prompt.md`·`flow/write_goal.md` |
| 흐름 고치기 | `agent_board/flow_modify.py`, 화면 `static/flow-modify.js` — 모델 줄의 칸 `static/flow-pick.js` 는 초안 화면과 함께 쓴다 |
| 흐름 하나 | `<보드 데이터 폴더>/flows/<이름>/` — `flow.json`(정의), `shared/`(공용 폴더), `repos/`(목표의 폴더의 git 사본 — 원본 경로마다 하나), `state/`(`ledger.db`·`started`·`audit.json`·`tidy.json`·`goal.json`), `serve.json`(인스턴스가 떠 있는 동안) |
| 초안 하나 | `<보드 데이터 폴더>/flows/.draft/flow.json` |
| 프리셋 | 딸려 오는 것 `agent_board/flow/presets/<이름>.json`, 사용자의 것 `<보드 데이터 폴더>/flows/.presets/<이름>.json` — 읽기·저장·지우기는 `agent_board/presets.py` |
| 방의 환경 이름 | `agent_board/flow_env.py` |

흐름의 목록 = 이름 규칙(소문자·숫자·`-`, 40자까지)에 맞고 `flow.json` 이 있는 폴더. 그래서 `.draft`·`.trash`·`.presets` 는 빠진다.

## 정의 — `flow.json`

```json
{
  "name": "write-up",
  "rules": "Answer in English.",
  "steps": [
    {"name": "research", "by": "model",
     "models": [
       {"endpoint": "omlx", "model": "Qwen4-…", "thinking": "off", "angle": "What is known"},
       {"endpoint": "far", "model": "GLM-…", "thinking": "on", "angle": "What is disputed"}
     ],
     "ends": "merge", "prompt": "…", "to": []},
    {"name": "draft", "by": "model", "models": [{"endpoint": "omlx", "model": "Qwen4-…", "thinking": "on"}],
     "prompt": "…", "to": []},
    {"name": "critique", "by": "model", "models": [{"endpoint": "omlx", "model": "Qwen4-…", "thinking": "off"}],
     "prompt": "…", "to": ["draft", "decide"]},
    {"name": "decide", "by": "human", "to": ["research", "draft"]}
  ]
}
```

- `by` 는 `"model"` 또는 `"human"`. 모델 단계만 `models`·`prompt` 를 갖는다.
- `models` 는 그 단계를 하는 모델의 목록(하나 이상, 26 까지). 한 줄이 `endpoint`·`model`·`thinking`(`"on"`·`"off"`)·`angle`(그
  모델이 볼 관점, 없어도 된다)이고, 줄 하나가 **참가자** 하나다. 이름은 자리 순서로 `A`·`B`·`C`… — 모델이 하나인 단계의
  방도 참가자 `A` 다.
- 모델이 둘 이상이면 `ends` 를 적는다. `"merge"`: 모두 보내면 그 글이 전부 다음 단계로 간다. `"vote"`: 모두 결과를 내고 모두
  표를 내기를 되풀이해, 모든 표가 간 결과 하나가 다음 단계로 간다. 둘 다 갈 곳은 하나다(`to` 가 비었거나 한 곳). 모델이 하나면
  `ends` 가 없다.
- 투표로 끝나는 단계의 줄에는 `angle` 을 둘 수 없다(`Step 1 (design) ends by vote, so its models take no angle.`) — 저마다 다른 기준으로 보면
  표가 모이지 않는다.
- `rounds` 는 투표의 바퀴 상한, 정수 1~10, 없으면 10. `ends` 가 `"vote"` 일 때만 적는다. 한 건이 많게는 `rounds × 모델 수 × 2` 번의
  런이다.
- `auditor`(없어도 된다)는 흐름의 감사 모델 — `{"endpoint": …, "model": …, "thinking": "on"}`. 있으면 흐름의 이름은 34자까지다
  (프리셋 `<이름>-audit` 도 이름 규칙에 맞아야 한다). 아래 "감사".
- 모델 단계의 `tools_off`(없어도 된다, v1.76.0)는 그 단계의 방에서 꺼 두는 도구의 이름들 — `["ask", "edit_file"]`. 없으면 모두 켜져 있다.
  모델이 여럿이면 모두 같은 목록이다. 꺼진 도구를 어떻게 대신할지는 agent-cli 가 그 방의 모델에게 말한다(`STEP.md` 는 이 일을 말하지 않는다).
  `ask` 를 꺼도 방이 기다리는 길은 남는다 — 제자리를 맴돌면 agent-cli 가 Continue/Stop 을 묻는다. `shell` 은 끌 수 없다: 방은
  `flow send` 로 건을 보낸다. 그래서 `write_file`·`edit_file` 을 꺼도 방은 명령으로 파일을 바꿀 수 있다. 흐름의 옛 열쇠 `ask`(v1.72.0)는 읽지 않는다.
- `at_once`(없어도 된다, v1.74.0)는 서버 이름 → 그 서버에서 이 흐름의 방을 동시에 몇 개까지 깨우는가 — `{"omlx": 2}`. 1 이상의 정수이고 상한은
  없다. 적지 않은 서버는 1 이다. 도는 감사와 wiki 정리와 목표의 물음도 저마다 하나로 센다. 쓰지 않는 서버의 이름은 아무 일도 하지 않는다. 한 번에 건 하나는 그대로라,
  모델이 여럿인 단계와 감사에서만 뜻이 있다. 세는 범위는 아래 "바퀴".
- `wiki`(없어도 된다, v1.77.0)는 이 흐름의 모든 방이 읽고 메모를 남기는 wiki 의 이름(소문자·숫자·`-`, 40자까지). `tidy` 는 건이 닫힐 때 그
  wiki 를 정리하는가 — `false` 면 하지 않고, 없으면 한다. 아래 "wiki".
- `goal`(없어도 된다, v1.80.0)은 사람이 적은 목표 — `{"text": …, "endpoint": …, "model": …, "thinking": "off", "tasks": 10, "folder": "/my/project"}`.
  열린 건이 없으면 그 모델이 다음 일을 만들고, 목표가 끝나면 흐름이 멈춘다. `tasks` 는 Start 한 번에 만들 일의 수(1 이상의 정수, 없으면 10), `folder` 는 첫 일이 시작할 폴더(없으면
  빈 방)다. 흐름은 그 폴더의 git 사본에서 일한다. 아래 "목표".
- `to` 는 다른 단계 이름의 목록. 비면 바로 아래 단계 하나, 마지막 단계의 `to` 는 되돌릴 곳이고 비면 없다.
- **마지막 단계가 건을 닫는다**(v1.79.0). 사람이면 화면의 `Accept`, 모델이면 그 방의 `flow accept FILE` 이다. 건을 닫는 모델은 하나다
  (`Step 2 (check) closes the task, so it has one model.`). 따로 적는 값은 없다 — 마지막 단계의 `by` 가 정한다.
- 판정은 `definition.problem(flow)` 하나다(초안의 검사 줄·Create·엔진이 읽을 때). 빠진 것 한 문장: 이름, 단계 이름(서로 다르게,
  `human`·`closed` 는 쓸 수 없다), 첫 단계는 모델, 건을 닫는 모델 단계는 모델 하나, 모델 단계의 프롬프트와 모델 줄마다의 서버·모델, `ends`·`rounds`, `auditor` 의 서버·모델, `tools_off` 는 이름의 목록이고 `shell` 이 없을 것, `at_once` 는 서버마다 1 이상의 정수, `wiki` 의 이름 규칙, `tidy` 는 참·거짓, `goal` 의 글·서버·모델·`tasks`·`how`(폴더가 쓸 만한가는 보지 않는다 — 쓸 때 본다), `to` 는 다른 단계.
  닿을 수 없는 단계·끝없이 도는 길은 보지 않는다.

## 명령 — 방 안의 `flow`

```bash
export AGENT_BOARD_FLOWS=<보드 데이터 폴더>/flows
FLOW_NAME=<이름> python -m agent_board.flow status            # 열린 건 (`status all` 은 닫힌 것까지)
FLOW_NAME=<이름> FLOW_STEP=human python -m agent_board.flow new FILE
FLOW_NAME=<이름> FLOW_STEP=human FLOW_CASE=<건> python -m agent_board.flow drop FILE
```

흐름 이름·단계·참가자·건 번호는 **환경 값에서만** 읽는다(`FLOW_NAME`·`FLOW_STEP`·`FLOW_ENTRANT`·`FLOW_CASE`). 사람을 대신하는 호출은
`FLOW_STEP=human`. 전역 명령 `flow` 는 설치하지 않는다 — 흐름의 방은 PATH 맨 앞에 `flow` 하나만 든 폴더를 받는다.

| 명령 | 누가 | 하는 일 |
|---|---|---|
| `flow new [<post> \| copy <post> <folder> \| repo <folder>] FILE` | 사람 | 새 건, 첫 단계의 차례. FILE 의 글이 본문, 첫 줄이 제목. `<post>` 는 보드의 글 id — 주면 방이 그 글의 작업 폴더의 복사본에서 시작한다(아래 "글에서 시작한 건"). 엔진은 id 를 적기만 하고, 없는 글이면 방을 만들 때 거절된다. `copy <post> <folder>` 는 같은 일이고, 그 글이 어느 폴더의 사본인지도 적는다(새 일 칸의 시작값). `repo <folder>` 는 git 저장소의 절대 경로 — 방마다 그 저장소의 자기 브랜치에서 일한다(아래 "저장소를 함께 쓰는 건") |
| `flow send [<step>] FILE` | 그 단계의 차례인 쪽 | 갈 곳 가운데 한 곳으로. 곳이 하나면 `<step>` 을 안 적어도 된다. 여럿인데 안 적었거나 목록에 없으면 거절하고 갈 곳을 말한다 |
| `flow vote <참가자> FILE` | 투표로 끝나는 단계의 방, 모두 결과를 낸 뒤 | 그 참가자의 결과에 표 하나와 까닭 |
| `flow pick <참가자>` | 사람, 투표로 끝나는 단계의 건에 | 그 참가자의 가장 최근 결과로 단계를 끝낸다. 상한 전에도 된다 |
| `flow accept [FILE]` | 마지막 단계의 차례인 쪽 | 건이 닫힌다. 모델은 한 일을 FILE 로 주고, 사람은 주지 않는다. 사람은 모델의 마지막 단계를 대신 닫지 못한다(버릴 수는 있다) |
| `flow drop FILE` | 사람, 어느 상태에서든 | 건이 닫힌다(상한이 없으므로 도는 건을 사람이 끊는 길) |
| `flow note FILE` | 사람, 닫히지 않은 건에 | 의견 하나를 남긴다. 건의 단계는 바뀌지 않는다 |
| `flow result [<post>]` | 흐름 인스턴스 | Accept 한 건의 방이 보통 글이 되었다고 적는다 |
| `flow goal WHY [<folder> <copy> <branch> <commit>] FILE` | 흐름 인스턴스 | 목표의 모델이 쓴 일을 새 건으로. WHY 는 까닭 한 문장(장부의 `goals`, `view-case` 의 `goal`). 폴더가 있는 목표면 원본, 그 git 사본, 방들이 갈라질 브랜치와 커밋을 받는다. 열린 건이 있으면 거절한다 |
| `flow diff [<참가자>] [FILE]` | 모델 단계의 방, 글에서 시작한 건에 | 읽기 — 그 방의 폴더가 시작한 글에서 바꾼 파일들, 또는 파일 하나의 차이(아래 "바뀐 파일 보기") |
| `flow next`·`show`·`status [all]`·`todo`·`view`·`view-case`·`step-text`·`room-settings` | 읽기 | |

FILE 은 비면 거절한다. 건의 상태는 단계 이름 또는 `closed`. 사건 하나 = 명령 하나(`"<상태> send|accept|drop|note"`, 누가
(`by`: 단계 이름 또는 `human`), 어디서 어디로, 글). 건은 `send`·`accept`·`drop` 으로만 움직인다 — 방의 답을 읽어 처리하는
길은 없다. 의견(`note`)은 떠난 곳과 간 곳이 같은 사건이고, `next` 의 "몇 번째 왔다" 에 세지 않는다. 건이 지금 단계에 온 뒤
의견이 달렸으면 `view` 의 열린 건(단계 열)과 `view-case` 에 `noted` 가 참이다. `view` 의
`done` 건에는 `noted` 가 없다.

### 모델이 여럿인 단계

모델이 여럿인 단계는 바퀴를 돈다: 모두가 결과를 낸다 → 모두가 표를 낸다. **머지는 바퀴가 하나이고 표가 없는 것이다.** 몇째
바퀴이고 지금 무엇을 낼 때인지는 이번 방문의 사건에서 센다(`rounds.turn`) — 따로 적어 두는 칸은 없다.


- 참가자의 `flow send FILE` 은 건을 옮기지 않고 `"<단계> part"`(누가 = `<단계>/<참가자>`, 떠난 곳 = 간 곳)를 적는다. 이번
  방문에 모두 보냈으면 같은 트랜잭션에서 `"<단계> send"`(누가 = 단계 이름, 글 `Merged <N> parts.`)를 적어 건이 간다.
  마지막 두 글이 함께 와도 `send` 는 한 번이다.
- "이번 방문" = 건을 그 단계로 데려온 사건 뒤. 되돌아오면 모두 다시 보낸다. 한 방문에 두 번 보내면 거절한다
  (`this room has already sent for case #<n> at <step>`).
- 다 모이기 전에는 `flow show` 가 이번 방문의 남의 글을 보이지 않는다(자기 글은 보인다). 사람과 화면은 다 본다. 앞선
  방문의 글과 사람의 의견은 누구나 본다.
- 보낸 방의 `flow next` 는 `NOTHING — case #<n> is <step>; this room has sent, waiting for the other models. Stop.`
- `flow todo` 는 지금 낼 것이 남은 참가자마다 한 줄(`<건> <단계>/<참가자> …`), `view` 의 건은 이번에 낸 참가자의 목록 `sent` 와
  남은 참가자에게 `next` 가 하는 말 `next` 를 갖는다.

투표(`ends: "vote"`)에서 더해지는 것:

- 모두 결과를 내면 표의 때다. `flow vote <참가자> FILE` 은 `"<단계> vote <참가자>"` 를 적는다 — 누구에게 냈는지는 엔진이 사건의
  이름에 적고, 모델의 글에서 읽지 않는다. 자기 결과에 내도 된다. FILE 에는 결과마다의 장점과 단점, 고른 까닭을 쓴다.
- 모든 표가 하나에 갔으면 마지막 표와 같은 트랜잭션에서 `"<단계> send"`(누가 = 단계 이름)를 적어 건이 간다. 글은
  `Recommended: B — 3 of 3, round 2.` 와 그 결과의 글 전문이다.
- 표가 갈리면 다음 바퀴다. 모두 지적된 것을 고쳐 결과를 다시 낸다(바꿀 것이 없어도 낸다). `rounds` 번째 바퀴에도 갈리면 건은 그
  자리에 머물고 엔진은 아무것도 적지 않는다. `todo` 에는 그 건의 줄이 없고, `view` 의 건은 `pick` 이 참이며 `need_you` 에 센다.
- `flow pick <참가자>` 는 `"<단계> send"`(누가 = `human`)를 적는다. 글은 `Picked: B.` 와 그 참가자의 이번 방문의 가장 최근 결과다.
- 표도 결과처럼 모두 낼 때까지 방끼리 안 보인다. 지난 바퀴의 것은 다 보인다.
- 때에 맞지 않으면 거절한다: `voting opens when every model has sent (waiting for B, C)`, `every model has sent for round <n>;
  vote with: flow vote <model> FILE`, `this room has already sent for round <n>`, `this room has already voted in round <n>`,
  `<단계> has A, B, C`, `<단계> does not end by vote`, 상한 뒤에는 `<단계> had <n> rounds without a unanimous vote; a person picks the
  result`.
- `flow next` 는 둘째 바퀴부터와 표의 때에 몇째 바퀴인지와 끝내는 명령을 말한다. `view` 의 건은 `round`·`rounds`·`voting`·`pick` 을,
  `view-case` 는 투표 단계마다의 표 `votes`(건이 떠난 뒤에도 마지막 방문의 것 — 거기 있으면 지금의 바퀴 `now`, 사람이 골랐으면 `picked`)를 갖는다. 투표
  단계가 있는 흐름에만 있다.
- 되돌아오면 첫 바퀴부터 다시 한다. 다른 결과를 원하면 그 단계로 되돌린다.
- 빈 방에서 시작한 건은 글만 넘어간다 — 겨루는 결과물을 공용 폴더에 두면 섞인다. 파일로 겨루려면 글에서 시작한다(아래).

## 흐름의 방

- 방은 (건, 단계, 참가자)마다 하나 — 모델이 하나인 단계는 방 하나다. 제목은 `<흐름> #<건> <단계>`, 모델이 여럿이면 끝에
  참가자(`… analyze B`). 글의 `flow` 는 `{name, step, entrant, case}`. 건이 그 단계에 처음 올 때 만들고, 다시 오면 같은 방을 깨운다. 건이 닫히면 지운다.
  글에서 시작한 건과 저장소를 함께 쓰는 건은 다르다(아래).
- 흐름을 고쳐도(아래 "흐름 고치기") 방은 지우지 않는다 — `STEP.md` 를 다시 쓰고, 서버·모델·사고·꺼 둔 도구·wiki 가 바뀐 참가자의 방은
  내려갔다가 새 값으로 다시 뜬다(보드는 늘 `--resume` 으로 띄우므로 대화·폴더는 그대로).
- 서버·모델·사고는 그 참가자의 줄의 값, `tools_off` 는 단계의 값(쉼표로 이은 글, 없으면 `""`), `auto_approve` 는 켠다. 흐름에 `wiki` 가 있으면 노브 `wiki` 도 준다. agent-cli 가 `tools_off` 를 모르면(10.197.0 미만, 또는 올린 뒤 보드를
  다시 시작하지 않았으면) 방을 만들지 못하고 `Could not create the room for #3 build B: Bad knob value: unknown knob 'tools_off'` 라고 말한다. `wiki` 를 모르면(10.198.0 미만) wiki 가 있는 흐름만 같은 꼴로 거절된다(`unknown knob 'wiki'`). 방 폴더에는 `STEP.md` 와 `tmp/` 만 있다.
- `STEP.md` = ① 단계의 `prompt` ② `## Your angle`(그 줄에 `angle` 이 있으면) ③ 명령 표(갈 곳마다 한 줄 — 머지면
  `<step>, when every model has sent`, 투표면 `flow send FILE`·`flow vote <model> FILE` 두 줄, 건을 닫는 단계면 맨 앞에 `flow accept FILE` 과 `the task closes`) ④ `common.md`(한 바퀴의 순서, 파일이 어디 남는지 — 흐름에 `wiki` 가 있으면 그 폴더의 자리와 그것이 공용 폴더가 아니라는 한 줄도)와, 저장소를 함께 쓰면 `## The repository`(`flow.py` 의 `REPO`), 모델이 여럿이면 `several.md`(다른
  모델도 같은 일을 한다, 모두 보내기 전에는 서로의 글이 안 보인다, 공용 폴더에서 남의 파일을 고치지 않는다) 또는 `vote.md`(네가 누구인지
  — `You are model B.`, 바퀴의 순서, 표의 글에 쓸 것) ⑤ 흐름의 `rules`.
- 깨우는 말은 보통의 요청 하나: `Read STEP.md and run one cycle.` 보내지 않고 끝난 방을 다시 깨우는 말은 다르다(아래 "바퀴").
- 빈 방에서 시작한 건에서 방 사이에 넘어가는 것은 `flow show` 의 글(건의 본문과 사건의 글)과 **공용 폴더** 뿐이다.

### 글에서 시작한 건 (v1.67.0)

일을 만들 때 보드의 글을 하나 고를 수 있다(`New task` 의 `Files from`, 명령은 `flow new <post> FILE`). 규칙은 하나다:
**건은 "지금의 폴더" 하나를 갖고, 방은 그 복사본에서 시작한다.** 고르지 않으면 지금의 폴더가 없고 방은 빈 폴더다 — 이 절의
어느 것도 해당하지 않는다.

- **이 컴퓨터의 폴더에서**(v1.71.0): `Files from` 의 `A folder on this computer…` 에 경로를 적으면(`~` 도 된다) 보드가 그 폴더를 복사해
  보통 글을 먼저 만들고, 다 복사되면 그 글에서 시작하는 일을 만든다 — 그 뒤로는 고른 글과 다를 것이 없다. 글의 제목은 폴더의
  이름, 서버·모델은 보드의 기본값이고, 일이 끝나도 남아 다음 일이 고를 수 있다. 복사하는 것은 글을 복사할 때와 같다 — 맨 위의
  `.agent-cli` 만 빼고 전부, 링크는 링크로. 그래서 `.env`·`node_modules` 도 간다. 기다리는 곳은 폼이다(`Copying files… 43%`): 그동안
  화면을 떠나면 글은 남고 일은 생기지 않는다. 복사에 실패하면 글도 일도 남지 않는다.
  받지 않는 폴더: 절대 경로가 아닌 것, 없는 것, 읽을 수 없는 것, 보드의 자료 폴더와 겹치는 것(안이든 품든 — 품으면 사본이 자기
  안으로 끝없이 들어간다), 맨 위의 `.git` 이 파일인 것(git worktree·submodule — 사본의 커밋이 원본 저장소로 간다).
- **지금의 폴더** 는 마지막으로 파일을 넘긴 방이다. 모델이 하나인 단계의 `send` 는 그 방, 투표 단계는 넘어간 결과(몰표의 권고
  또는 사람의 `pick`)를 낸 참가자의 방. 머지 단계와 사람 단계의 `send` 는 글만 넘기므로 바꾸지 않는다. 아직 없으면 고른 글이다.
  장부의 사건에서 계산한다(`rounds.files_at`) — 정의를 보지 않으므로 흐름을 고쳐도 지난 방문의 뜻은 그대로다.
- **앞으로 들어오면 새 복사본, 뒤로 되돌아오면 있던 방.** 건이 단계에 앞으로 들어올 때마다(정의의 순서로 보낸 단계보다 뒤)
  그 단계의 방을 새로 만든다 — 파일은 복사하고 대화(`.agent-cli`)는 복사하지 않는다. 뒤로 오면 있던 방이 파일도 대화도 그대로
  이어 간다. 투표의 바퀴 사이도 같은 방이다. 방의 글의 `flow` 에 `since`(마지막으로 앞으로 들어온 사건의 id, `rounds.since`)가
  붙고, 그 값이 지금과 다른 방은 바퀴가 지운다.
- **지금의 폴더인 방은 지우지 않는다.** build 가 보낸 건을 머지 단계로 되돌리면 다시 build 로 들어올 때 옛 build 의 방이 지금의
  폴더다. 새 방은 거기서 복사하고, 옛 방은 다음 단계가 파일을 넘긴 뒤에 지운다 — 그동안 같은 이름의 방이 둘이다.
- **복사** 는 보드의 복제 작업이다(`POST /api/posts` 의 `clone_files`). 끝날 때까지 깨우지 않는다 — `Copying files for #3 build B`.
  실패하면 `Could not create the room for #3 build B: <까닭>` 이고, Start 를 누르거나 보드가 그 기록을 버릴 때까지(10분) 다시 하지
  않는다. 보드가 도중에 다시 뜨면 다 복사됐는지 알 수 없으므로 그 방을 지우고 다시 만든다. 보낸 방이 아직 일하는 동안에는
  복사하지 않는다.
- **Accept** 하면 지금의 폴더인 방이 보통 글이 된다 — 모델이 닫았으면 그 방이다(`POST /api/posts/{id}/release`): 제목은 일의 제목, `STEP.md` 는 지우고 `auto_approve` 는
  끄고 도구는 모두 켠다. `tmp/` 와 그 방의 대화는 남는다. 바퀴가 하고, 흐름이 멈춰 있어도 한다. 지금의 폴더가 고른 글 그대로면 새 글은 없다.
  Drop 은 모든 방을 지운다. 고른 글은 어떤 경우에도 고치지 않는다.
- 장부의 표 `files` 에 고른 글과 결과 글의 id 가 있다(글에서 시작한 건에만 한 줄). `view`·`view-case` 의 건은 `files` 를 갖는다.
- 건 화면: `Started from: <글>`, `Files now: design/B`(그 방으로 가는 링크), Accept 뒤 `Result: <새 글>`, 방마다 바뀐 파일로 가는 줄(아래).
- `STEP.md` 의 "Where files live" 에서 두 줄이 다르고 한 줄이 는다 — 방의 폴더가 일의 파일의 복사본이라는 것, 무엇이 다음 단계로
  가는가(끝내는 법마다 한 문장), 그리고 `flow diff`(투표 단계면 다른 모델의 것도). 문구는 `flow.py` 의 `FOLDER_COPY`·`PASSES_COPY`·`DIFF`·
  `DIFF_OTHERS`.

알아 둘 것:

- 방마다 통째로 복사한다. 이 머신에서 잰 시간: 76 MB·2,076 파일 0.5 초, 2,258 MB·42,167 파일 15 초.
- **밖을 가리키는 링크** 는 링크로 복사된다. 고른 글의 폴더에 절대 경로 링크가 있으면 모든 방이 그 너머의 **같은 실제 폴더** 에 쓴다 —
  고른 글이 쓰는 그 폴더다. `.git` 이 파일인 폴더(git worktree)도 방의 커밋이 원래 저장소로 간다.
- 파일 안에 적힌 절대 경로(venv 등)는 복사본에서도 고른 글의 폴더를 가리킨다.
- 고른 글이 일하는 중에 복사하면 쓰다 만 파일이 들어갈 수 있다.
- 고른 글의 맨 위에 `STEP.md` 가 있으면 방에서는 엔진의 것으로 바뀌고, 결과 글에는 없다.

### 바뀐 파일 보기 (v1.68.0)

글에서 시작한 건의 방이 무엇을 바꿨는지 본다. 규칙은 하나다: **차이는 언제나 "일을 시작한 글의 폴더(지금의 모습)" 대비 "그 방의
폴더" 다.** 그래서 뒤 단계의 차이에는 앞 단계가 바꾼 것도 들어 있고, 일을 시작한 뒤 그 글을 고치면 그것도 섞인다 — 화면과 명령의
첫 줄이 `Compared with the post "<제목>" as it is now.` 라고 말한다. 셈은 `compare.py`, 부를 때만 한다.

- **사람**: 건 화면에 방마다 `build — changed files`(지금의 폴더인 방은 끝에 `· files now`). 누르면 `build — 4 files changed` 와 파일마다
  종류와 `+12 −3`, 파일을 누르면 그 차이. 건 화면은 몇 초마다 다시 그리므로 거기서는 비교하지 않고, 수는 목록을 열 때 센다.
  시작한 글이 지워졌으면 줄 대신 `The starting post is gone — no comparison.`
- **모델**: `flow diff`(내 방의 목록), `flow diff <참가자>`(같은 단계의 다른 모델의 것), 끝에 파일을 적으면 그 파일의 차이. 다른 모델의
  것은 `flow show` 와 같은 판정으로 보인다(`flow.gathering`) — 결과를 모으는 동안(고치는 바퀴 포함)에는 거절하고, 표를 내는 동안과
  상한 뒤에는 보인다. 머지는 모두 보내는 순간 건이 떠나므로 그 단계에서 남의 것을 볼 때가 없다.
- 폴더의 경로는 보드만 안다. `flow diff` 는 흐름 인스턴스에 묻고(`serve.json` 의 포트, `GET /api/case/<n>/folders`) 비교는 자기가 한다.
  인스턴스가 내려가 있으면 `the flow's instance is not answering; try again in a minute`.
- 크기와 수정 시각이 같은 파일은 읽지 않고 같다고 본다. 시각만 다르면 내용으로 정한다. 실행 권한만 바뀐 것은 나오지 않는다.
- 맨 위의 `.agent-cli/`·`STEP.md`·`tmp/` 는 뺀다(고른 글에 원래 있던 것이라도). 이름이 `.git`·`__pycache__`·`.pytest_cache`·`node_modules`·
  `.venv`·`.mypy_cache`·`.ruff_cache` 인 폴더는 `__pycache__/ (38 files)` 한 줄로 접는다 — 크기와 시각만으로 세고, 머리의 `files changed` 에는
  넣지 않는다.
- 링크는 따라가지 않고 `link to <가리키는 곳>` 한 줄로 비교한다. UTF-8 로 읽히지 않는 파일은 `binary`, 2 MB 를 넘는 파일은
  `too large to compare`. 목록도 차이도 한 번에 500 줄까지이고, 넘으면 끝에 `… 1,204 more lines`.

### 새 일 칸의 시작값 (v1.79.1)

**`New task` 의 칸은 가장 최근에 만든 건이 쓴 폴더와 쓰는 법으로 채워져 그려진다.** 그 건이 폴더에서 시작하지 않았으면(빈 방, 고른 글) 빈 칸이다. 닫힌 건도 센다.

- 따로 저장하는 설정은 없다 — 장부에서 읽는다(`Ledger.last_folder`, `view` 의 `last_folder`). 함께 쓴 저장소는 표 `repos`, 복사한 폴더와 목표가 만든 건의 원본은 표 `folders` 에 있다(목표의 건은 `repos` 에 그 사본이 함께 적힌다 — 칸에는 원본이 뜬다). v1.79.0
  이하에서 복사로 만든 건은 폴더가 적혀 있지 않아 빈 칸이다.
- 제출 때의 검사는 손으로 적었을 때와 같다.
- 채워진 채로 둔 동안의 줄은 `Filled in from the last task.` 이고, 폼에 손을 댈 때 폴더를 본다 — 화면은 5 초마다 다시 그려지고, 보는 일은 파일을 세는 일이다.
- 화면은 그려진 값에서 바꾼 칸이 있거나 쓰는 중이면 다시 그리지 않는다.

### 저장소를 함께 쓰는 건 (v1.75.0)

`Files from` 의 `A folder on this computer…` 에 git 저장소(맨 위의 `.git` 이 폴더)를 적으면 고르는 칸이 나온다: `Copy it for every room`(기본 —
위의 "글에서 시작한 건")과 `Rooms share it — each on its own branch`. 함께 쓰기의 규칙은 하나다: **방마다 브랜치 하나와 worktree 하나다.
이름과 시작점은 보드가 장부에서 계산해 `STEP.md` 에 적고, git 은 방이 실행한다. 보드가 이 저장소에서 git 을 실행하는 것은 닫힌 건의 빈 브랜치를 지울 때뿐이다.** 글도 복사도 없다 — 방은 빈 폴더로
시작해 그 안의 `work/` 에 worktree 를 만들고, 커밋은 적은 저장소에 쌓인다. 사람의 checkout 은 그대로다.

- **브랜치의 이름** 은 `flow/<흐름>-<건>-<단계>-<참가자>`. 방의 규칙은 글에서 시작한 건과 같다 — 앞으로 들어오면 새 방, 뒤로 되돌아오면 있던 방(있던
  `work/`). 그래서 한 단계의 둘째 방부터 끝에 몇째인지가 붙는다(`flow/t-3-verify-A-2`). 적어 두지 않고 사건에서 센다(`rounds.births`·`branch`).
- **시작점** 은 그 방이 **생긴 때** 의 "지금의 폴더" 인 방의 브랜치(`rounds.started_at`), 아직 없으면 일을 넣을 때의 커밋. 투표 단계 뒤에는 몰표를 받은(또는
  사람이 고른) 참가자의 브랜치이고, 머지 단계와 사람 단계는 글만 넘긴다. 되돌아온 방의 시작점은 바뀌지 않는다.
- 일을 넣을 때 저장소의 경로와 지금의 브랜치·커밋을 장부의 표 `repos` 에 적는다. `.git/HEAD`·`refs/heads/`·`packed-refs` 를 읽을 뿐이라, 커밋이 하나도
  없거나 ref 를 `reftable` 로 두는 저장소는 함께 쓸 수 없다(복사는 된다). 커밋하지 않은 것(고치던 파일, `.env`, `node_modules`)은 방에 없다.
- 받지 않는 것: 폴더에서 시작할 때 받지 않는 폴더 전부, 이 건의 방이 만들 이름이나 `flow` 라는 브랜치가 벌써 있는 저장소(`… already has the branch
  flow/t-1-build-A, so this task cannot make its own.` — 지운 흐름의 이름을 다시 쓰면 건 번호가 1 부터라 생긴다). 함께 쓰는 일은 브라우저의 요청만 받는다
  (`Origin` 필수, 보드의 `POST /f/<이름>/task` 가 본다 — 인스턴스로 넘길 때 `Origin` 을 떼기 때문이다).
- `STEP.md` 에 `## The repository` 절이 붙는다: 저장소, 자기 브랜치, worktree 를 만드는 명령(값을 채운 글자 그대로), `work/` 안에서만 일하라는 것. 투표
  단계에는 다른 모델마다 `git -C work diff <시작점> <그 브랜치>` 한 줄. "Where files live" 의 마지막 줄도 무엇이 다음 단계로 가는가로 바뀐다. 문구는
  `flow.py` 의 `REPO`·`REPO_OTHERS`·`PASSES_REPO` 한 곳이다 — 바꾸면 실제 모델로 다시 잰다.
- 모델 단계의 방은 자기 브랜치가 저장소에 없으면 `flow send` 와 `flow accept` 를 거절당한다 — 다음 방이 갈라질 곳도, 결과도 없기 때문이다. 커밋하지 않고 보냈는지는 보지 않는다.
- 건 화면: `Repository: <경로> · started from main (a3f9c21) · nothing is copied`, 방마다 `design/B — branch flow/t-3-design-B`, 지금 넘어가는 것에 `· branch
  now`. 저장소가 없어졌으면 첫 줄 끝에 `· it is not there now`. `flow diff` 와 바뀐 파일 화면은 없다(견줄 글이 없다).
- **Accept·Drop** 하면 바퀴가 방을 모두 지운다. 보통 글이 되는 방은 없고, 결과는 브랜치다. 닫힌 건의 화면이 커밋이 있는 브랜치에 사람이 할 명령을 보인다 — `git merge <결과>`(Accept 뒤에만),
  그리고 치우기: `git worktree prune` 다음에 `git branch -D <나머지>`. 순서와 때가 중요하다: 방의 폴더가 남아 있으면 git 은 그 브랜치를 지우지 않는데,
  멈춘 흐름은 방을 지우지 않는다.
- **빈 브랜치**(v1.79.1): 방을 지운 바퀴가 이어서 그 건의 방들의 브랜치 가운데 일을 넣을 때의 커밋 그대로인 것을 지운다(`repo.drop_empty`). 커밋이 있는 것은
  남는다. 폴더가 없어진 그 건의 worktree 기록도 지운다 — `git worktree prune` 은 쓰지 않는다. 잠시 빠진 디스크에 있는 사람의 worktree 까지 끊기 때문이다. 사람이 checkout 해 둔
  브랜치는 git 이 거절한다. 못 하면 흐름 화면이 `12-29 10:42 · Could not remove the empty branches of #3 in <경로>: <까닭>` 이라고 말하고 흐름은 그대로 간다. 다시 하지 않는다.
  어디까지 했는가는 `state/branches.json`(모양은 아래 `state/tidy.json`)에 있다. 이 파일이 없으면 이미 닫힌 건도 모두 본다.
- 닫힌 건의 화면에서 결과 브랜치에 커밋이 없으면 `Result: no commits to merge` 이고 합치는 명령이 없다. 저장소에 없는 브랜치의 줄에는 `· not there now` 가 붙는다.

알아 둘 것: 방이 커밋하지 않은 것은 방이 지워질 때 사라진다. 도는 건의 방을 보드에서 지우면 새 방이 같은 이름을 받아 git 이 거절한다. 다른 방의 브랜치는 모두
보내기 전에도 읽을 수 있다(숨기는 것은 `flow show` 뿐이다). `git worktree prune` 은 그 저장소의 끊어진 worktree 기록을 모두 치운다. 흐름을 지우면 열린 건의 브랜치는 비었어도 남고 명령을
보일 화면은 없다. Modify 로 뺀 모델의 브랜치는 화면의 목록과 치우는 명령에 없다. 방을 복제하면 사본의 `work/` 도 같은 브랜치에 커밋한다.

### 공용 폴더 `shared/`

흐름마다 하나, `flows/<이름>/shared/`. 모든 단계와 모든 건이 함께 쓰고, 건이 닫혀도 남는다(방의 폴더는 지워진다).
한 단계가 만든 스크립트를 다른 단계와 다음 건이 쓰는 자리다. 방은 그 절대 경로를 환경 값 `FLOW_SHARED` 와
`STEP.md` 에서 안다. Create 때 만들고, 없으면 방을 준비할 때 만든다. Delete 때 흐름 폴더와 함께 `.trash/` 로 간다.
엔진은 그 내용을 읽지 않고, 잠금·정리도 없다 — 모델이 여럿인 단계에서는 방들이 함께 쓸 수 있어, 남의
파일을 고치지 말라고 `STEP.md` 가 말한다. 흐름의 방은 `auto_approve` 라 agent-cli 의
워크스페이스 봉쇄가 그 폴더에 쓰는 것을 묻지 않는다(민감 경로 사전만 예외).

## 흐름 인스턴스

흐름 하나 = 프로세스 하나(`python -m agent_board.flow serve <이름> --port 0 --board URL --base-path /f/<이름>`).
보드가 띄우고, 방처럼 별도 세션이라 보드가 내려가도 돈다. 흐름 폴더의 `serve.json` `{pid, port}` 으로 보드가 잇는다.
포트는 인스턴스가 OS 에서 받아(`--port 0`) 듣기 시작한 뒤에 적는다 — 방의 포트 범위와 상관없다.

**인스턴스는 방의 loopback 포트로 직접 말하고, 보드에는 보드의 일만 묻는다**(v1.58.1). 보드에는 글 목록·방 만들기·
띄우기·지우기를, 방에는 그 포트(글 목록의 `port`)로 준비 확인(`GET /api/health`)·깨우기(`POST /api/input`)·
멈춤(`POST /api/stop`)을. 방은 `--trust-local` 이라 loopback 요청에 토큰이 없다. 게이트웨이(board-proxy·caddy)는
브라우저의 길이라 거치지 않는다 — 두 게이트웨이에서 같은 코드다. 방이 거절하면 방이 말한 까닭, 방에 닿지 못하면
`Could not wake #<n> <step>: the room did not answer`(방이 내려갔다 — 다음 바퀴가 보드의 status 로 보고 다시 띄운다).

**HTTP**(`--port`, 127.0.0.1 — 보드가 `/f/<이름>/…` 를 넘긴다): 화면과 폼 길(`/`, `/case/<n>`, `/case/<n>/diff/<글 id>[?file=<경로>]`, `POST /task`,
`POST /case/<n>/send|accept|drop|note|pick`, `POST /start`·`/stop`)과, JSON 으로 묻고 답하는 `/api/`:

| 요청 | 하는 일 | 답 |
|---|---|---|
| `GET /api/state` | 엔진의 `view` + 바퀴의 한 문장 + 사람이 볼 방 | 200 JSON (열린 건마다 `noted`) |
| `GET /api/case/<n>` | 엔진의 `view-case` 그대로 | 200 JSON, 없는 건이면 404 `{"error": …}` |
| `GET /api/case/<n>/folders` | 글에서 시작한 열린 건의 폴더들 — 시작한 글(`source`, 지워졌으면 null)과 지금 쓰는 방마다 `workspace`. `flow diff` 가 묻는다 | 200 JSON, 그런 건이 아니면 404 `{"error": …}` |
| `POST /api/case/<n>/send` | 본문 `{"to": "<step>", "note": "<글>"}` → `flow send [<to>] FILE` | 200 `{"state": …}`, 거절 409 `{"error": …}` |
| `POST /api/case/<n>/note` | 본문 `{"note": "<글>"}` → `flow note FILE` | 위와 같다 |

`/api/` 의 결정과 화면의 폼은 같은 판정 하나(`Instance.decide`)를 지난다 — 거절 문장도 같다(글이 비면
`Write a reason first.`, 그 밖에는 엔진의 문장). `Content-Type` 이 `application/json` 이 아니면 415, 본문이 JSON 객체가
아니면 400. 승인(`accept`)·버림(`drop`)·고르기(`pick`)·새 일·Start·Stop 은 `/api/` 에 없다 — 사람의 버튼으로만. 요청 출처 규칙은 화면과
같다.

**바퀴**(5 초마다, Start·새 일·사람의 결정 때는 곧바로): 닫힌 건의 방과 정의에 없는 참가자의 방을 지우고 →
답을 기다리는 방(보드의 `awaiting_input`)이 있으면 그 방을 깨우지 않고 아무것도 진행하지 않는다(`Waiting for your answer: #<n> <step>`) →
닫힌 건이 있으면 그 저장소의 빈 브랜치를 지우고 wiki 를 커밋하고, 그 메모를 다음 정리로 넘기고 → 닫힌 건이 있으면 wiki 정리를, 사람의 결정이 밀렸으면 감사를, 열린 건이 없고 목표가 있으면 다음 일을 묻기를 시작하고(아래 "wiki"·"감사"·"목표") →
진행 중인 건·단계의 참가자 가운데 지금 낼 것(결과, 또는 표)이 남은 것을, 서버마다 `at_once`(없으면 하나)까지 (방이 없으면
만들어) 깨운다. 진행 중인 것이 없으면 모델 단계의 차례인 가장 오래된 건이다.
**한 번에 건 하나가 진행하고, 서버 하나에서는 `at_once` 만큼의 방이 일한다** — 자리가 모자라면 자리 순서(`A`·`B`…)로 먼저 얻는다. 모델이 하나인 단계는 방 하나가 일한다. 다른 건은 그
단계가 끝난 뒤에 시작한다 — 투표의 바퀴 사이에도 그렇다. 투표에서는 참가자마다 방 하나를 결과·표·다음 바퀴마다 다시 깨운다
(대화가 이어진다). 상한에서 멈춘 건은 사람 단계의 건처럼 다른 건을 막지 않는다. 바퀴의 문장은 도는 것과 사람을 기다리는 것을 함께 말한다 —
`A room is working: #2 design B · Ended without sending: #2 design A · Waiting for your pick: #1 design · Waiting for you: 1 task(s)`.
내지 않고 끝난 방이 여럿이면 첫 하나를 말한다(나머지는 건 옆의 칩과 참가자의 한 줄에 있다). 답을 기다리는 방이 있는 동안에는 끝난
방을 적지 않는다.

세는 것은 이 흐름의 일하는 방(과 유예 안의 깨운 방)과 도는 wiki 정리와 감사다. **흐름마다 센다** — 다른 흐름, 보통 글, 프롬프트 자동 작성은 보지
않는다. 두 흐름이 같은 서버에 2 씩이면 넷이 돌 수 있다. 새로 깨울 때 보는 수이지 벽이 아니다: 사람이 방에 직접 말을 걸면 넘을 수 있다.
세는 것은 방이지 모델 요청이 아니다. 방마다 띄우고 준비하는 일은 한 바퀴 안에서 차례로 한다.

**보내지 않고 끝난 방은 한 번만 다시 깨운다**(명세 7-4, v1.69.0). 낼 것이 결과든 표든 같다. 인스턴스는 깨운 방(건, 단계,
참가자)마다 깨운 때(깨우기 요청이 돌아온 때), 그때의 할 일(`flow next` 의 말), 다시 깨운 것인지를 메모리에 둔다. 할 일이
바뀌면(표의 때, 다음 바퀴) 앞의 기억은 지워진다 — 할 일 하나에 한 번이다.
- 유예(`WAKE_GRACE_SECONDS`, 10 초 — 깨우기가 방의 status 에 working 으로 보이기까지) 안이면 working 이 아니어도
  일하는 중으로 본다: 다시 깨우지 않고 다른 건도 시작하지 않는다. 바퀴가 곧바로 다시 돌 때(바퀴 도중에 Start·새 일·결정)
  방금 깨운 방을 또 깨우던 경합도 이것으로 막는다.
- 유예 뒤 working 이 아니고 할 일이 그대로면 보내지 않고 끝난 것이다. 처음이면 다시 깨운다(`Woke #<n> <step> again`). 말은
  ``The last cycle ended without sending. If work is left, finish it; then run `flow next` and end the cycle as it says.``
  고르는 순서와 유예는 처음 깨울 때와 같고, 이미 시작한 건이라 아직 시작하지 않은 건보다 먼저다. 방이 내려가 있으면 띄우고 다음
  바퀴에 깨운다 — 말을 넣은 때에만 센다. 방이 지워져 새로 만들었으면 처음의 말로 깨운다. 그때까지는 사람에게 알리지 않는다.
- 다시 깨운 뒤에도 그러면 `Ended without sending: #<n> <step>`(모델이 여럿이면 끝에 참가자): 더 깨우지 않고, 그 건을 `need you` 에
  세고, 흐름 화면의 건 옆과 건 화면에 그 방으로 가는 링크 `ended without sending`.
  **나머지 참가자와 다른 건은 계속 진행한다.** 모델이 여럿인 단계의 건은 모두 낼 때까지 그 단계에 머문다.
- 사람이 그 방에 말을 걸면 방이 다시 working 이 되어 일하는 방으로 센다. `flow send` 하면 건이 움직여 기억과 표시가
  사라진다. 또 보내지 않고 끝나면 표시는 그대로다. Drop 도 된다. Stop → Start 는 기억을 모두 지워 처음부터 깨운다.
- 기억은 메모리뿐이라 인스턴스가 다시 뜨면 처음부터 깨운다. 같은 단계를 몇 번 도는지는 세지 않는다(상한 없음).
- 답을 기다리는 방이 먼저다 — 한 건에 `waiting for your answer` 와 `ended without sending` 이 함께 보이지 않는다.

- `state/started` 가 스위치다. Stopped 면 방을 깨우지 않는다 — 화면과 사람의 명령은 된다(새 일도 생긴다).
- Stop 은 지금 하는 일도 멈춘다: 일하는 방의 턴을 멈추고(방 화면의 ■ 와 같은 `POST /api/stop`, 방의 포트로), 도는 wiki 정리와 감사와 목표의 물음은 다음 바퀴가
  끝낸다.
- Drop 은 그 건의 방이 일하고 있으면 같은 길로 멈추고, 다음 바퀴가 방을 지운다. Pick 은 건이 떠난 단계의 일하던 방만 멈춘다(방은 남는다).
- 자기 `flow.json` 이 없어지면(Delete 가 옮겼다) 스스로 끝난다.
- 보드가 거절하면(4xx·5xx) 문장은 보드가 말한 까닭이다 — `Could not create the room for #<n> <step>: <까닭>`,
  `Could not open the room …`, `Could not wake …`, 그 밖에는 `The board refused: …`. `Board is not reachable` 은 정말 닿지 못했을 때만.
- 답을 기다리는 방: agent-cli 의 질문은 런을 막지 않으므로 그 방은 `running`(물은 뒤 런을 끝냄)이나
  `working`(제자리 대기)으로 보고된다. 바퀴는 status 가 아니라 `awaiting_input` 을 본다. 그 건은 `need you` 에 세고,
  흐름 화면의 건 옆과 건 화면에 그 방으로 가는 링크 `waiting for your answer` 를 단다. 답은 그 방의 질문 칸으로만 간다.

### wiki (v1.77.0)

**흐름에 `wiki` 를 적으면 모든 방이 그 wiki 의 문서를 읽고 메모를 남긴다. 메모는 건이 닫힌 뒤, 사람이 그 건에서 한 결정과 함께
정리된다.** wiki 는 `~/.agent-cli/wikis/<이름>/` 이고 읽기·메모·정리는 agent-cli(≥ 10.198.1)가 한다. 여러 흐름과 보통 글이 한 wiki 를 함께 쓸 수 있다.

- **폴더**(v1.79.2): 흐름을 Start 하면 그 wiki 의 폴더가 없을 때 빈 폴더를 만든다(`Tidy.make`). 방이 읽는 `STEP.md` 가 그 자리를 적으므로, 방이 깨기
  전에 있어야 한다. `wiki` 는 멈춘 흐름에서만 바뀌어 Start 한 곳이면 된다. 떠 있는 흐름에서 지운 폴더는 다음 Start 가 만든다. 못 만들면 흐름은 그대로 가고
  화면이 다음 Start 까지 `Could not make the wiki folder: <까닭>` 이라고 말한다.
- 방의 메모는 건마다 묶음 하나, `inbox/<흐름>-<건>-<건이 만들어진 때>/` 에 모인다. 보드가 방을 띄울 때 그 이름을 환경 값
  `AGENT_CLI_WIKI_BUNDLE` 로 준다. 글에 `wiki` 가 있을 때만이다 — 떠 있는 방 안에서 wiki 를 켜면 묶음이 없어 보통 글의 메모처럼 다음 정리에 들어간다.
- 건이 닫히면(Accept·Drop) 바퀴가 그 건의 방을 지운 **뒤에** 묶음에 `decisions.md` 를 쓴다: 건의 제목과, 사람이 한 일 전부(되돌리기·보내기·Pick·의견·
  Accept·Drop)와 그 까닭. agent-cli 는 이 파일이 있는 묶음만 정리한다. 그래서 열린 건의 메모는 다른 방이 아직 읽지 못한다.
  따로 적어 두는 것이 없어 도중에 죽어도 다음 바퀴가 다시 한다. `tidy` 가 `false` 여도 쓴다. wiki 를 바꾼 흐름의 옛 메모도 닫히게 모든 wiki 를 본다.
- **커밋**(v1.79.0): 건이 닫히면(누가 닫든, Accept 든 Drop 이든) 바퀴가 그 건의 방을 지운 뒤, 묶음을 넘기고 정리하기 **전에** `agent-cli wiki commit <이름>
  --message "<흐름> #<건>: <제목>"` 을 한 번 부른다(agent-cli ≥ 10.199.0). 방이 wiki 에 직접 쓴 문서가 정리의 커밋과 섞이지 않고 남는다. 모델을 부르지 않아
  서버의 자리를 세지 않고, 정리 모델이 없거나 `tidy` 가 `false` 여도 한다. wiki 폴더가 없으면 하지 않는다. 정리가 도는 중이면 그 뒤에 한다. 두 바퀴 사이에
  여럿이 닫혔으면 한 번에, 마지막에 닫힌 건의 이름으로 담는다.
- `state/commit.json` 은 아래 `state/tidy.json` 과 같은 모양이고 화면의 한 줄도 같다: `12-29 10:42 · <명령이 말한 마지막 줄>`. 됐든 못 했든 적고 다시 하지 않는다 —
  못 담은 문서는 다음에 건이 닫힐 때 담긴다. 명령을 모르는 agent-cli 면 `Could not commit <이름>: agent-cli 10.199.0 or newer is needed.` 이고 건은 그대로 닫힌다.
- 정리는 `agent-cli wiki tidy <이름>` 한 번(아래 "옆 실행"), 1800 초까지. 때는 마지막 정리가 시작한 뒤에 닫힌 건이 있을 때다. 되돌리기와 의견 뒤에는 돌지
  않는다. 모델은 그 wiki 의 것(`wiki.json`, 보드의 Wiki 화면에서 고른다) — 고르지 않았으면 돌지 않고 흐름 화면이
  `Wiki <이름> has no model to tidy with. Choose one on the Wiki page.` 라고 말한다. 고르면 밀린 것부터 한다.
- 차례는 정리, 감사, 목표, 방이다. 방 하나처럼 그 서버의 자리 하나(`at_once`)를 쓴다. 이미 도는 것을 먼저 센다 — 적지 않은 서버면 정리하는 동안 그 서버의 방은 기다린다.
- `state/tidy.json` `{tried, at, said}`: `tried` 는 마지막 정리가 시작할 때의 마지막 닫은 사건 번호, `said` 는 그 결과의 한 문장. 됐든 못 했든 적는다 —
  못 넣은 메모는 wiki 에 남아 다음에 건이 닫힐 때나 `Tidy now` 가 다시 한다. Stop 이나 인스턴스의 끝으로 멈춘 정리는 적지 않아 Start 뒤에 다시 한다.
- 화면: 도는 동안 흐름의 한 문장에 `Tidying the wiki…`, 끝나면 한 줄 `12-27 10:42 · <명령이 말한 마지막 줄>`. 됐는지 못 했는지 풀어 읽지 않는다.
- 묶음을 쓰지 못하면 `Could not write a closed task's decisions to the wiki: <까닭>` 이 한 문장에 붙고 흐름은 그대로 간다.

### 감사 (v1.70.0)

**감사 모델(`auditor`)이 있는 흐름은 사람의 결정이 생길 때마다 기록을 읽혀 고친 정의를 프리셋 `<흐름 이름>-audit` 으로 다시 쓴다.
흐름 자신은 바뀌지 않는다.** 쓰려면 새 흐름의 시작 화면에서 그 프리셋을 고른다.

- 사람의 결정: 장부에 `human` 으로 남는 것 전부 — Accept, Drop, 되돌리기와 보내기, Pick, Add a note. 바깥의 검토자가 `/api/` 로 한
  되돌리기와 의견도 같다(장부가 가르지 않는다).
- 때: 마지막 감사가 시작한 뒤에 사람의 결정이 있으면 밀린 것이다. 도는 동안 생긴 결정은 몇이든 그다음 감사 한 번이 읽는다.
- 방 하나처럼 그 서버의 자리 하나(`at_once`)를 쓴다. 자리가 찼으면 감사가 기다리고, 도는 동안 방은 남은 자리만큼만 깨운다 — 적지 않은
  서버면 감사와 방이 번갈아 쓴다. 밀렸고 자리가 있으면 방보다 먼저다. 다른 서버의 방은 그대로 간다. 답을 기다리는 방이 있으면 새 감사를 시작하지 않는다.
- 묻는 법: 아래 "옆 실행" 한 번 — 30 턴, 600 초.
- 읽을 것: `flow.json`(`auditor` 를 뺀 정의), `summary.md`(전체 기록의 수와 사람의 결정들), `cases/<n>.md`(건마다 일의 글과 사건의
  전문), 앞선 감사의 프리셋이 있으면 `previous.json`. 그때 `cases/` 에는 그 프리셋에 반영되지 않은 사건이 있는 건만 있다. 프리셋을
  지웠으면 다음 감사는 전체 기록에서 다시 시작한다(지운 것만으로 돌지는 않는다).
- 답은 그 폴더의 `answer.json` — 프리셋 모양에 보고 글 `audit` 과 바꾼 단계의 `why`. `definition.preset_problem` 을 통과해야 쓰고,
  모델이 적은 `name`·`endpoint`·`model`·`tools_off` 는 버린다. `tools_off` 는 사람이 정하는 것이라 흐름의 같은 이름의 모델 단계의 것을 넣고, 흐름에 없는 이름(더했거나 이름을 바꾼 단계)이면 새 단계의 시작값(`["ask"]`)이다. 통과하지 못하면 프리셋은 그대로다.
- `state/audit.json` `{tried, seen, at, problem}`: `tried` 는 마지막 감사가 시작할 때의 마지막 사건 번호, `seen` 은 프리셋에 반영된 데까지,
  `problem` 은 통과하지 못한 까닭. 통과하지 못한 감사는 `tried` 만 올린다 — 같은 기록으로 다시 하지 않고, 그 건들은 다음 결정 뒤의
  감사가 읽는다. 인스턴스가 다시 떠도 여기서 잇는다. Stop 이나 인스턴스의 끝으로 멈춘 감사는 아무것도 적지 않아 Start 뒤에 다시 한다.
  인스턴스가 끝나기 시작한 뒤에는 새 감사가 뜨지 않는다.
- 화면: 도는 동안 흐름의 한 문장에 `Auditing…`, 끝나면 한 줄 `Audit: preset <이름>-audit updated 12-26 14:03.` 또는
  `The last audit gave no flow definition: <까닭>.`

### 목표 (v1.80.0)

**목표(`goal`)가 있고 Start 상태인 흐름은 열린 건이 없으면 목표의 모델이 다음 일을 만든다.** 건이 하나도 없을 때도 같다 — 목표만 적고 Start 하면 돈다. 목표가 끝나면 흐름이 스스로 멈춘다(Stopped).
목표가 없는 흐름은 전과 같다.

- 시작하는 자리: 목표가 만든 건 가운데 결과를 남기고 닫힌 가장 최근 것의 결과 브랜치다. 없으면 목표의 폴더의 지금 모습이다. Drop 한 건, 커밋이 없거나 결과 브랜치를
  지운 건은 결과가 없어 그 앞의 것을 본다. 지금의 목표와 같은 폴더에서 시작한 건만 본다. 사람이 넣은 건의 결과는 보지 않는다. 폴더가 없는 목표의 일은 언제나 빈 방에서 시작한다.
- **폴더는 흐름이 가진 git 사본 하나로 쓴다**(v1.81.0, `flow/copies.py`). 자리는 `<흐름>/repos/<폴더 이름>-<경로의 해시 8자>`, 원본 경로마다 하나이고 흐름을 지우면 함께 없어진다.
  일이 원본에서 시작할 때마다 원본의 지금 모습을 사본에 가져오고, 앞 일의 결과에서 시작할 때는 원본을 다시 보지 않는다. 원본에는 아무것도 적지 않는다.
  - 원본이 git 저장소(맨 위의 `.git` 이 폴더)면 지금 checkout 한 브랜치의 커밋한 것만 온다. 커밋하지 않은 것은 오지 않는다. 저장소는 그 컴퓨터의 git 설정대로 읽는다.
  - 그 밖의 폴더면 그 안의 파일 전부로 브랜치 `main` 에 커밋 하나를 만든다(`.git` 과 맨 위의 `.agent-cli` 는 뺀다. 안쪽 저장소의 파일도 들어간다). 파일이 그대로면 앞 커밋을 쓴다.
    이 커밋은 사람의 git 설정과 상관없이 `Agent Board` 의 이름으로 생긴다.
  - 사본에는 `.git` 만 있다 — 방은 아래 "저장소를 함께 쓰는 건" 과 똑같이 worktree 와 자기 브랜치로 일한다. 원격이 없어 방의 `git push` 는 원본에 닿지 않는다.
  - 사본은 옆 이름(`.part`)에 만들어 다 된 뒤에 바꿔 넣는다. git 명령 하나의 상한은 600 초. Stop 은 도는 git 을 끝내고 만들던 것을 지운다.
  - 못 가져오면 다음 일이 없다: `Goal: no next task — could not copy /my/project: <까닭>. Press Start to ask again.`
- 결과를 원본에 합치는 것은 사람이다. 받아들인 건의 화면이 명령을 보인다 — 원본이 git 저장소면 거기서 `git fetch <사본> <결과 브랜치>` 와 `git merge FETCH_HEAD`, 아니면 파일을 새 폴더에
  푸는 `git clone -b <결과 브랜치> <사본> result`. 건 화면의 첫 줄은 `Repository: <사본> · the flow's copy of /my/project · started from main (a3f9c21)` 이다.
- 묻는 법: 아래 "옆 실행" 한 번 — 30 턴, 600 초. 읽을 것은 `goal.md`(목표의 글), `tasks.md`(모든 건의 제목과 어떻게 닫혔는가), `cases/<n>.md`
  (가장 최근 세 건의 전문), `summary.md`(전체 기록의 수)이고, 폴더가 있으면 `files.txt`(파일마다 경로와 크기 한 줄)다. 질의는 시작하는 자리의 폴더와
  wiki 폴더를 경로로 말한다. 시작할 커밋의 파일은 보드가 임시 폴더에 풀고(120 초까지) 끝나면 지운다.
- 답은 `answer.json` — `{"task", "why"}`(다음 일)이거나 `{"done": true, "why"}`(목표에 닿았거나, 더 할 일이 없다)다.
- 때: 닫힌 건의 뒤처리(방과 빈 브랜치, wiki 커밋)와 도는 wiki 정리가 끝난 뒤다. 방 하나처럼 그 서버의 자리 하나(`at_once`)를 쓴다. 묻는 동안 사람이 일을 넣었으면 그 답은 버리고, 그 건이 닫힌 뒤
  새 기록으로 다시 묻는다.
- 끝나는 때는 셋이다: 답이 `done` 이다, 이번 Start 뒤로 `tasks` 건을 만들었다, 다음 일을 얻지 못했다(답의 모양이 틀렸거나, 답이 없거나, 폴더를 쓸 수 없다 — 같은 기록으로
  다시 묻지 않는다). 끝났고, 열린 건이 없고, 정리와 감사가 돌지도 밀려 있지도 않으면 바퀴가 배차를 끈다 — 사람의 Stop 과 같은 스위치다. 그사이 사람이 넣은 건은
  마저 돈다. Start 가 센 것과 까닭을 지우고 다시 묻는다. 사람의 Stop 은 도는 물음도 끝내고, 그 물음은 아무것도 적지 않는다.
- 멈춘 흐름에 사람이 넣은 일은 Start 를 눌러야 돈다. 그 일이 닫히면 목표가 다시 묻는다.
- `state/goal.json` `{from, done, problem}`: `from` 은 Start 때까지 목표가 만든 건의 수(이번에 만든 수는 장부에서 센다), `done`·`problem` 은 끝난 까닭.
- 화면: 흐름 화면 맨 위의 한 줄이자 `/api/state` 의 `goal` — `Goal: copying the folder…`, `Goal: writing the next task…`, `Goal: 3 of 10 tasks made since Start.`, `Goal reached: <까닭>`,
  `Goal: 10 tasks made. Press Start to go on.`, `Goal: no next task — <까닭>. Press Start to ask again.` 멈춘 뒤에도 보이고 Start 가 지운다.
  그 아래에 목표의 글이 접혀 있다(`/api/state` 의 `goal_text`) — 처음 세 줄까지, `Show all` 을 누르면 전부. 도는 중에도 있다.
  목표가 만든 건은 흐름 화면의 건 옆에 칩 `AI`(`/api/state` 의 건마다 `ai`), 건 화면의 Task 위에 `Written by AI. <까닭>` 이 있다. 방이 읽는 `flow show` 에는 없다.

### 옆 실행

**보드는 모델과 직접 말하지 않는다. 물을 것이 있으면 새 임시 폴더에서 `agent-cli run` 을 한 번 돌리고 그 답의 글을 읽는다**
(`side_run.run`). 쓰는 곳은 감사, 목표, "프롬프트 자동 작성" 셋이다. wiki 정리(`side_run.tidy`)와 커밋(`side_run.commit`, 30 초까지)도 같은 길로 `agent-cli wiki tidy`·`wiki commit` 을 돌리고, 그 마지막 줄을
그대로 보인다.

```
agent-cli run --endpoint E --model M --thinking on|off --max-turns N --no-record-turns --no-auditor --wiki "" --tools-off <남길 것 밖의 도구 전부> --no-auto-approve "<질의>"
```

- 모델의 폴더는 `<tmp>/work` 이고 읽을 것만 들어 있다. 런의 출력은 그 밖(`<tmp>/run.log`)에 쓴다. `stdin` 은 닫는다.
- 답은 언제나 모델이 그 폴더에 쓴 파일이다 — 감사와 목표는 `answer.json`, 프롬프트 자동 작성은 `prompt.md`. 런의 끝내는 말은 읽지 않는다.
- 켜 두는 도구는 그 일에 쓰는 것뿐이다 — 감사와 목표는 `read_file`·`write_file`·`edit_file`, 프롬프트 자동 작성은 `write_file`. 끌 이름은 agent-cli 의 표
  (`agent-cli knobs --json` 의 `tools_off`)에서 그것을 뺀 나머지라, agent-cli 에 도구가 늘어도 꺼진다. 표를 못 읽으면 런을 띄우지 않는다.
- 감사자(`--no-auditor`)와 wiki(`--wiki ""`)도 보드의 환경이 켜 두었어도 끈다.
- 자동 승인은 보드의 환경이 켜 두었어도 끈다 — 확인이 필요한 일은 물을 사람이 없어 거절된다.
- 시간을 넘기거나 멈추라고 하면 끝내라고 하고, 10 초 안에 끝나지 않으면 강제로 끝낸다. 그 답은 쓰지 않는다.
- 어떻게 끝나든 프로세스와 폴더가 남지 않는다. 보드나 흐름 인스턴스가 끝날 때도 같다(강제로 죽인 것은 빼고).
- 정리는 자기 말로 끝난다: 못 띄웠으면 `Could not tidy <이름>: agent-cli could not start: ….`, 1800 초를 넘기면 `The tidy of <이름> was stopped after 30 minutes. …`.
- 답이 없으면 까닭 하나: `agent-cli did not list its tools (it must be installed, 10.198.1 or newer)`, `agent-cli could not start: …`, `it did not finish in N seconds`,
  `there is no answer (agent-cli exit N: <출력의 마지막 줄>)`. 부르는 쪽이 자기 문장에 이어 붙인다.

## 화면

- **보드 목록**: 흐름 줄(이름·Running/Stopped·`N need you`·Start/Stop, 아래에 단계 이름을 `→` 로 이은 줄, 바퀴의 한
  문장·`N open`, 접힌 흐름의 방). `+ New flow` 는 초안 화면으로 간다(방을 만들지 않는다). 초안이 있으면 점선 줄 하나
  (이름 또는 `(unnamed flow)`, `Draft`, 검사의 한 문장, `Open`, `Discard`).
- **흐름 화면** `/f/<이름>/`: 이름·Running/Stopped·Start/Stop·`Modify`(멈춰 있을 때만 — 돌고 있으면 눌리지 않고
  `Stop the flow to modify it.`)·`N open · N need you`, 바퀴의 한 문장(Stopped 에서는 감춘다 —
  멈춤 메모가 붙으면 보인다), `New task`·`Files from`(`Nothing — rooms start empty`, 보드의 보통 글들, `A folder on this computer…` — 고르면 그 아래 줄이 파일 수와 크기, 무엇이 복사되는지를 말한다. 못 쓰는 폴더면 그 까닭이고 `Add task` 가 꺼진다. git 저장소면 `Copy it for every room` / `Rooms share it — each on its own branch`)·`Add task`(= `flow new`), 단계마다 열과 `done` 열, `Steps and prompts`(접힘 —
  공용 폴더 경로, 그림, 단계마다 이름·모델·갈 곳·프롬프트, 모델이 여럿이면 줄마다 서버·모델·관점, 읽기만), `Delete flow…`(이름을 다시 적는다).
  모델이 여럿인 단계의 건 밑에는 참가자마다 지금 무엇을 하는지 한 줄 — `A sent · B working · C waiting for omlx`(`waiting for` = 그 서버의 자리가 찼다).
  투표면 앞에 바퀴가 붙는다 — `round 2 of 10 · voting · A voted · B working · C waiting`. 사람을 기다리는 건에는 칩이 붙는다 —
  사람 단계면 `waiting for you`, 결과를 골라야 하면 `waiting for your pick`.
- **건 화면** `/f/<이름>/case/<n>`: `Task`(본문), 결정 칸, `Written so far`(새것이 위 — 의견은 `note at <state>`, 참가자의 글은 `<단계>/<참가자>` 와 지금 정의의 그 관점, 그 밖의
  사건은 `<from> → <to>`). 사람 단계의 차례면 갈 곳마다 `Send to <step>`, 사람이 하는 마지막 단계면 `Accept`, 그리고 `Add a note`·
  `Drop the task` — Accept 말고는 사유(칸 하나)가 필요하다. 사람 차례가 아니어도 `Add a note`·`Drop the task` 는 있다.
  투표 단계를 지난(또는 거기 있는) 건은 맨 위에 투표가 어떻게 되었는지 한 문장이 있다 — `Vote finished in round 3 — Recommended: A (3 of 3).`,
  `Vote ended without agreement after round 4 — you picked B.`(표가 다 나오기 전에 골랐으면 `Vote was ended in round 2 — you picked B.`),
  `No agreement after 4 rounds — waiting for your pick.`, 도는 중이면 `Round 2 of 4 — voting.`(결과를 낼 때는 첫 바퀴 `working`, 그 뒤
  `revising`). 사람 단계의 차례면 이어서 `Waiting for you at <step>.` 투표 단계가 둘 이상이면 문장 앞에 단계 이름. 그리고 `Votes at <step>` — 결과마다 마지막 득표(`B 3 of 3`)와 몰표면 칩 `Recommended`, 바퀴마다 누가
  누구에게 냈는지의 표, 바퀴마다 결과 한 줄(`Round 1: split 2–1 → round 2`·`Round 2: 3 of 3 for A`·`Round 4: split 2–1 → your pick`), 마지막 표의 글(`A said:` 뒤에 쓴 그대로). 몰표 없이 멈췄으면 결정 칸에
  `No unanimous vote after <n> rounds — pick the result that goes on.` 과 참가자마다 `Pick B`(사유 없이).
  의견을 남기면 그 건 화면으로 돌아온다(건이 그 자리에 있다). 의견이 달린 건은 건 화면 머리와 흐름 화면의 건 옆에 칩 `note`.
- **그림**은 `definition.picture` 하나(초안 화면·흐름 화면): 다음 단계는 직선, 앞으로 건너뛰기는 위쪽 곡선, 뒤로는 아래쪽 점선.
  모델이 여럿인 단계는 이름 밑에 `3 models · merge` 또는 `3 models · vote`.

## 바깥의 검토자

흐름 밖의 검토자(다른 에이전트·스크립트)는 **읽기·되돌리기·의견 남기기 셋만** 한다. 승인과 버림은 사람의 버튼으로만 한다.
순서: `GET /api/state` 로 사람 차례인 건을 찾고 → `GET /api/case/<n>` 으로 읽고 → 되돌릴 것이면 `POST /api/case/<n>/send`
(갈 곳과 까닭), 아니면 `POST /api/case/<n>/note` 로 의견을 남긴다. 사람은 칩 `note` 를 보고 읽은 뒤 버튼으로 정한다.
글의 첫 줄은 `Reviewed by AI.` 로 쓰는 것이 관례다(사람이 누가 쓴 글인지 안다).

되돌리기만은 약속이지 벽이 아니다 — 인스턴스의 loopback 포트와 보드의 `/f/<이름>/…` 에는 인증이 없어, 같은 컴퓨터의
프로세스는 폼 길로 승인·버림도 보낼 수 있다. `/api/` 에 그 둘이 없는 것은 검토자의 길을 좁히는 것이다.
흐름 고치기도 `/api/case/…` 에 없다 — 사람의 화면으로만(보드가 받고 `Origin` 이 꼭 있어야 한다).

## 흐름 만들기 — 초안

초안은 **하나**, 파일 하나(`flows/.draft/flow.json`, 흐름과 같은 모양에 초안에만 있는 `writer` — 아래 프롬프트 자동 작성). 초안 화면 `/flows/new` 는 브라우저가 그리고
고칠 때마다 0.4 초 묶어 통째로 저장한다(`PUT /api/draft`). 검사의 한 문장과 그림은 저장의 답으로만 바뀐다 —
검사는 `definition.problem` → 없으면 "같은 이름의 흐름(폴더)이 있다".

- **시작 화면**: 초안이 없을 때만 `Start from` 아래에 `Blank`(모델 단계 하나와 사람 단계 하나)와 프리셋들(아래 "프리셋")이
  선다. 하나를 고르면 초안이 만들어져 저장되고(`PUT /api/draft`) 편집 화면으로 넘어간다. 초안이 이미 있으면 곧바로
  편집 화면이다 — 초안을 프리셋으로 덮어쓰는 길은 없다. 다시 고르려면 편집 화면 맨 아래의 `Discard`: 화면 안에서 한 번
  묻고(`Discard the draft`·`Keep editing`), 버리면 곧바로 시작 화면이다(보드 목록의 `Discard` 와 같은 요청).

- 단계 카드: 번호, 이름, Model|You, ↑ ↓ ✕, `Server · model`(새 방 폼과 같은 출처 — 서버마다 방언이 정해진 모델),
  `Thinking`, `+ Add model`, `Tools off: …` 와 `Edit…`(펼치면 묶음마다 체크박스, 체크 = 켜짐 — 이름과 묶음은 agent-cli 의 노브 표에서 온다. 표에 없으면 눌리지 않고 까닭을 말한다. 새 단계는 `ask` 를 끈 채로 시작한다), 프롬프트, `Sends the task to` 체크. `Name` 바로 아래에 흐름의 `Goal`(글이 비면 정의에 열쇠가 없고 나머지 칸이 잠긴다. 모델, `Thinking`, `Tasks per Start`, `Its tasks start from` — 적으면 보드의 판정(`/api/folder`) 한 줄이 뜬다). 맨 아래에 흐름의 `Wiki`(비우면 없다. 적으면 `Tidy it when a task closes` 가 켜진 채로 열린다)와 `Auditor`(첫 항목 `No auditor` 가 기본 — 고르지 않으면 정의에 열쇠가 없다)와 `Thinking`, `Rooms at once`(`at_once` — 모델 줄과 감사와 목표가 쓰는 서버마다 숫자 하나, 1 이면 정의에 없다). 모델이 둘 이상이면 줄마다 이름(`A`·`B`…)·✕ 와 `Angle`(머지일 때만)이 붙고
  `Ends by: Merge | Vote` 가 보인다. `Vote` 면 `Rounds` 칸과 `Each round runs every model twice.` 더한 줄은 위 줄의 서버·모델·사고를 물려받는다. 마지막 카드에는 `Model|You` 대신 체크 `You close the task` 가 있다. 켜져 있으면(시작값) 그 카드는 `You · last` 로 언제나 끝이고, 끄면 그 카드가 없어져 마지막 모델 단계가 `closes the task` 가 된다. 다시 켜면 `decide` 카드가 끝에 붙는다. 새 단계는 위 단계의
  첫 줄의 서버·모델·사고를 물려받는다(첫 단계는 기본 서버의 기본 모델).
- `Create flow`: 검사가 None 일 때만. 흐름 폴더와 `shared/` 를 만들고 정의(`writer` 를 뺀 것)를 `flow.json` 으로 쓰고 `.draft` 를 지운다.
  흐름은 Stopped 로 생기고 그 흐름 화면으로 간다. Create·Discard·Delete 는 `Origin` 이 꼭 있어야 한다(브라우저만).
- 같은 초안을 두 곳에서 고치면 나중 저장이 이긴다(보드는 한 사람이 쓴다).

### 프롬프트와 목표의 자동 작성

모델 단계의 `Write the prompt from this` 와 `Goal` 의 `Write the goal from this`(칸이 비면 꺼짐): 칸의 글(하고자 하는 일)을 **쓰는 모델**로 한 번 물어
다 쓴 글로 바꿔 칸에 넣는다. 새 흐름 화면과 Modify 화면(v1.81.0)에 같은 것이 있다. 그 모델은 맨 위의 `Prompt writer`(`Server · model` 과 `Thinking`, 기본은 보드의 기본 서버·기본 모델)로
고른다 — 흐름의 정의가 아니다: 새 흐름 화면은 초안의 `writer` 에만 두고(판정이 보지 않고, Create 가 옮기지 않는다), Modify 는 어디에도 저장하지 않아 열 때마다 기본이다.
`Undo` 는 누르기 전의 글로 한 번 되돌린다. 요청은 `POST /api/write-text` 하나이고, 화면이 고치는 중인 정의를 통째로 보낸다 — 보드는 아무것도 저장하지 않는다.

- 묻는 법: 위 "옆 실행" 한 번 — 5 턴, 300 초. 읽을 것은 주지 않는다.
- 답은 모델이 쓴 `prompt.md`(목표면 `goal.md`)다. 없거나 비면 칸은 그대로 두고 한 문장 `The model gave no prompt: <까닭>.`(목표면 `no goal`)
- 목표의 질의는 `flow/write_goal.md` 를 채운 것: 흐름 이름, 모든 단계, 일이 시작하는 곳, wiki 의 이름, 사용자의 글.
- 프롬프트의 질의는 `flow/write_prompt.md` 를 채운 것: 흐름 이름, 모든 단계(이름·누가·갈 곳), 이 단계와 갈 곳, `rules`, 사용자의 글,
  방의 명령의 정확한 모양(`flow show` 는 인자 없음, FILE 은 방이 `tmp/` 아래에 쓴 글 파일), 공용 폴더. 갈 곳이 여럿이면
  곳마다 "언제 그곳으로" 의 기준을 요구하고, 사용자의 글은 예시가 아니라 지시로 옮기게 하며, 지어낸 자리표시자·명령을 금한다.
  답은 프롬프트 글만.

## 프리셋

**프리셋은 초안의 시작값이다. 고르면 초안에 복사되고, 그 뒤로 프리셋과 흐름은 아무 관계가 없다.**

- 모양: `flow.json` 과 같되 `name`·`auditor`·`at_once`·`wiki`·`tidy`·`goal` 이 없고 `models` 의 줄마다 `endpoint`·`model` 이 없다(컴퓨터마다 다르다). `description` 한 줄과
  감사가 쓴 `audit`·단계의 `why`(시작 화면의 `Audit report` 를 펴면 보인다)는 고르는 화면에만 쓰이고 초안으로 옮기지 않는다. **파일 이름(확장자 뺀 것)이 프리셋의 이름**이고 흐름 이름의 시작값이다.
  변수·치환은 없다.
- 폴더 둘: 딸려 오는 것 `agent_board/flow/presets/`(`sw-improve`, 그리고 git 저장소 하나의 wiki 를 쌓고 고치는 `wiki-builder` — 모델이 건을 닫는다. 프리셋은 `wiki` 를 담지 않으므로 고른 뒤 `Wiki` 칸에 이름을 적는다), 사용자의 것 `flows/.presets/`(`Save as preset` 과 감사가 쓴다). 같은 이름이면
  사용자의 것만 보이고, 그것을 지우면 딸려 온 것이 다시 보인다.
- 판정: 이름을 파일 이름으로, 모델 줄마다 서버·모델을 자리 채움 값으로 넣은 뒤 `definition.problem` 그대로. 문제가 있으면
  시작 화면의 그 줄이 흐리고 그 문장이 붙고 `Start` 가 꺼진다.
- 고르면: `name` = 프리셋 이름, 모델 줄마다 보드의 기본 서버·기본 모델(빈 초안의 첫 단계와 같은 규칙), `thinking`·`angle`·`ends`·`rounds`·
  `tools_off`·`prompt`·`to`·`rules` 는 프리셋 그대로, `Prompt writer` 는 기본값. 같은 이름의 흐름이 이미 있으면 검사 줄이 말한다.
- **Save as preset**: 흐름 화면의 `Steps and prompts` 안 버튼 — 보드가 받는다(`POST /f/<이름>/save-preset`). 흐름의
  `flow.json` 에서 `name`·`auditor`·`at_once`·`wiki`·`tidy`·`goal` 과 모델 줄의 `endpoint`·`model` 을 뺀 것을 `flows/.presets/<흐름 이름>.json` 으로 쓴다. 같은
  이름의 내 프리셋이 있으면 버튼 글이 `Replace preset <이름>` 이고 덮어쓴다. 끝나면 그 흐름 화면으로 돌아온다.
- 시작 화면의 내 프리셋 줄(`· yours`)에 `Delete` — 파일을 `flows/.trash/<이름>-<날짜시각>.json` 으로 옮긴다(흐름의 Delete 와
  같은 규칙, `DELETE /api/presets/<이름>`). 딸려 온 프리셋은 지우지 못한다.
- 목록 `GET /api/presets` `[{name, yours, description, audit, why, steps, problem, flow}]`(이름 순). 저장·삭제는 브라우저의 요청만
  받는다(`Origin` 필수 — Create·Discard 와 같은 규칙).

## 흐름 고치기

**흐름은 멈춰 있을 때만 고칠 수 있고, 저장은 그 흐름의 모든 방을 새 정의에 맞춘다.**

- 고칠 수 있는 것: 모델 단계의 모델 줄(서버·모델·사고·관점, 더하고 빼기)과 끝내는 법(`ends`·`rounds`), 꺼 두는 도구(`tools_off`), 프롬프트, 흐름의 `rules`·`auditor`·`at_once`·`wiki`·`tidy`·`goal`. 단계의 수·순서·이름·누가·갈 곳과 흐름의 이름은
  바꿀 수 없다 — 구조를 바꾸려면 새 흐름을 만든다(`Save as preset` 으로 옮길 수 있다). 고치는 것은 흐름 자신의
  `flow.json` 이고 초안은 읽지도 쓰지도 않는다.
- 줄을 더하고 빼는 것은 그 단계에 건이 없을 때만이다(`Step 1 (analyze): task #3 is at this step. Add or remove models when
  it has moved on.`) — 이름이 자리 순서라, 가운데 줄을 빼면 이미 보낸 글의 주인이 바뀌고, 남은 참가자가 모두 보낸 뒤라면
  건을 옮길 글이 더 오지 않는다. 앞선 방문에서 생긴 뺀 자리의 방은 Start 뒤의 바퀴가 지운다.
  끝내는 법도 같다(`… Change how it ends when it has moved on.`) — 이미 낸 결과와 표는 그 끝내는 법으로 읽힌다.
- 화면 `/f/<이름>/modify`(보드가 그린다 — 서버·모델 목록과 저장이 보드의 것이다): 단계마다 이름·갈 곳(읽기만), 모델 단계는
  `Server · model`·`Thinking`·`Tools off`(새 흐름 화면과 같은 조각)·프롬프트, 사람 단계는 `Nothing to change.`, 맨 위 `Goal`, 맨 아래 `Rules`, `Wiki`, `Auditor`, `Rooms at once`.
  `Review changes` 는 화면 안에 확인을 띄운다 — 단계마다 바뀌는 것(`server a → b`·`model a → b`·`thinking off → on`·
  `ends by merge → vote`·`rounds 10 → 4`·`prompt edited`·`tools off ask → ask, edit_file`, `rules edited`, `auditor none → omlx · Qwen4 (thinking on)`, `rooms at once on omlx 1 → 2`, `wiki none → agent-cli`, `tidy when a task closes on → off`, `goal added (omlx · Qwen4 (thinking off), 10 per Start, starts from an empty room)`·`goal removed`·`goal text edited`, 모델이 여럿이면 앞에 참가자 — `B server a → b`·`B angle edited`·`model B added`·`model B
  removed`)과 다시 뜰 방(`#<건> <단계>`, 모델이 여럿이면 끝에 참가자). 확인은 아무것도 쓰지 않는다(`POST /api/flows/<이름>/preview`
  → `{problem, restart}`). `Save` 뒤에는 멈춘 흐름 화면으로 돌아와 `Saved. N room(s) will restart with the new settings.
  Press Start to go on.` 을 보인다 — 저장이 흐름을 다시 돌리지 않는다. 거절은 한 문장이고 적던 것은 칸에 남는다.
- 저장(`POST /f/<이름>/modify`, 사람만 — `Origin` 필수): 받을 때 다시 판정한다 — 돌고 있으면(`state/started`)
  `The flow is running. Stop it to save these changes.`, 구조가 다르면 그 한 문장, 그다음 `definition.problem`, 건이 있는 단계의 모델 수와 끝내는 법, 모델 줄과 `auditor`·`goal` 의
  서버·모델이 있나, 꺼 둔 도구가 agent-cli 의 표에 있나(`mcp__…` 는 받는다)(방을 만들 때의 판정). 하나라도 걸리면 409 이고 아무것도 쓰지 않는다. 쓰는 것은 지금의 정의에 고칠 칸만
  옮긴 것이고(그 밖의 열쇠는 그대로), 옆에 쓰고 바꿔 넣는다.
- 맞추기: 그 흐름의 방(글의 `flow.name`)마다 같은 두 가지를 한다 — 옛 정의와 새 정의를 견주지 않는다.
  ① 방 폴더의 `STEP.md` 를 그 건의 그 참가자의 지금 글(`flow step-text`)로 다시 쓴다(엔진은 깨울 때마다 `Read STEP.md` 라고 보낸다).
  ② 글에 저장된 서버·모델·사고·꺼 둔 도구·wiki 가 새 정의의 값과 다르면 방을 내린 **뒤** 저장값을 바꾼다(노브는 `model`·`thinking`·`tools_off`·`wiki` 만,
  나머지는 그대로). 떠 있는 방이 보고한 노브는 보드가 거울처럼 저장값에 덮어쓰므로 순서가 중요하다. 다시 띄우는 것은
  엔진이다 — Start 뒤 내려가 있는 방을 평소대로 띄우고, 방은 앞선 대화를 가진 채 새 `STEP.md` 를 읽는다.
  꺼 둔 도구는 순서를 보지 않고, 글에 `tools_off` 가 없으면 모두 켜진 방으로 본다. 바꾼 것이 없으면 화면이 저장까지 가지 않는다.
- `GET /api/flows/<이름>` → `{flow, running}`(고치기 화면이 읽는다).

## 옛 흐름 옮기기 (v1.64.0 이하 → v1.65.0)

새 판의 보드에서 옛 흐름은 목록에 남고 `Step 1 (<단계>) needs at least one model.` 을 보인다. 돌지 않고, 화면도 열리지
않는다. 장부·공용 폴더·방은 그대로다. 둘 중 하나:

- **다시 만든다** — `POST /f/<이름>/delete` 는 옛 흐름에도 된다(폴더는 `flows/.trash/` 로, 방은 지워진다). 화면이 열리지
  않으므로 올리기 전에 옛 판의 흐름 화면에서 `Delete flow…` 하는 편이 쉽다.
- **정의를 고쳐 이어 쓴다** — `flows/<이름>/flow.json` 의 모델 단계마다 `endpoint`·`model`·`thinking` 세 칸을
  `"models": [{"endpoint": …, "model": …, "thinking": …}]` 하나로 옮긴다. 올리기 전부터 돌던 흐름 인스턴스는 옛 코드를 쥐고 있으니
  끝낸다(`serve.json` 의 `pid` 에 SIGTERM) — 보드가 새로 띄운다. 건과 글은 이어진다. 소속에 참가자가 없는 옛 방은 Start 뒤의
  바퀴가 지우고 새 방을 만든다(대화는 이어지지 않는다).

내 프리셋(`flows/.presets/*.json`)은 모델 단계의 `thinking` 을 `"models": [{"thinking": …}]` 로 옮긴다. 옛 초안은 열리고, 모델
단계마다 `+ Add model` 을 누르면 된다.

## 흐름 지우기

흐름 화면의 `Delete flow…` → 이름을 다시 적는다 → 보드(`POST /f/<이름>/delete`, 사람만)가 Stop(일하던 방까지) →
인스턴스 종료 → 그 흐름의 방(글의 `flow.name`) 지움 → wiki 의 메모: 닫힌 건의 것은 결정과 함께 다음 정리로 넘기고 열린 건의 것은 버림 → 폴더를 `flows/.trash/<이름>-<날짜시각>/` 로. 장부·공용 폴더가
그 안에 남아 되옮기면 돌아온다. wiki 는 남는다.

## 알림 (고치지 않는다)

- 닿을 수 없는 단계, 끝없이 도는 길은 검사하지 않는다. 사람 단계가 없는 흐름이 되돌리기를 되풀이하면 끊는 것은 사람의 `Drop the task` 와 Stop 이다. 건을 한꺼번에 많이 넣으면 방도 그만큼 뜬다(일은 하나씩).
- 감사: Modify 로 고친 흐름의 옛 기록은 옛 정의가 낳은 것이다.
  첫 감사는 기록 전부를 읽는다(상한 없음). `<이름>-audit` 으로 만든 흐름을 감사하면 `<이름>-audit-audit` 이 된다. 감사 모델이 파일 도구로
  임시 폴더 밖에 닿는 것은 막지 않는다 — 격리가 아니다.
- 목표: 보드를 다시 띄우면 Start 상태인 목표는 이어서 일을 만든다. 모델이 닫는 흐름에서는 "못 했다" 는 보고로 닫힌 일도 결과다.
  git 저장소가 아닌 폴더의 파일은 전부 사본의 커밋에 들어간다 — `.gitignore` 에 적힌 것도, 키가 든 파일도. 사본은 흐름을 지워도 `.trash` 에 남는다.
- wiki: 커밋은 그때 wiki 에 있는 바뀐 문서를 모두 담는다 — 같은 wiki 를 쓰는 다른 방이 쓰던 것도 그 건의 이름으로 담길 수 있다.
- wiki: 정리 모델이 방의 모델과 다르고 같은 서버를 쓰면 그 서버에 모델 둘이 올라갈 수 있다(`at_once` 는 요청의 수를 센다). 보드의 `Tidy now` 는 흐름의 차례를
  기다리지 않는다. 한 wiki 의 정리가 겹치면 뒤의 것이 거절되고, 그 메모는 다음 정리까지 기다린다. 늘 실패하는 메모 하나는 뒤의 메모를 막는다 — 결과의 한 줄이
  그 파일을 말한다.
- 방의 폴더는 따로다 — 건을 넘어 남길 것은 공용 폴더에, 그 밖에 넘길 것은 `flow send` 의 글에 적는다.
