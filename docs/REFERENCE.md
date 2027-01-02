# agent-board 레퍼런스

[README](../README.md) 의 설치·사용 예시 밖의 상세. 배포(LAN·인증·TLS)는 [DEPLOY.md](DEPLOY.md),
모듈·API·DB 설계는 [DESIGN.md](DESIGN.md).

- [카드와 상태](#카드와-상태)
- [새 글과 노브](#새-글과-노브)
- [방 열기·재실행·유지·삭제](#방-열기재실행유지삭제)
- [복제](#복제)
- [예약](#예약)
- [wiki](#wiki)
- [admin](#admin)
- [탭과 스트림](#탭과-스트림)
- [환경변수](#환경변수)
- [로그](#로그)
- [agent-cli 버전별 기능](#agent-cli-버전별-기능)

> **⚠ v1.48.0 — agent-cli v10.144.0 과 함께 올려야 합니다.** 모델 서버 설정이 서버 여러 개를 이름으로
> 저장하는 모양(`config.json` 의 `endpoints`, `models.json` 의 서버별 칸)이 됐습니다. 옛 모양 파일은 agent-cli
> 처럼 **읽지 않습니다** — admin 이 곧 셋업 화면이 되고, 첫 서버를 저장할 때 옛 파일은
> `config.json.v1`·`models.json.v1`(있으면 `.v1-2` …)로 이름만 바뀌어 남습니다. 옛 보드의 admin 은 새 모양을
> 읽지 못하고, 새 보드는 낮은 agent-cli 에 admin 맨 위 안내를 띄웁니다([admin](#admin)).

agent-cli 는 **외부 CLI 로만 호출**하며 수정하지 않는다.

## 카드와 상태

- 인스턴스는 **온디맨드로 떴다가 idle 시 스스로 종료**(agent-cli `--idle-timeout`),
  다음 접속에 `--resume` 으로 재기동. 보드를 재시작해도 살아있는 인스턴스에 재attach.
- 게시글마다 **상태 표시**: 🔵 Responding(main 이 일하는 중 — 모델 호출·도구) / 🟠 Checking result(main 유휴,
  세션 감사 런 진행 — agent-cli ≥ 10.42.0) / 🟣 Agents working(main 유휴 또는 제자리 대기,
  상주 에이전트 가동 — agent-cli ≥ 7.10.0) / 🔵 Waiting(main 이 제자리 대기 — 깜박이지 않는 점, 일하는
  에이전트 없음 — agent-cli ≥ 10.165.0, v1.49.0) / 🟢 Idle / ⚪ Off. 위에서부터 처음 맞는 것 하나다. 방이 ask/confirm 답을 기다리면
  이 라벨들보다 앞서 `❗ Needs your reply` 가 뜬다.
- 떠 있는 방에는 **실시간 접속자 수**(👁)와 **상주 에이전트 칩**(`🤖 작업중/전체`, 기다리는 에이전트가 있으면 `· ⏸ N`; hover 시
  에이전트별 상태 — 기다리는 에이전트는 `waiting`; 없으면 숨김)가 붙는다.
- 목록은 **SSE 라이브 push** 로 갱신 — 프론트가 주기적으로 폴링하지 않고, 보드가 각 글의
  on-disk 상태(mtime)를 감시해 바뀐 행만 즉시 밀어준다. 스트림을 놓은 숨은 탭만 목록을 받아 온다([탭과 스트림](#탭과-스트림)).
- 카드의 배지·칩(방이 `status.json` 에 쓴 값을 거울로 보인다):
  - 📐 — 문법 제약이 실리는 세션(status.json·health 의 `grammar`, agent-cli ≥ 9.24.0).
  - `📋 N` — 모델이 아직 갚을 열린 항목(status.json 의 `open_items`, agent-cli ≥ 10.119.0).
    툴팁에 id, 되묻기 예산이 0 이면 주황. 상세는 방의 📋 띠.
  - `🔁 N turns` — main 런이 새 결과 없이 여러 턴째 돈다(status.json 의 `stuck`,
    agent-cli ≥ 10.120.0). 방이 Continue/Stop 을 묻는 중이면 주황.
  - `🧵 N` — 방에 백그라운드 작업이 돌고 있다(status.json 의 `jobs`, agent-cli ≥ 10.121.0).
    툴팁에 작업마다 명령과 시작 시각. 뷰어 0 인데 방이 안 꺼지는 이유다. 멈추는 곳은 방의
    🧵 칩 ■.
  - `⏰ N` — 그 방의 예약 수([예약](#예약)).
- **버전 표시**: 헤더에 `v<board> · cli <agent-cli>` 를 표시한다 — board 자신과 board 가 방을
  spawn 하는 `agent-cli` 바이너리 버전(`GET /api/version`; cli 는 `agent-cli --version` 을
  프로세스당 1회 캐시, 부재/미인식이면 board 만).

## 새 글과 노브

**새 글**: 주제 + **서버** + **모델(필수)** + `⚙ Advanced`(선택) → 빈 워크스페이스 자동 생성.

- **서버 드롭다운** (v1.48.0, agent-cli ≥ 10.144.0): agent-cli `config.json` 에 저장된 서버들 — 기본
  서버가 먼저 골라져 있다. 고른 이름을 글에 기록하고 spawn 마다 `--endpoint <이름>` 으로 넘긴다
  (방은 이름만 기억한다 — 주소·키는 agent-cli 가 푼다). 서버를 바꾸면 모델 선택지가 그 서버의 것으로
  바뀌고 그 서버의 `default_model` 이 골라진다. 서버가 없으면 폼 아래 "No model server is set up —
  add one in ⚙ admin" 안내와 함께 만들기 비활성. 목록 API(`GET /api/endpoints`)는 이름·호스트
  (`host[:port]`)·기본·기본 모델만 내준다 — 주소의 경로·쿼리와 키·헤더는 없다.
- 모델 드롭다운은 그 서버의 모델 표(`~/.agent-cli/models.json` 의 그 서버 칸,
  `AGENT_BOARD_MODELS_JSON` 로 변경)에서 채워지며, 고른 id 가 spawn 시 `--model` 로
  전달됨(키/정의는 agent-cli 가 자기 레지스트리에서 해석 — 보드에 안 흩어짐).
- **방의 서버는 뜬 뒤 바뀌지 않는다** — 카드의 🖥 서버 칩은 읽기 전용이고, 다른 서버로 옮기려면 📋
  복제(복제 폼의 서버가 원본의 것으로 미리 골라진다). 예외는 흐름의 방 하나다 — 멈춘 흐름을 고쳐 단계의 서버를
  바꾸면 보드가 그 방을 내린 뒤 저장값을 바꾼다([FLOW.md](FLOW.md) "흐름 고치기"). v1.48.0 전에 만든 글은 서버 기록이 없어 지금의
  기본 서버로 보이고, 그 방이 한 번 뜨면 방이 `web.json` 에 보고한 서버 이름을 기록한다.
  지운 서버를 기억하는 방은 카드에 "Server 'x' is not in the settings — add a server named 'x' again
  in ⚙ admin, or 📋 clone the room to another server" 가 뜨고 Open 은 409 `endpoint_missing` —
  보드를 거치지 않는 실행(예약·수동)은 agent-cli 가 종료 코드 2 로 같은 판정을 한다.
- **보드는 방의 거울**(agent-cli ≥ 10.46.0 짝): `⚙ Advanced` 을 펼치면 사고·문법·
  샘플링·에이전트 상한·압축 비율·무진전 한도/시도·자동 승인·꺼 둘 도구·감사 노브를 줄 수 있다
  (컨트롤은 `agent-cli knobs --json` 의 표에서 그려지고, 비우면 agent-cli 기본값).
  표에 범위가 있는 숫자·기간 노브(agent-cli ≥ 10.194.0)는 범위 밖의 값이면 글을 만들지 않고 이유를 보인다(400) — 새 글도
  복제도 같다. 노브 입력은 **여기 한 번**뿐이다. 만든 뒤에는 방 안의 칩(🤖 🧠 📐 👥 🗜️ ⏳ 🔎 ⚡ 🧰)에서
  바꾸고, 보드는 방이 `status.json` 에 보고한 값을 카드에 🤖 모델 칩·노브 칩·`⚙`
  읽기 전용 패널로 보여 주며 **기록**한다 — 그래서 방에서 🤖 로 바꾼 모델이 재시작
  뒤에도 남는다. 카드에는 모델 드롭다운이 없다.
  뜰 수 없는 방(모델 삭제·방언 미설정)은 📋 Clone 으로 다른 모델을 골라 이어간다. 복제
  폼은 원본의 노브로 채워진다. 구버전 agent-cli(< 10.45.0)에서는 `⚙ Advanced` 이 안 보이고
  모델만 넘긴다.
- 드롭다운에는 **방언(dialect) 바인딩이 있는 모델만** 보인다(agent-cli ≥ 10.4.0 짝) —
  agent-cli 는 바인딩 없는 모델을 부트에서 거부하므로, 보드는 같은 판정으로 선택지에서 빼고
  (하나뿐이면 미리 고름, 없으면 `⚠ No model has a dialect — set one in ⚙ admin` 안내로
  만들기 비활성), 서버도 생성(400)과 열기·🔄 재실행(409)을 사유와 함께 거절한다.
  "(기본)" 선택지는 없다 — agent-cli `config.json` 의 `default_model` 에 기대지 않는다.
- 모델이 없거나 바인딩이 빠진 글은 카드에 ⚠ 경고 줄과 **⚙ Set up** 링크
  (`/admin#server=<이름>&model=<id>` — 그 서버의 그 모델 편집 창이 바로 열림)가 뜨고 Open 이 비활성이다.
  인스턴스가 준비되지 못하면(부트 fail-fast) 열기 실패 토스트에 `instance.log` 꼬리의
  사유가 실린다(502).
- 기존 코드는 글을 연 뒤 📁 업로드 또는 에이전트에게 `git clone` 으로 투입.

## 방 열기·재실행·유지·삭제

- **Open**: spawn-or-attach 후 `/s/<post_id>/` 로 접속 → agent-cli UI. 헤더의
  `Open rooms in this page` 를 켜면 새 탭 대신 현재 탭에서 연다. 방에만 쓰는 체크박스다 — 흐름은 늘 현재 탭에서 연다.
- **🔄 재실행**: 떠 있는 인스턴스를 **강제 재시작**(stop → respawn) — 새로 설치한
  agent-cli 를 반영할 때 쓴다. **게이트 없이 언제든** 동작하며(응답 중·접속자 있어도),
  **토큰을 재사용**해 이미 열려 있던 뷰어는 그대로 재연결되고 세션은 `--resume` 으로
  이어진다(대화 맥락 유지). 버튼은 인스턴스가 떠 있을 때만 보인다(꺼진 글은 Open 이
  이미 새로 spawn 하므로).
- **Keep**(force-active): 접속자 0 이어도 인스턴스를 살려둠(idle 종료 방지).
- **🗑 삭제**: 글 + 인스턴스 종료 + 워크스페이스 삭제.
- 인스턴스 종료는 끝내라는 요청 — Linux·macOS 는 SIGTERM, Windows 는 Ctrl+Break(방·흐름 인스턴스는 보드의 콘솔에
  붙어 있다). 기다려도 남으면 강제로 끝낸다(SIGKILL / TerminateProcess). Windows 에서는 보드가 시작할 때 시작 배너 뒤에
  그 사실을 알리는 영어 한 줄을 찍는다(문장은 `agent_board/osdep/windows.py` 의 `console_note` 한 곳).
- 방 제목: agent-cli ≥ 10.71.0 이면 글의 **제목(topic)을 `--title` 로 넘겨** 방의 헤더 첫
  자리·브라우저 탭(`<제목> · agent-cli`)·배너에 보인다. 제목의 주인은 글이고 spawn 마다
  넘기므로, 제목을 바꾸면 다음 🔄 재시작에 들어온다 — 떠 있는 방엔 쓰지 않는다(거울 규칙).
  구버전 agent-cli 엔 넘기지 않는다.

## 복제

각 글 카드의 `📋 Clone` 버튼(Open 옆)이 그 글을 원본으로 **모달**(`📋 Clone room`)을 연다.

- 한 창에서 새 주제·모델·복사할 파일/폴더(체크박스 트리)를 다 설정하고 `Create clone`.
  닫기(✕/Esc)나 `Cancel` = 중단 — 바깥 클릭으로는 닫히지 않는다.
- 대화를 이어받을 세션은 **원본 글에 저장된 session_id** 의 디렉터리다. 원본 글에 세션이
  없으면 복사된 세션 디렉터리가 하나일 때만 그것을 쓰고, 여럿이면 고르지 않고 fresh.
- `.agent-cli/sessions/…` 를 포함하면 **대화까지 이어받고**(세션 remap: 새 sid + `_meta`
  재작성, stale 사이드카 제외), 안 고르면 **파일만 가져온 새 대화**.
- **진행바**: 복제는 서버의 백그라운드 작업이라 `Create clone` 뒤 모달에 진행바와
  `Cloning… 12.3M / 48.0M · 37 / 120 files · <지금 파일>` 줄이 나오고, 끝나면 모달이 저절로
  닫힌다. 복제 중 `Close`(✕·Esc 도 같음)는 모달만 닫고 작업은 계속된다 — 그 글의 카드가
  `Cloning… N%` 와 작은 바를 보여 주며, 끝날 때까지 Open·🔄·📋 Clone 은 숨는다(서버도 409
  `cloning`). 실패하면 방은 롤백되고 모달에 사유가 나온다 — 모달을 닫은 뒤의 실패는 토스트
  `Clone failed: <사유>` 로 알린다.
- **심링크는 링크로 복사된다**: 링크가 가리키는 내용은 따라가지 않고 대상 문자열 그대로 다시
  만든다 — 안·밖·깨진 링크 모두 같다. 트리에서는 🔗 로 보이고 고를 수 있지만 펼칠 수는 없다;
  상대 링크는 대상도 함께 고르면 새 방 안에서 풀린다. Windows 에서는 정션도 링크로 보고, 폴더를 가리키는 링크와 정션은
  폴더 심볼릭 링크로 만든다. 링크를 만들 권한이 없으면(개발자 모드도 관리자도 아니면) 복제가 그 링크의 이름을 담은
  사유로 실패한다.
- 보드를 재시작하면 진행 중 작업은 사라지고 반쪽 방이 남는다(복구 없음).

## 예약

예약은 agent-cli 의 기능이다(agent-cli ≥ 10.12.0 필요 — 그 전 버전에는 예약 기능이 없다).
예약은 그 방의 agent-cli 세션이 소유하고 **그 프로세스가 발화**한다. 목록·추가·"지금
실행/건너뛰기" 는 방 화면 헤더의 ⏰ 서랍에서 하고, 대화 중 에이전트에게 "매주 월요일 9시에
주간 보고 써줘" 처럼 말해도 된다. 보드가 하는 일은 셋뿐이다:

- **배지**: 카드의 ⏰ 숫자(그 방의 예약 수). 누르면 방을 연다.
- **놓친 예약 안내**: 방이 꺼져 있던 동안 지난 발화는 자동 실행되지 않는다.
  카드에 `⏰ Missed schedule: …` 안내가 뜨고 `Answer in the room` 으로 들어가
  실행/건너뛰기를 고른다.
- **다시 띄우기**: 켜진 예약이 있는 방은 스스로 꺼지지 않는다(Keep 과 같은 효과). 그래도
  죽으면(재부팅·크래시) 보드가 기동 때와 죽음을 감지했을 때 다시 띄운다(방 하나당 60초에
  한 번).

v1.33 까지는 보드가 스케줄러였다(DB 테이블 + 워크스페이스 파일 계약). 그 예약은 v1.34.0 첫
기동 때 각 방의 세션 폴더로 옮겨지고 테이블은 지워진다(한 번도 연 적 없는 방의 예약은 옮길
세션이 없어 로그에 남기고 버린다). 설계: agent-cli 의 `docs/schedule/DESIGN.md` (종전 설계
[schedule-design.md](schedule-design.md) 는 기록으로 남긴다).

## wiki

(v1.77.0, agent-cli ≥ 10.198.1) **방들이 배운 것을 다음 방이 읽는 문서로 쌓는다.** 이름 하나가 wiki 하나이고 `~/.agent-cli/wikis/<이름>/` 에 있다. 이름을 준
글과 흐름만 쓴다.

- **글**: 새 글·복제 폼의 `⚙ Advanced` 안 `Wiki` 칸에 이름을 적는다 — 있는 이름을 고르거나 새 이름을 쓴다. 새 글 폼은 이 브라우저에서 마지막에 만든 글의 이름으로
  채워진다(비우고 만들면 다음에도 비어 있다). **흐름**: 새 흐름과 Modify 의 `Wiki` 칸과 `Tidy it when a task closes`([FLOW.md](FLOW.md)).
- **Wiki 화면**: 머리줄의 `Wiki`(`/wiki`). 왼쪽에 wiki 의 목록, 오른쪽에 문서, 기다리는 메모의 수, 정리 기록(새것 20개까지), 쓰는 흐름과 글. 문서는 읽기만 한다 —
  고치려면 폴더의 파일을 고친다. 글의 wiki 는 첫 메모와 함께, 흐름의 wiki 는 그 흐름을 Start 할 때 생긴다.
- **그린 문서**(v1.87.0): 문서를 펼치면 마크다운을 그려서 보인다. 다른 문서로 가는 링크를 누르면 그 문서가 펼쳐지고, 없는 문서를 가리키면 눌리지 않는 점선 밑줄이다.
  웹 주소는 새 탭에서 열리고, 그 밖의 링크와 그림 파일은 글만 보인다. 글 속의 HTML 은 실행되지 않고 글자로 보인다. ` ```mermaid ` 블록은 그림으로 그리고, 그릴 수 없으면 원문 아래에
  `This diagram could not be drawn.` 이라고 적는다.
- **점검**(v1.87.0, agent-cli ≥ 10.200.0): `Check` 절이 화면을 읽을 때마다 `agent-cli wiki check` 를 돌려 목차와 문서와 링크가 맞는지 보인다. 모델을 쓰지 않는다. 노란 줄은 고칠 것,
  흐린 줄은 참고이고, 둘 다 없으면 `Nothing to fix.` 다.
- **정리**(메모를 문서에 넣는 일): `Tidy with` 로 모델을 고르고 `Tidy now`. 고른 모델은 그 wiki 에 저장되어 흐름의 자동 정리도 쓴다. 끝나면 agent-cli 가 말한
  한 줄을 그대로 보인다. 30분이 넘으면 멈춘다 — 그때까지 넣은 메모는 문서에 남는다. 보드를 끄면 도는 정리도 끝난다.
- **이력**(v1.79.0, agent-cli ≥ 10.199.0): 흐름의 건이 닫힐 때마다 그 흐름의 wiki 를 커밋한다. wiki 폴더가 git 저장소가 된다([FLOW.md](FLOW.md)).
- 흐름의 목표(v1.80.0)는 다음 일을 쓰기 전에 그 흐름의 wiki 를 읽는다([FLOW.md](FLOW.md) "목표").
- `N held by open tasks` 는 흐름의 열린 건이 남긴 메모다. 건을 닫은 뒤에 정리된다.
- wiki 를 지우는 버튼은 없다 — 폴더를 지운다.

## admin

`/admin`(헤더 우측 ⚙): agent-cli 의 `config.json`/`models.json` 편집 페이지 — **왼쪽 서버 목록**(이름·
`● default`·호스트·모델 수·방 수, `+ Add server`), **오른쪽 그 서버의 설정·Extra headers·모델 표** (v1.48.0).

- **서버가 없으면 셋업 화면**: 오류 대신 "Add your first server" 폼(이름·provider·base_url·api_key) →
  저장하면 그 서버의 모델을 조회해 표를 채우고, 기본 모델을 고르게 한다(`default_model` 칸은 서빙·등록된
  모델을 제안한다). 옛 모양 파일이 있으면 그 사실과 `.v1` 로 남긴다는 안내가 같이 보인다. "가져오기" 버튼은
  없다 — 옛 값은 `.v1` 파일에서 본다.
- **서버 이름**은 만들 때 정하고 바꾸지 않는다(영문 소문자·숫자·`-` — agent-cli 규칙). 첫 서버가 기본이
  된다. **Make default** 는 새 방과 CLI 의 기본을 바꾼다(이미 있는 방은 그대로). **Delete** 는 그 서버를
  쓰는 방이 있으면 몇 개인지 보여 주고 다시 묻는다(지운 뒤 그 방들은 뜰 때 막힌다). 기본 서버는 지울 수
  없다(Delete 비활성). 손으로 고친 파일이 "서버는 있는데 기본 없음" 이면 맨 위 경고 — Make default 로 고친다.
- **서버 설정**: provider/base_url/api_key/default_model 4필드 폼 — api_key 는
  화면에 `***` 로만 표시되고, `***`/빈값으로 저장하면 기존 키 유지. 그 서버의 다른 키·다른 서버는 보존.
  저장은 **바뀐 칸만** 보내고 서버는 저장 요청 시점에 파일을 다시 읽어 받은 키만 고친다 — 폼을 연 뒤 방이
  저장한 값(대화형으로 고른 `default_model` 등)을 덮지 않는다(파일 잠금은 없다 — agent-cli 와 같다).
  변경은 **새로 여는 인스턴스부터** 적용(떠 있는 방은 🔄 재실행).
- **agent-cli 버전 안내**: 서버를 spawn 하는 agent-cli 가 10.144.0 미만이면 맨 위에 "agent-cli X cannot
  read per-server settings — upgrade …" 안내가 뜨고, 보드는 `--endpoint` 를 넘기지 않는다.
- **서버 설정** — Extra headers (서버마다): 폼 아래 표. 행마다 체크박스(켬)·name·value·Remove, 아래
  `+ Add header`, 저장은 같은 `💾 Save`. agent-cli 의 `extra_headers` 를 편집한다 — 켜진 헤더는
  agent-cli 가 키와 함께 모델 서버로 가는 모든 요청에 싣는다. 값은 api_key 처럼 저장 뒤 `***` 로만
  보이고, `***` 를 그대로 두면 같은 이름(대소문자 무시)의 저장된 값을 유지한다(저장된 적 없는 이름에
  `***` 면 거절). 지운 행은 파일에서 사라진다. 검증은 agent-cli 의 규칙 그대로(HTTP 헤더 이름 글자,
  값에 줄바꿈 금지, `Authorization`·`x-api-key`·`Content-Type` 같은 하니스 소유 이름 금지, 켜진
  이름 중복 금지) — 어기면 400 과 헤더 **이름**만 담은 문구, 파일은 그대로. 모델 목록 프로브와 🔍
  Detect 도 같은 헤더를 보내고, base_url 이 원격이면 보드 로그에 "sends the API key and N extra
  headers to a remote host" 경고가 남는다(값 없이 개수만).
- **Models on this server** — 상태: 그 서버의 base_url 에 `GET /models` 프로브를 합쳐 모델별 상태 표시 —
  `served`(서빙 중) / `missing`(서버에서 사라짐 — 개별 🗑 또는 `🗑 Clean up all missing`) /
  `NEW`(서버에만 있음 — **`🔍 Detect`** 버튼이 agent-cli 의 capability 자동 탐지를 돌려
  entry 초안을 채우고, 검토·수정 후 저장; 탐지 실패 시 수동 입력).
- **models.json** — 편집: ✎ 다이얼로그(context_window/max_output_tokens/thinking/budget/format +
  **dialect(방언) 바인딩 드롭다운 — 필수** — 이 모델의 응답 tool-call 모양(agent-cli 모델별
  바인딩, 키 `dialect`). 없으면 agent-cli 가 그 모델을 실행하지 않으므로 저장이 거절되고(400),
  표에는 ⚠ 미설정 배지가, 편집 창에는 선택지별 한 줄 가이드(`json_fc` 일반 권장 / `native_fc`
  서버가 tool_calls 를 직접 파싱할 때 / `xml_fc` 태그 모양 선호 모델 …)가 보인다. `auto`
  선택지와 옛 키 `wire_format` 읽기는 없다(agent-cli v10.4.0 과 같은 판정). 옵션은 agent-cli
  등록 방언명만(자유입력 금지 — 오타는 agent-cli 부트 fail-fast 대상).
- **models.json** — 표의 열: `grammar` 열(`supports_grammar` ✓/✗/`?`=키 없음), 편집 폼에
  3값 선택(미기록 → 인스턴스에서 미확인으로 잠김, 감지(프로브)가 판정해 채움 / true / false).
  고른 방언에 문법이 없으면(`native_fc` — 서버가 호출을 파싱한다) 그 값은 쓰이지 않는다: 폼에서는 흐려지고 까닭이
  보이며, 표에서는 `–` 와 같은 툴팁이다. 값은 남고 그대로 저장된다 — 방언을 바꾸면 다시 쓰인다(agent-cli ≥ 10.193.0, v1.63.0).
  `vision` 열·`supports_vision` 3값 선택도 같은 모양 — 미기록이면 인스턴스가 첫 이미지에서
  한 번 프로브해 판정을 엔트리에 적는다(agent-cli ≥ 10.68.0). `sampling` 열(`T 0.2 · p 0.95` /
  `—`)과 편집 폼의 `temperature`(0~2)·`top_p`(0~1) 숫자 칸은 **이 모델의 기본 샘플링**
  (agent-cli ≥ 10.69.0) — 방이 자기 🎲 노브로 정하지 않은 키에 매 요청 실리고, 빈 칸 = 키
  미기록(서버 기본), 범위 밖은 저장 거절(400). 이 두 키는 하니스의 프로브가 채우지 않는
  사용자 결정값이다.
  `video` 열과 편집 폼의 `video_input`(적지 않음 · `video_url` · `file` · `input_video`)·`separate_media`(체크)도
  사용자 결정값이다(agent-cli ≥ 10.180.0, v1.50.0) — 영상은 탐지하지 않는다. 모르는 값은 저장 거절(400).
- 자동 삭제는 없음 — 모든 파괴적 동작은 confirm 클릭으로. 쓰기는 원자적(temp+replace)이라
  agent-cli 인스턴스의 auto-detect 저장과 겹쳐도 안전.

## 알림

방이 사람을 필요로 하는 때를 보드 탭이 알린다(v1.64.0). 모든 방이 대상이다 — 열어 두지 않은 방도, 흐름의 방도.
알리는 것은 보드 탭뿐이라 **보드 탭이 열려 있어야 한다** — 방 탭은 알리지 않고, 보드 탭이 흐름으로,
또는 `Open rooms in this page` 로 방으로 바뀌면 그동안은 알림이 없다.

- **탭 제목의 숫자**: 답을 기다리는 방이 N개면 `(N) agent-board`. 언제나 켜져 있고 어디서나 된다.
- **알림**: 헤더의 종을 켠 브라우저에서만(기본 꺼짐). 꺼짐은 🔕, 켜짐은 강조색 바탕과 테두리의 🔔 다. 그 보드 탭에서 사건
  하나에 하나가 뜬다(v1.64.1) — 탭을 보고 있으면(보이고 초점이 있으면) 화면 아래의 토스트(`Finished: <주제>`), 아니면
  브라우저 알림. 브라우저 알림의 제목은 글의 주제이고, 누르면 그 보드 탭으로 간다. 때는 둘이다:
  - `Needs your reply` — 방이 답을 기다리기 시작했다.
  - `Finished` — 일하던 방의 카드에 진행 중인 것이 5초 동안 없고 답을 기다리지도 않는다. 방이 꺼진 것도 끝난 것이다.
    진행 중인 것은 🔵 Responding·🔵 Waiting·🟠 Checking result·🟣 Agents working 과, 제자리에서 기다리는
    에이전트(🤖 칩의 ⏸)다. 백그라운드 작업(🧵)은 치지 않는다 — 서버처럼 끝나지 않는 작업이 있다.
    대신 남아 있으면 수를 말한다: `Finished · 1 job still running`, `Finished · 2 jobs still running`.
    보드가 두 번 읽는 사이에 시작하고 끝난 짧은 런은 바뀐 마지막 요청 시각으로 안다(v1.64.1). 메일(에이전트의 회신·
    모니터·끝난 백그라운드 작업)이 연 런은 그 시각을 바꾸지 않아, 그렇게 짧으면 알리지 않는다.
- 보드를 열었을 때 이미 답을 기다리던 방은 숫자에만 들고 알림은 내지 않는다. 같은 방의 같은 브라우저 알림은 하나로
  겹친다 — 보드 탭이 여럿이어도 하나다.
- **평문 LAN 주소(`http://192.168…`)에서는 알림을 켤 수 없다** — 브라우저가 HTTPS 와 localhost 에서만 허락한다.
  종은 눌리지 않고(토스트도 없다), 제목의 숫자는 그대로 된다. 허락은 하면서 띄우지 못하는 브라우저(Android Chrome)도 첫 알림에서 같은
  상태가 된다.
- **지연**: 스트림을 쥔 탭은 1초 남짓, 스트림을 놓은 숨은 탭은 15초까지. Chrome 은 오래 숨은 탭의 타이머를 1분에 한 번으로
  늦추므로 그때는 1분 남짓까지 늦을 수 있다(`Finished` 는 5초를 재는 타이머도 늦어 더 걸릴 수 있다).

## 탭과 스트림

> **v1.62.0 은 agent-cli v10.191.0 이상과 짝입니다 — agent-cli 를 먼저 올리세요.** 탭을 세어 막던 가드가 없어졌고, 그보다
> 낮은 agent-cli 의 방 페이지는 스트림을 놓지 않습니다. 그 조합에서는 보드와 방 탭이 합쳐 6개가 되면 경고 없이 멈춥니다.

브라우저는 HTTP/1.1 에서 한 주소에 동시에 **6개**까지만 연결한다(프로필 전체 합산). board-proxy 에서는 보드와 모든 방이
한 주소이고 탭마다 스트림 하나를 잡아, 합이 6이면 승인 클릭까지 그 주소의 모든 요청이 조용히 멈춘다.

- **보드 탭**: 다른 탭이 열릴 때 숨어 있으면 스트림을 놓는다(v1.62.0). 다시 보일 때 붙어 목록을 다시 읽는다.
  놓은 동안에는 15초마다 목록을 받아 온다(v1.64.0) — [알림](#알림)이 그 행에서 나온다.
- **방 탭** (agent-cli ≥ 10.192.0): 한 주소에서 방 탭이 잡는 스트림은 **4개까지**다. 방 탭이 뜰 때 그 탭까지 넣어 4개를
  넘으면, 넘는 만큼 숨어 있는 방 탭이 놓는다 — 마지막으로 본 때가 가장 오래된 탭부터. 놓은 탭은 다시 보일 때 화면을
  새로 그린다(쓰던 글은 남는다, agent-cli 의 레퍼런스). 붙어 있는 탭은 숨었다 다시 보여도 그대로다.
  10.191.x 의 방 탭은 보드 탭처럼 다른 탭이 열릴 때마다 숨어 있으면 놓고, 다시 보일 때 새로 그린다.
- 경고도 거절도 없다. URL 직접 입력·탭 복제·탭 복원에도, caddy(h2) 에서도 같은 규칙이다.
- 보이는 창을 6개 이상 나란히 띄우면 여전히 멈춘다(창마다 보이는 탭이 하나씩 스트림을 잡는다).
- 접속자 수(`👁`)에는 스트림을 잡은 탭만 든다. 놓은 탭만 남은 방은 접속자가 없는 방이라 idle 종료될 수 있고, 그 탭으로
  돌아오면 보드가 다시 띄운다(몇 초).
- 같은 글을 다시 열면 새 탭 대신 **그 방의 탭을 다시 쓴다** — 방 탭이 살아 있는지 BroadcastChannel 로 묻는다(100ms).

## 환경변수

| 변수 | 기본값 | 설명 |
|---|---|---|
| **─ 네트워크 ─** | | |
| `AGENT_BOARD_HOST` | `127.0.0.1` | 바인드 호스트. board-proxy(기본)는 인증이 없어 비-loopback 바인드를 거부한다 — LAN 노출은 `gateway=caddy`(인증, [DEPLOY.md](DEPLOY.md)) 또는 `AGENT_BOARD_ALLOW_UNAUTH_LAN=1`(명시 위험 감수) |
| `AGENT_BOARD_ALLOW_UNAUTH_LAN` | (없음) | `1` 이면 board-proxy 의 비-loopback 바인드를 허용한다 |
| `AGENT_BOARD_PORT` | `51966` (0xCAFE) | 보드 포트. 생략 시 51966 이 차 있으면 빈 포트로 넘어간다. 정하면 그 포트만 쓴다(충돌 시 실패) |
| `AGENT_BOARD_ALLOWED_HOSTS` | (없음) | 브라우저가 보드를 부르는 **이름**(쉼표로 나눔). IP 주소·`localhost`·이 컴퓨터의 이름(과 `.local`)은 언제나 받는다 — 그 밖의 이름으로 오면 403. 방에도 `--allowed-host` 로 넘긴다(agent-cli ≥ 10.189.0). 아래 "요청 출처" |
| **─ 경로 · 저장 ─** | | |
| `AGENT_BOARD_HOME` | `./data` | 데이터 루트 base (아래 DATA·WORKSPACES 의 기본값 base) |
| `AGENT_BOARD_DATA` | `= HOME`(`./data`) | `board.db`·`board.log`·`board.lock` 위치 (data_dir) |
| `AGENT_BOARD_WORKSPACES` | `<base>/ws` | 글별 워크스페이스 루트 (`<root>/<post_id>`) |
| `AGENT_BOARD_MODELS_JSON` | `~/.agent-cli/models.json` | 모델 드롭다운 목록 소스(agent-cli 레지스트리) — admin 이 편집하는 파일 |
| `AGENT_BOARD_AGENT_CLI_CONFIG` | `~/.agent-cli/config.json` | admin 이 편집하는 agent-cli `config.json` |
| **─ 인스턴스 spawn ─** | | |
| `AGENT_BOARD_CLI` | `agent-cli` | spawn 바이너리 (PATH 또는 절대경로) |
| `AGENT_BOARD_IDLE_TIMEOUT` | `300` | 인스턴스 `--idle-timeout` (초). viewer 0 이 이만큼 지속되면 자가종료 |
| **─ 게이트웨이 (라우팅) ─** | | |
| `AGENT_BOARD_GATEWAY` | `board-proxy` | 라우팅 데이터 플레인: `board-proxy`(보드 in-process 프록시) 또는 `caddy`(외부 Caddy). [DEPLOY.md](DEPLOY.md) |
| `AGENT_BOARD_CADDY_ADMIN` | `http://127.0.0.1:2019` | Caddy admin API (`gateway=caddy` 일 때만) |
| `AGENT_BOARD_CADDY_BASIC_AUTH` | `""` | Caddy 라우트 basic-auth `user:bcrypt` (`gateway=caddy` 일 때만) |
| **─ 흐름 (실험 기능, [FLOW.md](FLOW.md)) ─** | | |
| `AGENT_BOARD_FLOWS` | (없음) | 흐름 엔진이 읽는 흐름 데이터의 뿌리. 보드는 흐름 인스턴스와 흐름의 방에 `<data_dir>/flows` 를 넣는다 — 명령줄에서는 직접 준다. 흐름 화면은 보드의 `/f/<이름>/`, 흐름 목록은 `GET /api/flows` (v1.53.0) |
| `FLOW_NAME`·`FLOW_STEP`·`FLOW_ENTRANT`·`FLOW_CASE`·`FLOW_SHARED` | (없음) | 흐름 이름·단계·참가자(그 단계의 몇째 모델인가 — `A`·`B`…, v1.65.0)·건 번호·공용 폴더(v1.58.0). 보드가 흐름의 방(글에 `flow` 가 있는 방)을 띄울 때 넣는다 |

> **요청 출처 (v1.52.0)**: 보드(API·화면·방 프록시 `/s/…`)와 흐름 화면은 다른 무엇보다 먼저 두 가지를 본다 —
> agent-cli 방과 같은 규칙. ① 요청의 `Host` 이름이 IP 주소·`localhost`·이 컴퓨터의 이름(과 `.local` 꼴)·
> `AGENT_BOARD_ALLOWED_HOSTS` 의 이름이 아니면 403(모든 메서드 — DNS rebinding 은 공격자의 이름을 거쳐야 한다).
> ② 상태를 바꾸는 요청(GET·HEAD·OPTIONS 밖)에 `Origin` 이 붙어 있으면 그 `host:port` 가 `Host` 와 같아야 한다
> (`Origin: null` 은 다르다). `Origin` 이 없는 요청(curl·스크립트·흐름 배차)은 받는다. 흐름의 새 일에 이 컴퓨터의 폴더를 적었으면 `Origin` 이 꼭 있어야 한다. 거절은 403 과 영어 한 문장.
> 보드의 프록시는 방으로 넘길 때 `Host` 처럼 `Origin` 도 뗀다.

> **한 `data_dir` = 보드 1개.** 같은 data_dir 에서 보드를 두 번 띄우면 둘째는
> `board.lock`(flock) 에 걸려 즉시 거부된다(공유 `board.db` 경쟁 + 인스턴스 이중 spawn
> 방지). 여러 보드가 필요하면 `AGENT_BOARD_DATA`/`AGENT_BOARD_WORKSPACES` 를 분리할 것.

## 로그

로그는 콘솔이 아니라 파일로 빠진다 — 콘솔엔 startup·에러만:

- access 로그 → **`<DATA_DIR>/board.log`**(회전 5MB×3)
- spawn 된 인스턴스 출력(배너 등) → **`<workspace>/.agent-cli/instance.log`**

## agent-cli 버전별 기능

보드는 agent-cli 가 쓰는 파일·API 를 읽는다. 아래 버전보다 낮으면 그 줄의 기능이 빠진다.

| agent-cli | 보드에서 쓰는 것 |
|---|---|
| ≥ 4.17.3 | 상태 표시(busy)·뒤로가기 정리 |
| ≥ 4.17.11 | 접속자 수 표시(`/api/health` 의 `viewers`) |
| ≥ 4.27.0 | 라이브 상태를 `status.json` 파일에서 읽어 `/api/health` 폴링을 안 함(그 미만은 자동으로 health 폴백) |
| ≥ 7.10.0 | 🟣 Agents working·🤖 에이전트 칩 |
| ≥ 9.24.0 | 📐 문법 배지 |
| ≥ 10.4.0 | 방언 바인딩이 있는 모델만 고르기 |
| ≥ 10.12.0 | ⏰ 예약 |
| ≥ 10.42.0 | 🟠 Checking result |
| ≥ 10.45.0 | `⚙ Advanced` 노브(`agent-cli knobs --json`) |
| ≥ 10.68.0 | admin 의 `vision` 프로브 |
| ≥ 10.69.0 | admin 의 모델 기본 샘플링 |
| ≥ 10.71.0 | 방 제목(`--title`) |
| ≥ 10.119.0 | 📋 열린 항목 칩 |
| ≥ 10.120.0 | 🔁 제자리 배지 |
| ≥ 10.121.0 | 🧵 작업 칩 |
| ≥ 10.165.0 | 🔵 Waiting·🤖 칩의 ⏸(`status.json` 의 `waiting`·`agents.waiting`) — 그 미만은 제자리 대기 main 이 Responding |
| ≥ 10.134.0 | admin 의 Extra headers·모델 목록 프로브·🔍 Detect (agent-cli 의 `Credentials` 를 쓴다 — 그 미만이면 admin 의 이 셋이 오류) |
| ≥ 10.189.0 | `AGENT_BOARD_ALLOWED_HOSTS` 를 방에 `--allowed-host` 로 넘김(v1.52.0) — 그 미만에는 넘기지 않는다(방이 요청 출처를 보지 않는다) |
| ≥ 10.191.0 | **짝 (v1.62.0)** — 숨은 방 탭이 스트림을 놓음. 그 미만은 보드와 방 탭의 합이 6이면 멈춘다([탭과 스트림](#탭과-스트림)) |
| ≥ 10.192.0 | 방 스트림은 한 주소에 4개까지 — 붙어 있는 방 탭은 오가도 새로 그리지 않음. 보드는 바뀌지 않았고 짝 요구가 아니다(10.191.x 와도 돈다) |
| ≥ 10.193.0 | admin 의 모델 화면이 문법 없는 방언에서 `supports_grammar` 가 쓰이지 않음을 보임(v1.63.0) — 그 미만은 전과 같은 화면 |
| ≥ 10.197.0 | **흐름에 필수 (v1.76.0)** — 노브 `tools_off`. 그 미만이면 흐름의 새 방이 만들어지지 않는다(`unknown knob 'tools_off'`). 보통 글은 그대로다. 올린 뒤 보드를 다시 시작해야 한다 |
| ≥ 10.198.1 | wiki (v1.77.0) — 노브 `wiki`, `agent-cli wiki tidy`. 10.198.0 에도 둘 다 있지만 새 wiki 의 첫 정리가 목차에서 멈춘다. 10.198.0 미만이면 `Wiki` 칸이 새 글에 없고, wiki 를 적은 흐름의 새 방이 만들어지지 않는다(`unknown knob 'wiki'`). wiki 없는 글과 흐름의 방은 그대로다. **흐름의 감사와 `Write the prompt from this` 도 이 판이 필요하다 (v1.78.0)** — wiki 를 쓰지 않아도 그렇고, 10.198.0 미만이면 두 일이 답을 얻지 못한다. 올린 뒤 보드를 다시 시작해야 한다 |
| ≥ 10.199.0 | 흐름의 건이 닫힐 때 wiki 를 커밋한다(v1.79.0) — `agent-cli wiki commit`. 그 미만이면 커밋만 없고 흐름 화면이 `Could not commit <wiki>: agent-cli 10.199.0 or newer is needed.` 라고 말한다. 나머지는 그대로다 |
| ≥ 10.200.0 | Wiki 화면의 `Check`(v1.87.0) — `agent-cli wiki check`. 그 미만이면 그 자리에 `Could not check <wiki>: agent-cli 10.200.0 or newer is needed.` 라고 말한다. 나머지는 그대로다 |
| ≥ 10.144.0 | **필수 (v1.48.0)** — 서버별 설정(`config.json` 의 `endpoints`)·`--endpoint`·`web.json` 의 `endpoint`. 그 미만은 새 모양 설정을 읽지 못해 방이 뜨지 않는다 — admin 맨 위 안내 |

모델 백엔드(omlx-server 등)는 agent-cli 설정을 그대로 사용한다.
