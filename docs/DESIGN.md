# agent-board — DESIGN

> REQUIREMENTS.md 의 v1 을 구현하기 위한 설계. 컨트롤 플레인(이 서비스)의 모듈
> 구조 · API · 저장소 · 인스턴스 라이프사이클 · force-active · 게이트웨이 연동.

---

## 0. 핵심 결정 (먼저 읽기)

### 라우팅 데이터 평면 — **v1 = (B) 보드 프록시 (확정)**
`Router` 인터페이스 뒤에 두 구현:
- **`BoardProxyRouter` (v1)**: 보드가 `/s/<id>/*` catch-all 로 받아 httpx 스트리밍으로
  `127.0.0.1:<port>` 에 중계. **무의존 + open→접속 전체를 in-process e2e 테스트 가능**
  (꼼꼼한 TDD 에 유리). SSE 무버퍼 패스스루가 핵심 주의점.
- **`CaddyRouter` (prod 승급)**: Caddy admin API 에 `/s/<id>→port` 동적 등록. TLS·단일포트·
  재시작 견고. v1 검증 후 한 줄 스위치.

→ **보드 본체(store·orchestrator·instances·spawn·web.json)는 A/B 동일** — Router 만 다름.

### 식별자 — post_id vs session_id
- **post_id**: 보드가 글 생성 시 발급(안정적, 라우트 `/s/<post_id>` 에 사용).
  - **형식 (v1.30.0)**: `agent_board.ids` 의 6자 소문자 base32(Crockford에서 혼동
    글자 `i`/`l`/`o`/`u` 제외), `secrets` 로 추첨. 종전 `uuid4().hex`(32자)에서 바꾼
    이유는 post_id 가 **워크스페이스 디렉토리명이기도** 하기 때문 — 32자 hex 는
    (a) 어느 글인지 전혀 알려주지 않고 (b) 절대경로가 파일 조작마다 에이전트
    컨텍스트에 실려 들어가는데 hex 는 토큰 효율이 나쁘다. 소문자 전용은
    대소문자 무시 파일시스템(macOS/Windows)에서 서로 다른 PK 가 **같은 디렉토리**가
    되는 것을 막는다.
  - **엔트로피**: 32^6 ≈ 1.07e9 (약 30비트, uuid4 의 122비트에서 감소). 보드가
    localhost 이거나 `caddy_basic_auth` 뒤에 있다는 전제에서만 충분하다 — 기본
    `board-proxy` 는 `/s/<id>` 에 인증이 없어 id 가 유일한 가드다. 직접 노출한다면
    `ids.ID_LENGTH` 를 올릴 것(모든 소비자가 불투명 문자열로 취급하므로 그 상수만
    바꾸면 된다).
  - **할당**: `store.create_post` 가 PK 충돌(IntegrityError)과 **디렉토리 선점**
    (`dir_taken` — 삭제가 덜 끝나 남은 고아 디렉토리) 양쪽을 확인하고 재추첨한다.
  - **매핑**: 짧은 랜덤 id 는 그 자체로 글을 지목하지 못하므로 대시보드 카드가
    id 칩(`.ws-id`, 클릭=복사)으로 노출한다 — 이게 없으면 디스크 → 글 역추적이
    불가능해 이번 변경이 토큰만 줄이고 매핑 문제를 남긴 셈이 된다.
- **session_id**: agent-cli 가 **첫 spawn 때** 만드는 세션 id. 생성 시점엔 없음 →
  첫 open 에서 발견해 글에 저장. 이후 open 은 `--resume <session_id>`.
  - **그 글의 작업 폴더 안에서만 뜻이 있다 (v1.62.1)**: agent-cli 의 번호는 만든 시각(초)이고 겹침은 그 작업 폴더
    안에서만 피한다 — 같은 초에 처음 연 두 방은 번호가 같을 수 있다. 그래서 `posts.session_id` 에는 유일 조건이
    없고, 세션을 찾을 때는 언제나 글의 작업 폴더와 함께 쓴다.

---

## 1. 모듈 구조
```
agent_board/
  app.py          FastAPI 앱 · 라우트 · static 서빙 · main()(포트 선택 + 싱글턴 잠금)
  osdep/          OS 마다 다른 일의 한 자리 (__init__ 가 고름 · posix.py · windows.py)
  config.py       설정(WORKSPACES_ROOT, AGENT_CLI_BIN, IDLE_TIMEOUT, GATEWAY_*)
  models.py       Post 데이터클래스
  store.py        SQLite 글 레지스트리 (CRUD, 단일 board.db)
  orchestrator.py 글 open = spawn-or-attach 조율 (per-post lock)
  instances.py    agent-cli spawn · free-port · web.json/status.json 읽기 · health(폴백) · pid 생존
  router.py       게이트웨이 연동 (Router 인터페이스 + CaddyRouter / BoardProxyRouter)
  keepalive.py    force-active = 인스턴스에 SSE 연결 유지 (asyncio task)
  sessions.py     agent-cli 세션 파일 읽기 (last_query, status)  ← on-disk 통합 계약
  live_events.py  라이브 push — mtime 스캐너 + /api/events SSE (프론트 폴링 제거, §7 Phase 2)
  cron.py         ⏰ cron 식 엔진 (parse/next_fire/prev_fire/describe — 의존 0)
  scheduler.py    ⏰ 예약 발화 루프 (sleep-until-next + rearm; schedule-design.md §4)
  sched_contract.py ⏰ 에이전트 파일 계약 (schedule-requests.jsonl → state.json; §7)
  side_run.py     보드가 모델에게 한 번 묻는 길 — agent-cli run 한 번, wiki 정리와 커밋 (FLOW.md "옆 실행")
  wikis.py        agent-cli 가 쌓는 wiki 폴더 읽기 (FLOW.md "wiki")
  json_file.py    JSON 파일 읽기·원자 쓰기
  static/         보드 UI (index.html · app.js · style.css)
```

