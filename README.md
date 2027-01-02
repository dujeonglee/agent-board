# agent-board

[agent-cli](https://github.com/dujeonglee/agent-cli) 방들의 게시판이다.
글 하나가 방 하나다 — agent-cli 세션 하나, 워크스페이스 하나, 주제 하나.
글을 열면 그 방의 agent-cli 웹 화면으로 들어간다.
방은 열 때 뜨고, 아무도 보지 않으면 스스로 꺼진다.
다시 열면 대화를 이어서 뜬다.

![글 목록](docs/images/board-list.png)

카드 하나가 글 하나다.
카드에는 상태(`Idle`·`Responding`·`Off` …), 👁 접속자 수, 칩이 붙는다.
위 그림에서 첫 글은 대기 중, 둘째 글은 응답 중이고 열린 항목 칩(📋 1)이 있다. 셋째 글은 꺼져 있다.

## 요구사항

- Python 3.10 이상
- PATH 에 `agent-cli` ≥ 10.197.0 (노브 `tools_off` — 그보다 낮으면 흐름의 방이 만들어지지 않는다. wiki, 흐름의 감사, `Write the prompt from this`·`Write the goal from this` 를 쓰려면 ≥ 10.198.1, 흐름이 쓴 wiki 의 이력을 남기려면 ≥ 10.199.0, Wiki 화면의 점검을 보려면 ≥ 10.200.0. 10.144.0 미만이면 어느 방도 뜨지 않는다.
  버전별 기능은 [REFERENCE](docs/REFERENCE.md#agent-cli-버전별-기능))
- agent-cli 에 모델 서버가 하나 이상 저장돼 있고(`agent-cli setup` 또는 보드의 ⚙ admin), 그 서버의 모델 중
  dialect 가 정해진 것이 하나 이상. 서버별 설정은 agent-cli 와 함께 올린다
  ([REFERENCE](docs/REFERENCE.md#agent-cli-버전별-기능))

## 설치 · 실행

```bash
pip install "git+ssh://git@github.com/dujeonglee/agent-board.git"
agent-board          # → http://localhost:51966
```

글과 워크스페이스는 실행한 디렉터리의 `./data` 아래에 쌓인다.
포트와 데이터 자리는 환경변수로 바꾼다.

```bash
AGENT_BOARD_PORT=8080 AGENT_BOARD_HOME=~/agent-board-data agent-board
```

보드는 기본으로 `127.0.0.1` 에만 열린다.
다른 기기에서 쓰려면 [DEPLOY.md](docs/DEPLOY.md) 를 본다.
환경변수 전부는 [REFERENCE](docs/REFERENCE.md#환경변수) 에 있다.

## 사용

### 1. 글 만들기

![새 글](docs/images/board-new-post.png)

1. 주제를 적는다.
2. 모델을 고른다. dialect 가 정해진 모델만 목록에 나온다.
3. `⚙ Advanced` 는 선택이다. 사고·문법·샘플링·에이전트 상한·자동 승인 같은 노브가 펼쳐진다.
   비워 두면 agent-cli 기본값을 쓴다.
4. `+ New post` 를 누른다. 빈 워크스페이스가 함께 만들어진다.

노브는 만들 때 한 번만 준다. 그 뒤에는 방 안의 칩에서 바꾼다.

### 2. 방 열기

![방](docs/images/board-room.png)

`Open` 을 누르면 새 탭에 그 방의 agent-cli 웹 화면이 열린다.
헤더의 `Open rooms in this page` 를 켜면 지금 탭에서 연다. 흐름은 늘 지금 탭에서 열린다.
방 안에서 하는 일은 [agent-cli README](https://github.com/dujeonglee/agent-cli#readme) 를 본다.

### 3. 카드 읽기

| 표시 | 뜻 |
|---|---|
| `Responding` | main 이 일하는 중(모델 호출·도구) |
| `Checking result` | 방금 끝난 런의 결과를 확인하는 중 |
| `Agents working` | 방의 에이전트가 일하는 중 (main 은 비어 있거나 기다리는 중) |
| `Waiting` | main 이 제자리에서 기다리는 중(작업·에이전트의 회신 등) — 일하는 에이전트는 없다 |
| `Idle` | 방이 떠 있고 기다리는 중 |
| `Off` | 방이 꺼져 있다. `Open` 하면 뜬다 |
| `❗ Needs your reply` | 방이 사람의 답을 기다린다 |
| `👁 N` | 지금 방을 보고 있는 사람 수 |
| `🤖 모델` | 방이 쓰는 모델 |
| `🤖 N/M · ⏸ K` | 방의 에이전트 — 일하는 수 / 전체, 기다리는 수(있을 때만) |
| `⏰ N` | 방의 예약 수. 누르면 방이 열린다 |
| `📋 N` | 모델이 아직 처리하지 않은 열린 항목 수 |
| `🧵 N` | 방에서 돌고 있는 백그라운드 작업 수 |

배지와 칩 전부는 [REFERENCE](docs/REFERENCE.md#카드와-상태) 에 있다.

### 4. 관리

- `🔄` — 떠 있는 방을 다시 띄운다. 대화는 이어진다. 새로 깐 agent-cli 를 반영할 때 쓴다.
- `Keep` — 보는 사람이 없어도 방을 끄지 않는다.
- `📋 Clone` — 파일과 대화를 골라 새 글로 복사한다. 다른 모델로 이어갈 때도 쓴다.
- `🗑` — 글, 방, 워크스페이스를 지운다. 되돌릴 수 없다.
- 헤더의 `⚙` — admin 페이지. agent-cli 의 모델 서버들(`config.json`)과 서버별 모델 표(`models.json`)를 고친다.
  서버가 없으면 이 화면에서 첫 서버를 추가한다.

### 5. 흐름: 버그 신고를 넣으면 리뷰된 수정이 돌아온다 (실험 기능)

흐름은 일을 단계로 나눠 방에서 방으로 넘긴다. 단계는 프롬프트 하나와 보낼 곳이 전부다.
아래는 `reproduce → fix → review → decide` 네 단계로 만든 `bugfix` 흐름이다.

**만들기.** 보드의 `+ New flow` 에서 단계마다 할 일을 한두 줄로 적고 보낼 곳을 고른다.
`review` 는 `fix` 와 `decide` 를 둘 다 골랐다. 어디로 보낼지는 그 단계의 모델이 정한다.

![새 흐름](docs/images/flow-new.png)

`Write the prompt from this` 를 누르면 `Prompt writer` 모델이 그 한두 줄을 프롬프트로 바꾼다. 보낼 곳마다
기준이 들어간다. 고쳐 써도 된다.

![자동으로 쓴 프롬프트](docs/images/flow-step-written.png)

**돌리기.** `Create flow` 뒤, 프로젝트를 흐름의 공용 폴더(`flows/bugfix/shared/`)에 두고 `New task` 에
버그를 적은 다음 `Start` 를 누른다. 단계마다 방이 하나씩 생겨 차례로 일한다. 한 단계에 모델을 여럿 두면
(`+ Add model`) 저마다 다른 관점으로 보고, 모두 보낸 글이 함께 다음 단계로 간다.

![도는 흐름](docs/images/flow-running.png)

**결정하기.** 건이 마지막 단계에 오면 `need you` 에 뜬다. 각 단계가 남긴 글을 읽고 `Accept` 하거나
까닭을 적어 돌려보낸다. 이 예에서는 로컬 35B 모델이 실패하는 테스트를 쓰고, 고치고, 전체 테스트를 돌려 본 뒤
82초 만에 사람에게 넘겼다. 마지막 카드의 `You close the task` 를 끄면 사람 없이 마지막 모델이 건을 닫는다.

![건 화면](docs/images/flow-case.png)

단계는 자유롭게 정한다. 질문으로 요구사항을 받는 첫 단계, 조건에 따라 건너뛰는 단계도 된다.
일을 이 컴퓨터의 폴더에서 시작하면(`Files from`) 방마다 흐름이 가진 git 사본의 자기 브랜치에서 일한다. 원래 폴더는 그대로 있고,
결과를 가져오는 명령은 건 화면이 보여 준다.
자세한 것은 [docs/FLOW.md](docs/FLOW.md) 에 있다.

## 더 보기

- [docs/REFERENCE.md](docs/REFERENCE.md) — 상태·칩·복제·예약·admin·탭과 스트림·환경변수·로그
- [docs/DEPLOY.md](docs/DEPLOY.md) — LAN·인증·TLS 로 내놓기 (caddy)
- [docs/FLOW.md](docs/FLOW.md) — 흐름 (실험 기능): 단계마다 프롬프트 하나와 보낼 곳, 초안 화면 `/flows/new`, 흐름 화면 `/f/<이름>/`
- [docs/DESIGN.md](docs/DESIGN.md) — 모듈·API·DB·라이프사이클 설계
- [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) — 요구사항
- [CHANGELOG.md](CHANGELOG.md) — 변경 기록
- [agent-cli](https://github.com/dujeonglee/agent-cli)

## 개발

```bash
pip install -e ".[dev]"
pytest
ruff check agent_board/ tests/ && ruff format --check agent_board/ tests/
AGENT_BOARD_BROWSER_TESTS=1 pytest tests/browser/   # 실브라우저 테스트 (playwright + chromium)
```