> 🪟 **OS 의존은 `agent_board/osdep` 한 곳**(v1.61.1, Windows 4단계 — agent-cli 의 `agent_cli/osdep` 과 같은 규칙,
> 패키지는 따로). 그 밖의 코드는 OS 를 묻지 않고 OS 고유 모듈(`fcntl` 등)을 import 하지 않는다 — `osdep` 의 이름만 부른다.
> `__init__.py` 의 `sys.platform == "win32"` 한 줄이 `posix`(옮겨 오기 전 자리의 문장 그대로) 와 `windows` 중 하나를
> 골라 재수출한다. 두 구현은 같은 이름·같은 인자 모양이다(`tests/test_osdep_parity.py`, AST 로 읽음), Linux·macOS 에서
> 재수출은 `posix` 의 객체 그대로다(`tests/test_osdep_selects.py`). 이름은 실제로 부르는 것만 더한다. 정책(문구·유예)은
> 부르는 쪽에 남는다. Windows 에서 돌릴 테스트 파일은 `tests/windows.txt` 에 적고, CI 의 windows 작업이 그 목록만 돈다.
> 이름(v1.61.2): `try_lock`(보드 한 개 잠금), `console_note`(시작 배너 뒤 한 줄 — POSIX 는 없음), `pid_alive`·`group_popen_kwargs`·`terminate`·`kill`·`on_terminate`·`spawned`(방·흐름
> 인스턴스). 끝내라는 요청은 POSIX SIGTERM, Windows Ctrl+Break(받는 쪽 `SIGBREAK`) — Windows 에서 방·흐름 인스턴스는
> 새 콘솔 프로세스 그룹으로 보드의 콘솔에 붙어 있다(`DETACHED_PROCESS`·`CREATE_NO_WINDOW` 면 Ctrl+Break 가 닿지 않는다).
> `terminate`·`kill` 은 없거나 끝난 pid 에 두 OS 모두 `ProcessLookupError` 다.
> 방·흐름 인스턴스가 적은 pid(web.json·serve.json)는 Windows venv 에서 런처가 띄운 진짜 프로세스의 것이라 `Popen.pid`
> (런처, 그룹 우두머리)와 다르다 — `terminate` 는 그 pid 의 우두머리를 찾아 Ctrl+Break 를 보내고, "내가 띄운 것인가"
> 는 `osdep.spawned(popen_pid, pid)`(POSIX `==`, Windows 우두머리 `==`)로 본다(v1.61.4).
> 폴더 지우기는 `osdep.remove_tree`(지울 수 있는 만큼 지우고 오류는 삼킨다 — Windows 는 읽기 전용 표시를 지우고 쥔
> 프로세스가 놓기를 잠시 기다린다), 원자 쓰기와 폴더 옮기기는 `osdep.replace`(Windows 는 `PermissionError` 면 다시),
> 빈 포트를 고르는 시험 바인드는 `osdep.prepare_listener`(POSIX `SO_REUSEADDR`, Windows `SO_EXCLUSIVEADDRUSE`)(v1.61.6).
> 복제의 링크는 `osdep.is_link`·`read_link`·`copy_link`·`copy_tree` — 링크는 링크로, Windows 는 정션도 링크로 보고 폴더
> 링크·정션은 폴더 심볼릭 링크로 만든다, 권한이 없으면 그 링크의 이름을 담은 문장으로 복제가 실패한다. 복제의 경로
> 고쳐 쓰기·트리 크기는 링크(정션 포함) 안으로 들어가지 않고, JSON 안의 이스케이프된 경로도 고친다(v1.61.7).
> 글자 입출력(v1.61.3, agent-cli 와 같은 규칙): 보드가 쓰고 읽는 파일·agent-cli 가 쓴 파일·딸려 온 글은 언제나
> `encoding="utf-8"`, 다른 프로그램(agent-cli·흐름 엔진)의 출력과 남이 쓴 글은 `osdep.TEXT_ENCODING`(POSIX None = 로캘,
> Windows `"utf-8"`). 글자 모드로 쓰는 곳은 모두 `newline="\n"`(Windows 에서도 LF). 세 진입점(`agent-board`,
> `python -m agent_board.flow`, `scripts/migrate_short_post_ids.py`)은 맨 앞에서 `osdep.utf8_stdio()` 를 부른다. 가드: `tests/test_osdep_guard.py`(AST).

> ⏰ **게시글별 예약 실행**(v1.26.0)의 상세 설계는 **`docs/schedule-design.md`** —
> DB(`schedules` 테이블)·API 6종·놓친 발화 질문 플로우·launchd/systemd 상시화 전제.

## 2. 데이터 저장 — SQLite (`<DATA_DIR>/board.db`, stdlib sqlite3, 무의존)

**왜 SQLite (JSON 아님)**: 글은 수십 개라 JSON 도 되지만, **공유 방어(한 workspace=한 글)**
를 `workspace UNIQUE` + 트랜잭션으로 DB 가 보장 — JSON 은 동시 생성 레이스에서 같은
workspace 를 둘이 잡을 수 있음.

```sql
PRAGMA journal_mode=WAL;     -- 동시 읽기/쓰기
PRAGMA user_version=1;       -- 향후 마이그레이션 훅
CREATE TABLE posts (
  post_id         TEXT PRIMARY KEY,      -- 보드 발급 (6자 base32) — workspace 가 여기서 파생
  topic           TEXT NOT NULL,
  session_id      TEXT,                  -- NULL until first open; 그 글의 작업 폴더 안에서만 뜻이 있다
  knobs           TEXT,                  -- 노브 {이름: 값} (모델 포함, §16)
  endpoint        TEXT NOT NULL DEFAULT '', -- 모델 서버 이름 (v1.48.0) — '' = 기록 없음(옛 글)
  force_active    INTEGER NOT NULL DEFAULT 0,
  flow            TEXT,                  -- 흐름의 방이면 소속 {"name","step","entrant","case"} JSON — 일반 글은 NULL
  created_at      TEXT NOT NULL,
  last_opened_at  TEXT                   -- 목록 최근순 정렬 키
);
CREATE INDEX idx_posts_recent ON posts(last_opened_at DESC, created_at DESC);
```
- **workspace 컬럼 없음**: 항상 `<WORKSPACES_ROOT>/<post_id>/` 로 **파생**(저장 불필요).
  사용자 경로 입력이 없어 공유 방어·경로 정규화·UNIQUE 문제 자체가 소멸.

**설계 규칙 (중요):**
- **ephemeral 미저장**: `port`·`token`·`route`·`status`·`last_query` 는 **DB 에 절대 저장 안 함**
  — `web.json`(port/token/pid) + 세션 파일이 진실. 저장하면 stale 버그.
- **async 접근**: 블로킹 `sqlite3` 호출을 `run_in_executor`(threadpool)로 감싸 이벤트
  루프 안 막음(무의존). (대안 `aiosqlite` = 의존 +1.)
- **생성 원자성**: insert(post 행) → `mkdir <WORKSPACES_ROOT>/<post_id>` 순서, mkdir
  실패 시 row 롤백 — orphan/불일치 방지.
- **재시작 복구**: 영속=post 메타+`force_active`+`session_id`. 파생(재구성)=port/token/status
  (web.json), 라우트(running 인스턴스에서 재등록), keepalive task(`force_active=1`).

## 3. 보드 API
| 메서드 | 경로 | 동작 |
|---|---|---|
| GET | `/` | 보드 UI(글 목록) |
| GET | `/api/posts` | 글 목록 — 각 글에 `last_query`·`status`·`force_active`·`viewers`·`knobs`·`model`·`model_bound`·`open_items`·`stuck`·`jobs` 유도 포함 (§16 거울), 작업 폴더의 절대 경로 `workspace`, 방이 떠 있으면 그 loopback 포트 `port`(아니면 null — 흐름 인스턴스가 방에 직접 말한다, v1.58.1), 흐름의 방이면 `flow` (v1.51.0, [FLOW.md](FLOW.md)) |
| GET | `/api/flows` | 흐름 목록 (v1.53.0, [FLOW.md](FLOW.md)) — 흐름 폴더마다 `{name, url, problem, running, sentence, open, need_you, steps}`, 인스턴스의 `/api/state` 로 만든다(저장하지 않는다) |
| 모든 메서드 | `/f/{name}/{path}` | 흐름 인스턴스로 넘긴다(게이트웨이와 무관하게 보드가) — 죽었으면 되살린다 |
| POST | `/f/{name}/delete` | 흐름 지우기 (v1.56.0, 사람만 — `Origin` 필수) `name=<흐름 이름>` → Stop·인스턴스 종료·그 흐름의 방 지움·폴더를 `flows/.trash/` 로, 303 `/`. 이름이 다르면 303 흐름 화면(확인 칸과 그 문장) |
| GET | `/flows/new` | 흐름의 초안 화면 (v1.58.0) — `static/flow-new.js` 가 그린다 |
| GET | `/api/draft` | 초안 `{flow, check, picture}` — 없으면 셋 다 null |
| PUT | `/api/draft` | 초안을 통째로 저장(JSON 객체) → `{check, picture}`. `check` = 빠진 것 한 문장(정의의 판정 → 같은 이름의 흐름) 또는 null |
| DELETE | `/api/draft` | Discard (사람만 — `Origin` 필수) |
| POST | `/api/draft/create` | Create flow (사람만 — `Origin` 필수) → `{url}`(그 흐름 화면), 못 하면 409 와 그 문장 |
| POST | `/api/write-text` | (v1.81.0) `{flow, target, writer}` → `{text}` — 고치는 중인 정의 `flow` 의 글 하나(`target` 은 모델 단계의 번호, 또는 `"goal"`)를 `writer`(서버·모델·사고)가 다 쓴 글로(`agent-cli run` 한 번), 못 하면 409 와 그 문장. 아무것도 저장하지 않는다 |
| GET | `/api/presets` | 흐름 프리셋 목록 (v1.60.0, [FLOW.md](FLOW.md)) `[{name, yours, description, steps, problem, flow}]` — 딸려 온 것과 `flows/.presets/`(같은 이름이면 내 것) |
| DELETE | `/api/presets/{name}` | 내 프리셋 지우기 (사람만 — `Origin` 필수) → 파일을 `flows/.trash/` 로. 딸려 온 것·없는 것은 409 와 그 문장 |
| POST | `/f/{name}/task` | 새 일 — 흐름 인스턴스로 넘긴다. 폼의 `how=share`(적은 저장소를 방들이 함께 쓴다, v1.75.0)면 사람만(`Origin` 필수), 그 밖에는 있던 규칙 그대로 |
| POST | `/f/{name}/save-preset` | Save as preset (사람만 — `Origin` 필수) → 흐름의 정의에서 이름·서버·모델을 뺀 것을 `flows/.presets/<name>.json` 으로(덮어쓴다), 303 그 흐름 화면 |
| GET | `/wiki` | Wiki 화면 (v1.77.0) — `static/wiki.js` 가 그린다 |
| GET | `/api/wikis` | 있는 wiki `[{name, notes, tidying}]` |
| GET | `/api/wikis/{name}` | 하나 `{name, folder, pages: [{file, line}], notes, held, flows, posts, tidy_with, log, older, tidying, said}` — 없으면 404 |
| GET | `/api/wikis/{name}/pages/{file}` | 문서의 글 `{text}` — 목록에 있는 문서만 |
| PUT | `/api/wikis/{name}/tidy-with` | 정리할 모델 `{endpoint, model, thinking}` 을 그 wiki 의 `wiki.json` 에 (사람만 — `Origin` 필수), 못 쓰는 모델이면 409 |
| POST | `/api/wikis/{name}/tidy` | Tidy now (사람만 — `Origin` 필수) → 202, 뒤에서 `agent-cli wiki tidy`. 모델을 고르지 않았거나 이미 돌면 409 |
| GET | `/api/endpoints` | 새 글 폼의 서버 선택지 (v1.48.0) `{default, servers: [{name, host, default, default_model}]}` — 키·헤더·주소의 경로·쿼리 없음 |
| GET | `/api/models?endpoint=<이름>` | 그 서버의 모델 표 `[{id, provider, context_window, dialect}]` (생략하면 기본 서버) |
| GET | `/api/admin/endpoints` | admin 뷰 `{path, legacy, unreadable, default, default_missing, cli: {version, supports_endpoints, required}, servers: [{name, default, provider, base_url, api_key: "***"·"", default_model, extra_headers(값 ***), models, rooms}]}` |
| POST | `/api/admin/endpoints` | 서버 추가 `{name, provider, base_url, api_key, default_model, extra_headers}` → `{name, moved}` — 이름 규칙 400, 같은 이름 409 `exists`, 첫 서버면 기본, 옛 모양 파일은 쓰기 직전 `.v1` 로(agent-cli `retire_legacy_files`) |
| PUT | `/api/admin/endpoints/{name}` | 받은 키만 고친다(요청 시점 재읽기; `***`/빈 키 = 유지) — 없는 서버 404 |
| POST | `/api/admin/endpoints/{name}/default` | 기본 서버 지정 |
| DELETE | `/api/admin/endpoints/{name}?confirm=1` | 서버 + 그 서버의 모델 칸 삭제 — 기본 서버 400, 쓰는 방이 있는데 confirm 없음 409 `{reason: in_use, rooms}` |
| GET·POST·PUT·DELETE | `/api/admin/endpoints/{name}/models[/detect·/{model_id}]` | 그 서버의 모델 표 상태·탐지·저장·삭제 (종전 `/api/admin/models*` 의 서버별 판) |
| GET | `/api/knobs/spec` | agent-cli 의 노브 표(`agent-cli knobs --json`, 프로세스당 1회 캐시) — `{full, knobs}`; 구버전 agent-cli 면 모델만 든 최소 표(`full: false`) (§17) |
| GET | `/api/posts/{id}/tree` | 원본 글 워크스페이스 한 레벨 목록 (clone 트리 피커 — 보드가 fs 직접 읽음, 인스턴스 미기동도 동작) 심링크는 `{type: "link", size: 0, target}` 로 — 따라가지 않고 크기도 더하지 않는다(v1.43.0); 밖을 가리키는 링크 rel 로 펼치면 400 |
| POST | `/api/posts` | 새 글 `{topic, endpoint?, knobs{model, …}, clone_from?, clone_paths?}` → 생성 (workspace 자동). `endpoint` 를 비우면 지금의 기본 서버를 글에 기록(서버 없음 400 `no_server`, 없는 이름 400 `endpoint_missing`). `knobs` 는 표(§17)로 검증(400 `bad_knob`), `model` 필수(400 `model_required`/`dialect_unbound` — 그 서버의 표로 판정). clone_from+clone_paths 면 원본에서 선택 파일 복사(§4 clone) **v1.42.0**: clone 은 행 삽입·mkdir·**작업 시작**까지만 하고 바로 돌려준다 — 응답·목록 행의 `cloning`(진행 중일 때 스냅샷, 아니면 `null`), 복사 실패(traversal 등)는 400 대신 작업이 `failed` 로 남긴다(§4). |
| GET | `/api/posts/{id}/clone` | 복제 작업 스냅샷 (v1.42.0) `{state: running·done·failed, bytes_done, bytes_total, files_done, files_total, current, error}` — 작업이 없으면(복제가 아닌 글·끝난 지 10분·보드 재시작) 404. 모달 250 ms·카드 1 s 폴링 |
| GET | `/api/folder?path=<경로>` | 이 컴퓨터의 폴더 (v1.71.0) `{name, path, files, bytes, repo}` — `repo` 는 git 저장소면 지금의 `{branch, commit}`(읽지 못하면 `commit` 이 null), 아니면 null(v1.75.0). 수는 새 글의 `clone_folder: <경로>`(사람만 — `Origin` 필수; 대화만 빼고 전부 복사, `clone_from` 과 함께 쓰면 400)가 복사할 것과 같은 수. 못 쓰는 폴더면 둘 다 409 와 그 문장([FLOW.md](FLOW.md)) |
| GET | `/api/posts/{id}/files` | 대화(`.agent-cli`)만 뺀 작업 폴더의 `{files, bytes}` (v1.67.0) — 새 글의 `clone_files: true`(`clone_from` 에서 대화만 빼고 전부 복사, `clone_paths` 와 함께 쓰면 400)가 복사할 것과 같은 수. 폴더가 없으면 404 |
| POST | `/api/posts/{id}/release` | `{topic}` — 흐름의 방을 보통 글로 (v1.67.0): 방을 내리고, 엔진이 쓴 `STEP.md` 를 지우고, 소속(`flow`)을 떼고 제목을 바꾸고 `auto_approve` 를 끄고 도구를 모두 켠다. 흐름의 방이 아니면 409. 흐름 인스턴스가 부른다(FLOW.md) |
| DELETE | `/api/posts/{id}` | 글 삭제 + 그 글의 워크스페이스 디렉토리 삭제(보드 소유) |
| POST | `/api/posts/{id}/open` | spawn-or-attach → 라우트 등록 → `{url}` 반환(프론트 리다이렉트). 복제 중이면 409 `{reason: "cloning"}`(재시작도 같음, v1.42.0) |
| POST | `/api/posts/{id}/restart` | 강제 재시작 = stop + respawn → `{url}` 반환. **게이트 없음**(busy/viewer 무시 — 새로 설치한 agent-cli 반영 목적). **토큰 재사용**(열려 있던 뷰어 자동 재연결) + `--resume` 로 같은 세션 유지 |
| POST | `/api/posts/{id}/force_active` | `{enabled}` 토글 |

## 4. 새 글 생성 흐름 (`POST /api/posts {topic, knobs, clone_from?, clone_paths?, flow?}`)
1. `post_id` 발급 → `posts` 행 삽입(`session_id=NULL`).
2. `mkdir <WORKSPACES_ROOT>/<post_id>/` (보드 소유 빈 워크스페이스). 실패 시 row 롤백.
   *(agent-cli 세션은 아직 안 만듦 — 첫 open 에 생성.)*
3. **clone (v1.20/1.21, 선택)**: `clone_from`+`clone_paths` 가 있으면 `clone.py`
   가 원본 워크스페이스에서 선택 rel 들을 새 워크스페이스로 복사(traversal 가드).
   복사분에 `.agent-cli/sessions/<sid>/` 가 있으면 **세션 remap** — 새 sid 로
   rename + `session.jsonl` `_meta`(session_id·workspace) 재작성 + stale 사이드카
   (web/status/instance.log) 제외 → `set_session_id` 로 첫 open 시 `--resume`(대화
   이어받기). 세션 미포함이면 파일만 fresh. **경로 재작성(v1.22.0)**: 복사·remap
   후 `.agent-cli` 하위 모든 텍스트 파일의 옛 workspace 절대경로를 새 것으로
   치환 — history.jsonl·중첩 agents/*/history.jsonl 등에 박힌 이전 경로가 이어받은
   대화를 혼란시키는 것 방지(워크스페이스 밖 절대경로는 무영향). 프런트는 각 글 카드 `📋 복제` 버튼이
   그 글을 원본으로 모달을 열어 주제·모델·트리 선택.
   **백그라운드 작업 (v1.42.0)**: POST 는 행·mkdir·작업 시작까지만 하고 바로 돌려준다.
   작업은 전용 데몬 스레드에서 `clone.plan_paths`(복사와 같은 규칙 — 사이드카 제외, 심링크는
   세지 않음 — 로 파일 수·바이트 합)를 센 뒤 `clone_paths(progress=)` 를 돌린다. 진행은
   `CloneJobs`(`app.state.clone_jobs`, `post_id → CloneJob` 사전 하나·락) 메모리 상태이고
   `GET /api/posts/{id}/clone` 이 읽는다(SSE 에는 싣지 않는다 — 라이브 스캔은 상태 파일 mtime
   기반이라 못 본다). 큰 파일은 4 MiB 조각으로 복사하며 바이트를 올린다(`copy2` 의미 —
   `copystat` 유지). 실패(ValueError·OSError, 그 밖의 예외도)는 작업 안에서 ws rmtree + 행 삭제로
   롤백하고 `failed` + `error` 로 남긴다. 복제 도중 지워진 글은 작업이 끝날 때 다시 확인해
   (`mkdir(parents=True)` 가 지운 워크스페이스를 되살렸을 수 있다) 롤백한다. 끝난 작업은 10분
   보관 뒤 버린다. 복제 중 `open`·`restart` 는 409 `cloning`. **프로세스 메모리뿐** — 보드가
   재시작하면 작업은 사라지고 반쪽 방이 남는다(복구 로직 없음). 모달은 진행바, ✕·Close·Esc 는
   모달만 닫고(바깥 클릭으로는 안 닫힘), 카드가 `Cloning… N%` 로 이어 보여 준다. 복제 취소(서버
   작업 중단)는 하지 않는다.
   **심링크는 링크로 (v1.43.0, 사용자 결정 2026-11-07 — 감사 B-11 닫힘)**: 종전엔
   `copytree(symlinks=False)` 라 폴더 안의 심링크를 따라가 가리키는 내용(워크스페이스 밖
   `/etc`·홈 디렉터리까지)을 실제 파일로 새 방에 복사했다. 이제 `copytree(symlinks=True)` —
   링크는 대상 문자열 그대로 다시 만들고 내용은 복사하지 않는다. 안을 가리키든 밖을 가리키든
   깨졌든 규칙 하나("방에 있는 것을 그대로"), 건너뛰기·거절·경고 없음. 직접 고른 항목이 링크여도
   같다 — 고른 rel 은 마지막 이름을 풀지 않는 `_lexical_join` 으로 잇는다(`_safe_join` 은 대상으로
   풀어 밖을 가리키는 링크를 고르면 "path escapes root" 였다). 상대 링크(`../shared/x`)는 대상도
   함께 고르면 새 방 안에서 풀리고, 아니면 깨진 링크로 남는다. 계획(`plan_paths`)과 진행은 링크를
   세지 않는다(복사되는 바이트가 없다). 경로 재작성(`_rewrite_workspace_paths`)은 링크를 열지
   않는다 — 링크 너머의 밖 파일을 고쳐 쓰지 않게. 트리 피커는 🔗(펼침 없음, 고를 수 있음).
   **모달을 닫은 뒤 실패**하면 카드는 롤백으로 사라지고 사유는 토스트 `Clone failed: <사유>`
   (모달이 그 글을 보여 주는 중이면 모달에만). 실패를 10분 넘겨 404 로만 보게 되면 범위 밖.
- **작업 폴더는 언제나 보드가 정한다**(post_id 파생) → 쓰는 쪽의 임의 경로/traversal 위험 0, 공유 충돌 0. 사람이 적는 경로는 둘 —
  `clone_folder`(v1.71.0)는 읽어서 복사할 뿐이고, 흐름의 새 일이 함께 쓸 저장소(v1.75.0, [FLOW.md](FLOW.md))에는 방들이 `flow/…` 브랜치로 커밋한다(보드는 닫힌 건의 빈 브랜치만 지운다). 목표의 폴더는 읽기만 하고, 방들은 흐름이 가진 git 사본(v1.81.0)에 커밋한다. 판정은 `clone.folder_at`(크기를 묻는 `GET /api/folder` 와 같다), 복사는
  `clone_files` 와 같은 작업이다. 보드에는 로그인이 없으므로 보드에 닿는 사람은 보드가 읽을 수 있는 폴더를 복사할 수 있다.
- **DIRECTIVE.md 는 보드가 기록하지 않음** — 세션별 지시는 agent-cli 세션 내 Directives
  드로어 또는 전역 `~/.agent-cli/DIRECTIVE.md` 로 관리(중복·열등한 폼 입력 제거, v1.6.0).

## 5. ★ 글 열기 흐름 (`POST /api/posts/{id}/open`) — 핵심
**per-post 비동기 lock** 으로 동시 클릭 시 spawn 1회만.
```
post = store.get(id)
async with lock[id]:
  info = backend.info(post)                    # 떠 있으면 {port, token}, 아니면 None
  if info is None:                             # 없으면 spawn
     port  = backend.pick_free_port(exclude=ports_in_flight)  # 스폰 중인 포트 제외(1.31.0)
     token = secrets.token_urlsafe(16)         # 보드가 토큰 생성
     ports_in_flight.add(port)                 # 인스턴스가 bind 하기까지 몇 초 — 그 창에서
     sid   = backend.spawn_and_wait(post, port, token)   # 아래 6   다른 글이 같은 포트를 받지 않게
     ports_in_flight.discard(port)             # 성공·실패 모두 해제
     if post.session_id is None:               # 첫 spawn = 새 세션
        store.set_session_id(id, sid)
  else:
     port, token = info.port, info.token       # attach: web.json 의 토큰
  backend.ensure_route(post_id=id, port=port)
  store.touch_opened(id)
return {"url": f"/s/{id}/?token={token}"}      # 프론트가 location 이동
```
**★ 프론트 열기 = 완성된 URL 로 직접 (v1.22.3)**: 대시보드 `open()` 은
탭 찾기(이 글의 방 탭이 이미 있나)·`POST /open` 을 먼저 끝낸 뒤 그 URL 로 `window.open(url, name)`
(현재 탭 옵션이면 `location.href`). 예전엔 popup blocker 회피용으로 클릭 제스처
안에서 빈 탭 `window.open("")` 을 열고 나중에 `win.location` 으로 navigate 했는데,
그 about:blank→실URL 전환이 재열기를 ~1초 굼뜨게 하는 주범이었다(직접 URL
붙여넣기·현재 탭 열기는 빠른데 빈-창→navigate 만 느림 — 실측). `await`(탭 찾기
~100ms + fetch ~15ms) 뒤 호출해도 Chrome transient user activation(클릭 후 ~5초)
이 살아 있어 팝업 차단 없이 열린다(차단 시 현재 탭 이동 폴백). named target 은
같은 글 재열기 시 기존 창 재사용.

**★ 토큰을 URL 에 실어야 함**: agent-cli 프론트(app.js)는 브라우저 URL 에 `?token=` 이
없으면 연결을 시도조차 안 함(클라이언트측 게이트). `--trust-local` 은 *서버측* 만
풀어주므로 프론트엔 토큰이 필요 → `backend.info`/spawn 이 토큰을 함께 반환.

**★ 부하 내성 (v1.23.2)**: `_ensure_up`/`restart` 의 `backend.info()` 는 동기
health(`httpx.get /api/health`, timeout=1s)를 포함하므로 **`run_in_executor` 로
오프로드** — 느린 인스턴스에서 health 를 기다리는 동안 async 이벤트 루프가 막혀
board 전역(다른 방 SSE 프록시·다른 open)이 stall 되던 것 방지(부하 시 재열기
cascade). 그 open 만 기다리고 루프는 계속 돈다(`_await_dead` 와 동형). 또한 프록시
`httpx.AsyncClient` 는 **connect 만 상한(10s), read/write/pool 은 무제한** —
응답 없는 upstream 에 무한 대기하다 요청이 영영 안 끝나는 것을 막되 SSE 스트림은
무한히 열려 있게 한다.

## 6. spawn 상세 (`instances.spawn`) — session_id 발견이 관건
- **보드가 port·token 을 정해서 넘김**(라우트를 바로 등록할 수 있게).
- 명령:
  ```
  agent-cli web --host 127.0.0.1 --port <port> --token <tok> --no-browser
                --idle-timeout <N> --trust-local --base-path /s/<post_id>
                [--title <topic>        # agent-cli ≥ 10.71.0 — 헤더·탭·배너의 방 제목 (v1.40.0)]
                [--resume <session_id>  # session_id 있을 때만]
  cwd = post.workspace
  ```
- **session_id 발견(첫 spawn, --resume 없을 때)**: agent-cli 가
  `<workspace>/.agent-cli/sessions/<sid>/web.json` 을 쓰면, **그 중 `pid == 방금 띄운 child pid`**
  인 파일을 찾아 `session_id` 획득. (stdout 파싱보다 견고 — pid 매칭)
- `await_ready`: web.json 생성 + `/api/health` 200 까지 짧게 폴링(타임아웃).
- **`osdep.group_popen_kwargs()`**(POSIX `start_new_session=True`, Windows `CREATE_NEW_PROCESS_GROUP`): 인스턴스를
  보드와 독립된 세션/프로세스 그룹으로 spawn — idle 자가종료·보드 재시작 후 재attach·보드 Ctrl+C 시 비신호(좀비 없음).
  명시적 종료는 `stop_instance`(web.json 의 pid 로 `osdep.terminate` — POSIX SIGTERM, Windows Ctrl+Break; 대기 뒤에도
  남으면 `osdep.kill` — SIGKILL / TerminateProcess)로, 삭제 시 rmtree 전에 호출(고아 방지).

## 7. status · last_query 유도 (`sessions.py`) — on-disk 통합 계약
agent-cli 를 수정 안 하므로 **세션 파일을 직접 읽음**(통합 지점):
- **status (3단계)**: `web.json` 없음/pid 죽음 → `idle`(꺼짐). 살아있으면 라이브 상태를
  **`status.json` 사이드카**(`{busy, awaiting_input, viewers}`, agent-cli ≥ 4.27.0 가 변화마다
  기록)에서 읽어 `busy` → `working`(LLM 응답 중) / `running`(대기). **파일 read 라 HTTP 폴링 없음.**
  `status.json` 없는 옛 인스턴스(< 4.27.0)는 `GET /api/health` 로 **폴백**(같은 `{busy,…}` 형태).
  둘 다 실패 → `idle`. (`instances.read_status_json` → 없으면 `health_info`.)
- **last_query**: `<workspace>/.agent-cli/sessions/<sid>/history.jsonl` 마지막 user query
  레코드(`role=user, kind=query`)의 text. (세션 없으면 None.)
- ⚠️ agent-cli on-disk(`status.json`/`web.json`/history) + /api/health 폴백 포맷에 의존
  → "통합 계약"(버전 호환 주의).
- ✅ **Phase 2 (라이브 push, `live_events.py`)**: 프론트의 5초 `/api/posts` 폴링을 제거하고
  **보드 SSE push** 로 대체. 백그라운드 스캐너(`LiveEvents.run`)가 1초마다 각 글의 **on-disk
  시그니처**(`status.json` mtime + `history.jsonl` mtime + pid 생존)를 표집하고, 시그니처가
  바뀐 **그 행만** 재계산해 `/api/events` 구독자에게 `post_update`/`post_removed` 로 broadcast
  한다. pid-생존 항은 `status.json` 정리 없이 죽은(SIGKILL) 인스턴스도 `off` 로 뒤집는다.
  주기 full-list 폴링 없음 — SSE 스트림이 **15초 heartbeat(`ping`)** 를 실어보내고, 프론트
  워치독이 30초 무수신 시 half-open(sleep/wake·불안정 망)으로 보고 강제 재연결한다. 매
  (재)연결마다 프론트가 한 번 full `load()` 하므로 공백 구간 이벤트도 유실 없음. 다른 탭이 열릴 때 숨어 있던
  보드 탭은 이 스트림을 닫고(워치독도 멈춘다) 다시 보일 때 붙는다(v1.62.0, REFERENCE "탭과 스트림").
  놓은 동안에만 15초마다 `load()` 한다(v1.64.0 — 제목의 숫자와 알림, REFERENCE "알림"). 스캔은
  executor(별 스레드)에서 돌려 이벤트 루프를 막지 않고, 스캔이 실패해도 루프는 돈다 — 예외는
  콘솔(stderr)에 남기고, 직전과 같은 예외(종류와 메시지)는 스캔이 한 번 성공할 때까지 다시 적지 않는다.

## 8. force-active (`keepalive.py`)
- 토글 ON: 그 인스턴스가 없으면 먼저 open(spawn) 후, **컨트롤 플레인이 그 인스턴스의
  `/api/stream` 에 SSE 연결을 하나 유지**(loopback + trust-local 이라 토큰 불필요).
  → agent-cli `has_live_connections()` 가 항상 true → `--idle-timeout` 회수 안 됨.
- 토글 OFF: 그 SSE 연결을 닫음 → 뷰어 0 되면 정상 idle 회수.
- 인스턴스 크래시/재기동 시 keep-alive task 가 재연결(또는 재spawn).
- post 당 task 1개. 보드 재시작 시 `force_active=1` 인 글들 task 복원.

## 9. 라우팅 (`router.py`)
- 인터페이스: `ensure_route(post_id, port)` / `remove_route(post_id)` (+ 보드프록시는 조회만).
- **BoardProxyRouter (v1)**: 보드 앱에 catch-all 라우트 `GET/POST /s/{post_id}/{path:path}` —
  in-memory `{post_id→port}` 로 upstream 찾고 httpx 로 중계. **SSE 무버퍼**: `client.stream()`
  + async generator 로 청크 즉시 yield → `StreamingResponse`. 헤더·쿼리·바디(업로드) 전달,
  클라 disconnect 시 upstream 닫기. prefix `/s/<id>` 는 path 에서 제거하고 `/api/...` 로 전달
  (agent-cli 는 `--base-path` 로 *프론트가 emit 하는* URL 만 prefix; 서버 routes 는 `/api`).
  **보드는 방·흐름으로 가는 연결을 보관하지 않는다**(`router.proxy_client` — 방과 흐름 화면이 같은 클라이언트 설정,
  응답이 끝나면 보드가 먼저 닫는다). **본문은 들어온 요청에 있을 때만 넘긴다**(`content-length`·`transfer-encoding`
  헤더가 있을 때). 까닭: 보관한 연결은 방이 쉰 연결을 먼저 닫은 뒤 한참 뒤에야 보드가 닫아, 본문 없는 GET 에 붙인
  chunked 본문은 흐름 인스턴스가 끝 표시를 읽지 않고 닫아 — Windows 보드 콘솔에 `WinError 10054` 가 찍혔다(v1.61.9).
- **CaddyRouter (prod, 구현됨)**: Caddy admin API(`:2019`)에 `/s/<id>` 라우트를 등록
  (`@id=agentboard-<id>` 로 멱등 replace, routes/0 삽입). handle=[**authentication**,
  rewrite strip, reverse_proxy]. **★ 인증을 각 동적 라우트에 직접 임베드** → 삽입 순서와
  무관하게 인증 우회 불가(`AGENT_BOARD_CADDY_BASIC_AUTH="user:bcrypt"`). `mount()` no-op.
  단위테스트는 admin 호출만 검증 → 실제 Caddy 인증은 배포 후 curl 로 실측(deploy/Caddyfile).
  `AGENT_BOARD_GATEWAY=caddy|board-proxy` 로 선택. **기동 시 활성 게이트웨이를 로그로 출력**
  (`gateway_banner`) — 예전엔 무표시라 Caddy 로 착각하기 쉬웠음.
- 라우트 등록: open 성공 직후. 해제: 인스턴스 idle 종료 감지 시(또는 lazy — 다음 open 에 갱신).

### 두 게이트웨이 동작 파리티 (전환 시 특성 차이)
| 기능 | board-proxy (기본) | caddy |
|---|---|---|
| `/s/<id>/*` 프록시 · SSE 무버퍼 · 업로드 | ✅ | ✅ (Caddy 네이티브) |
| 라우트 등록/해제(`ensure_route`/`remove_route`) | ✅ | ✅ |
| **idle-reap 인스턴스 접속 시 자동 재기동** | ✅ dead/reset upstream `httpx.TransportError`(ConnectError=idle-reap dead 포트, ReadError/RemoteProtocolError=kill 로 죽은 stale keep-alive 풀)→GET/HEAD revive (v1.23.1: 좁은 ConnectError-만 catch 가 stale-풀 ReadError 를 놓쳐 부하 시 run_asgi 500 크래시였던 것 수리) | ✅ **death 엣지에 라우트 삭제→Caddyfile catch-all fall-through→보드 revive 핸들러→reopen+302** |
| **TLS 종단 · 단일 포트** | ❌ (평문 HTTP, 보드 포트) | ✅ |
| **`/s/<id>` basic-auth** | ❌ (보드 앞단 네트워크 격리에 의존) | ✅ (라우트에 임베드) |
| 보드가 data-path 안에 있나 | 예(중계) | 아니오(Caddy 직결; revive 시에만 잠깐) |

- **revive 파리티 (양쪽 동일 의미론)**: 죽은 인스턴스의 `/s/<id>` GET/HEAD 재접속 시 자동
  spawn-or-attach 후 원래 URL 로 이어짐(POST 는 body 재생 불가라 양쪽 다 503/재열기). Caddy 는
  경로 밖이라, `LiveEvents` 스캐너가 pid alive→dead 엣지에서 `on_death`→`remove_route` 로
  Caddy 라우트를 지우고(≤1s), 그러면 Caddyfile 의 `everything→board` catch-all 이 보드로 흘려
  보드 revive 핸들러가 `reopen`(=orchestrator.open, Caddy 라우트 재등록) 후 302. `?__revive=1`
  sentinel 로 재-fall-through 무한루프 차단(→503 Retry-After).
  - **302 Location 은 상대경로**(path+query)여야 함 — 절대 `request.url` 을 쓰면 안 됨. Caddy 뒤에서
    보드는 `request.url` 로 자기 바인드 호스트(예 `0.0.0.0:51966`)를 보므로, 절대 리다이렉트는
    브라우저를 Caddy origin 밖 보드 포트로 직접 튕겨 Caddy 를 우회 → 같은 핸들러로 돌아와 `__revive`
    503 루프가 된다. 상대 ref 는 브라우저를 현재 origin(Caddy)에 머물게 한다. **따라서 caddy 모드는
    보드를 loopback(127.0.0.1)에 바인드**해야 안전(비-loopback 바인드 시 기동 로그가 경고).
- **잔여 차이는 전송 특성뿐**: TLS·단일포트·인증. board-proxy = 개발/무의존 단일박스,
  caddy = 프로덕션 하드닝.

### Router 계약 — 구조적 + 동작 파리티 (divergence 방지)
두 라우터는 **메커니즘이 완전히 달라**(in-process 프록시 vs 외부 admin API) 공유 구현이 없다.
그래서 `Router(ABC)` 는 **순수 인터페이스**(공유 코드 0 → 결합 없음)로 메서드 계약만 고정:
`ensure_route`/`remove_route`/`set_reopen`/`mount`/`aclose` 를 `@abstractmethod` 로 선언 → 한쪽에
capability 를 abstractmethod 로 추가하면 다른 라우터는 **인스턴스화 시 `TypeError`**(구조적 강제).
(`aclose` = 종료 시 httpx 클라이언트 정리 — lifespan finally 에서 호출. board-proxy 에만 있고
아무 데서도 안 불리던 gap 을 계약으로 끌어올려 배선.)
단 인터페이스로 표현 못 하는 **창발 동작**(revive-on-stale-hit 처럼 — 실제로 한 번 조용히 갈렸음)
은 `tests/test_router_parity.py` 가 두 라우터를 parametrize 해 핀으로 고정(down→GET→reopen 호출).
"새 기능은 abstractmethod, 새 동작은 parity 테스트" 가 규율. (교훈: wire-format self-contained
와 동형 — 공유 베이스로 묶지 말고 계약+파리티 테스트로 invariant 고정.)

**SSE 무버퍼 — 클라 disconnect 시 upstream 닫기**: `body()` generator 의 `finally` 에서
`aclose()` 하면 disconnect 로 generator 가 취소될 때 그 await 가 미완료될 수 있어 upstream
이 누수(agent-cli 가 떠난 viewer 를 계속 카운트 → 로스터 누적). `StreamingResponse(
background=BackgroundTask(upstream.aclose))` 로 응답 종료(취소 포함) 후 확실히 닫음.

## 10. 보드 UI (static)
- 글 목록: 카드마다 **주제 · 마지막 쿼리 · 상태(🔵응답중/🟢대기/⚪꺼짐) · 접속자 수(👁) ·
  모델 드롭다운(게이트 비활성, §16) · force-active 체크박스**.
- **새 글** 폼: 주제 / 모델(선택). (workspace 입력 없음 — 자동 생성; DIRECTIVE.md 입력 제거)
- 클릭 → `POST …/open` → 반환 url 로 이동(`location.href`).
- 삭제 버튼(확인). force-active 체크 → `POST …/force_active`.

## 11. 설정 (`config.py`)
```
WORKSPACES_ROOT  = /srv/agent-board/workspaces   # (c) 새 워크스페이스 base
AGENT_CLI_BIN    = agent-cli                       # 스폰 바이너리
IDLE_TIMEOUT     = 300                             # spawn 시 --idle-timeout 값
GATEWAY          = board-proxy | caddy
CADDY_ADMIN      = http://127.0.0.1:2019
PORT_RANGE       = (50000, 60000)                  # 인스턴스 포트 할당
```

## 12. 동시성 · 엣지 (구현 시 가드)
- **싱글 인스턴스 (프로세스 간)**: `main()` 시작 시 `<data_dir>/board.lock` 에 배타
  `flock`(`acquire_singleton_lock`). 같은 data_dir 에 보드 둘째가 뜨면 즉시 거부(pid 안내
  후 exit 1). **왜**: per-post spawn lock 은 프로세스-로컬 `asyncio.Lock` 이라 크로스-프로세스
  조율이 안 됨 → 둘이 같은 `board.db` 를 경쟁하고, 같은 글을 동시에 open 하면 한 워크스페이스에
  agent-cli 인스턴스가 이중 spawn(세션 파일 경합)될 수 있음. flock 은 보유자 사망 시 커널이
  자동 해제 → stale 락 수동정리 불필요(pidfile 단독의 약점 회피). fd 는 프로세스 수명 동안 보유.
- **per-post spawn lock**: 동시 open → spawn 1회.
- **stale web.json**: pid 죽었는데 파일 남음 → alive() 가 걸러 재spawn.
- **포트 충돌**: pick_free_port + 재시도.
- **첫 open 실패(spawn 타임아웃)**: 에러 반환, session_id 미저장(다음 시도 재spawn).
- **삭제 안전**: 워크스페이스가 항상 `WORKSPACES_ROOT/<post_id>` 라 rmtree 전 그 prefix
  하위인지 재확인(보드 소유만 삭제).

## 13. 단계 (구현 순서 제안)
1. store + models + config (SQLite CRUD, TDD)
2. instances (spawn·pick_port·web.json·health·pid — 순수/통합 테스트)
3. sessions (last_query·status 유도 — fixture 세션으로 TDD)
4. orchestrator (spawn-or-attach + lock)
5. router (**BoardProxyRouter (v1)** — SSE 무버퍼 프록시 + in-process e2e 테스트; CaddyRouter 는 prod 승급)
6. keepalive (force-active)
7. app + UI (API 라우트 + 정적 프론트)

## 14. agent-cli 버전 의존 (통합 계약)
보드가 의존하는 agent-cli 기능/수정 (인스턴스가 이 버전 이상이어야 깨끗이 동작):
- `--idle-timeout`·web.json·`--trust-local`·`--base-path` (v4.13~4.16)
- **v4.17.1** — app.js `pagehide`→`es.close()`: 페이지 이탈/bfcache 시 SSE 해제. 없으면
  뒤로가기→다시열기 마다 유령 viewer 누적 + idle 종료 안 됨.
- **v4.17.2** — `/api/health` 의 `busy` 필드: 3단계 status(응답 중/대기)의 근거. 없으면
  `running` 으로 degrade.
- **v4.17.3** — auto-review 인터럽트 정지(보드와 무관한 일반 버그지만 같이 검증됨).
- **v4.17.5** — `/api/health` 의 `awaiting_input`: ❗ 응답 필요 표시.
- **v4.17.11** — `/api/health` 의 `viewers`(라이브 구독자 수): 접속자 수 표시(👁) +
  게시물별 모델 변경 게이트(§16). 없으면 `viewers`=0 으로 degrade(=항상 변경 가능처럼 보임).

- **v10.144.0** — 서버별 설정(`config.json` `endpoints`·`models.json` 서버 칸)·`--endpoint`·`web.json` 의
  `endpoint`. 보드 v1.48.0 은 이것을 전제로 한다(낮으면 admin 안내, `--endpoint` 를 넘기지 않음). 서버 이름 규칙·
  옛 모양 판정·`.v1` 이름 바꾸기·`endpoint_host` 는 agent-cli `config` 의 것을 lazy import 로 쓴다 — 계약 테스트
  `tests/test_endpoints.py::TestAgentCliContract`.
- **v10.197.0** — 노브 `tools_off`(종류 `list`). 보드 v1.76.0 의 흐름은 방을 만들 때 언제나 이 노브를 넘긴다 — 모르는 agent-cli 면 새 방이 거절되고 그 까닭이
  흐름의 한 문장에 보인다([FLOW.md](FLOW.md)). 보통 글은 상관없다.
- **v10.198.0** — wiki: 노브 `wiki`(글, 모양 `pattern`), 환경 값 `AGENT_CLI_WIKI_BUNDLE`(메모가 `inbox/<묶음>/` 에 모인다), 폴더의 모양(`wikis.py` 머리말),
  `agent-cli wiki tidy <이름>` 과 그 마지막 줄이 결과라는 약속. 보드 v1.77.0 은 wiki 를 쓰는 글과 흐름에서만 이것을 전제로 한다.
- **v10.199.0** — `agent-cli wiki commit <이름> --message <글>` 과 그 마지막 줄이 결과라는 약속. 보드는 종료 코드 2 만 읽는다(있는 wiki 에 부르므로, 명령을
  모르는 옛 판이다). 보드 v1.79.0 의 흐름이 건이 닫힐 때 부른다 — 없으면 한 문장을 말하고 건은 닫힌다.

## 15. v2+ (범위 밖, 설계 여지만)
- 글별 권한/소유권, 기존 CLI 세션 노출, 검색/필터, presence, 멀티호스트.
- **프로덕션화(다음 마일스톤)**: CaddyRouter(TLS·재시작 견고) + 게이트웨이 인증 + 배포.

## 16. 보드는 방의 거울이다 — 노브(모델 포함) + 접속자 수 (v1.36.0, agent-cli ≥ 10.46.0)

방이 떠 있는 동안 모델·노브의 진실은 **방(agent-cli 세션)** 이다. 뷰어 간 동기화는
agent-cli 의 sticky `knob:<name>` 한 길(마지막 쓴 사람이 이긴다)이고, 보드는 떠 있는
방에 **쓰지 않는다** — 두 군데서 쓰는 상태를 만들지 않기 위해.

- **입력은 생성 폼 한 번.** 새 글 줄의 모델 선택 + `⚙ 고급`(표에서 그린 노브 폼, 비우면
  agent-cli 기본값). 복제 폼은 원본 값으로 채워진다. 서버는 `knobs_spec.validate` 로
  모양만 보고(선택지·bool 글자·숫자·기간·미지 이름), 의미(범위·모델 존재)는 agent-cli 가 본다.
- **거울.** agent-cli 10.46.0 이 노브가 바뀔 때마다 `status.json` 에 `knobs: {이름: 값}` 을
  쓴다. `sessions.live_state` 가 읽고, `_post_view` 가 저장값과 다르면 `store.set_knobs` 로
  기록한다 — 목록·라이브 스캔(status.json mtime)이 이 함수를 지나므로 방에서 🤖 로 바꾼
  모델이 몇 초 안에 카드에 보이고, 다음 spawn 에 같은 플래그로 돌아간다(종전엔 보드의 옛
  `model_id` 로 되돌아갔다). 구버전 인스턴스(키 없음)는 저장값 그대로.
- **spawn.** `instances.build_spawn_cmd` 가 `knobs_spec.spawn_args(load(bin), post.knobs)` —
  표 순서대로 값 있는 노브만, bool 은 `--x`/`--no-x`. 손으로 적은 플래그 목록이 없다.
- **카드.** 🤖 모델 칩 + 기본과 다른 노브 칩 + `⚙` 읽기 전용 패널(표의 모든 노브와 지금 값,
  "(기본)" = 저장 안 됨; 펼친 상태는 SSE 재렌더에도 유지). 모델 드롭다운·`POST /api/posts/{id}/model`
  ·busy/viewers 게이트·force-active 재spawn 은 **삭제**.
- **뜰 수 없는 방**(모델 삭제·방언 미설정)은 📋 복제로 다른 모델을 골라 살린다 — 읽기
  전용 규칙에 예외를 두지 않는다. 카드 경고 줄이 그렇게 안내한다.
- **접속자 수**: `/api/health.viewers`(라이브 SSE 구독자) − (force-active 면 보드 keepalive 1)
  를 목록에 `👁 N` 으로 표시(SSE 라이브 push, §7 Phase 2).
- **📋 열린 항목** (v1.44.0, agent-cli ≥ 10.119.0): `status.json` 의
  `open_items: {count, ids, oldest_turns, budget_left}` 를 `sessions.live_state` 가 모양만
  보고(`count` int·`ids` 문자열 목록, 아니면 생략) 그대로 옮기고, 카드 상태 배지 뒤에
  `📋 N` 칩(title = id 를 열린 순서로 ` · ` 연결, `budget_left` 0 이면 경고색, 필드 없음·0 이면
  없음)을 그린다. 보드는 수만 보인다, 상세는 방의 📋 띠에서 본다.
- **🔁 제자리** (v1.45.0, agent-cli ≥ 10.120.0): `status.json` 의
  `stuck: {turns, since_turn, asking}`(main 런이 새 결과 없이 `turns` 턴째)을 `open_items` 와
  같은 꼴로 모양만 보고(`turns` int, 아니면 생략) 옮기고, 카드 상태 라벨 다음·📋 칩 앞에
  `🔁 N turns` 배지(title `No new results for N turns`, `asking` 이면 방이 Continue/Stop 을
  묻는 중이라 `stuck-ask` 경고색과 `— waiting for your answer in the room`, 필드 없음이면
  없음)를 그린다. 묻고 답하는 곳은 방이다 — 보드는 방에 쓰지 않는다.
- **🧵 작업** (v1.46.0, agent-cli ≥ 10.121.0): `status.json` 의
  `jobs: {count, list: [{id, pid, owner, command, started_at}]}`(돌고 있는 백그라운드 작업 —
  방이 `--idle-timeout` 으로 자기를 거두지 않는 이유)를 같은 꼴로 모양만 보고(`count` int·`list`
  dict 목록, 아니면 생략) 옮기고, 📋 칩 뒤에 `🧵 N` 칩(title 첫 줄 `Background jobs running —
  stop them from the 🧵 chips in the room`, 이어 작업마다 `#N cmd — started HH:MM`; 경과가 아니라
  시작 시각 — 툴팁은 다시 그려질 때까지 낡는다; 필드 없음·0 이면 없음)을 그린다. 멈춤 버튼은
  없다 — 멈추는 곳은 방의 🧵 칩 ■(`POST /api/jobs/stop`, 방의 API)이고 보드는 거울이다.

## 17. 노브 표 (`agent_board/knobs_spec.py`)

`load(agent_cli_bin)` 이 `agent-cli knobs --json` 을 읽고, 읽힌 표를 프로세스 동안 기억한다(`cli_version`
과 같은 규칙 — 실패는 기억하지 않고 다음 호출이 다시 읽는다, v1.50.3). 실패·구버전(< 10.45.0)·JSON 아님이면 모델만 든 최소 표
(`is_full() == False`) — 그때 폼은 숨고 spawn 은 `--model` 만 넘긴다. 표 한 행:
`{name, label, help, flag, short, env, kind(text|choice|bool|number|duration|list), choices,
choice_groups(목록의 화면 묶음), default, ui{icon, group, placement, control, scale, unit, choice_labels}}`. 프런트
(`knobForm`·`knobChips`·`knobPanel`)와 서버(`validate`·`spawn_args`)가 같은 표를 쓴다.
목록(`list`, 쉼표로 이은 이름들)의 `""` 는 "하나도 없음" 이라 저장하고 넘긴다 — 다른 종류의 빈 값은 "기본값" 이라 뺀다.
`Post.knobs` 는 SQLite `posts.knobs TEXT`(JSON); v1.35 의 `model_id` 컬럼은 첫 열기에
`knobs["model"]` 로 옮긴다(`Store._migrate`). v1.62.0 까지의 DB(`session_id` 에 유일 조건이 있다)는 보드가 뜰 때 한 번
표를 지금 모양으로 새로 만들어 옮긴다 — 위 옮기기까지 한 트랜잭션이고, 안 읽는 옛 열(`directive`·`model_id`)은 이때 없어진다.

