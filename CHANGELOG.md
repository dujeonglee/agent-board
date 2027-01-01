# Changelog

## [1.85.1] - 2027-01-02

### Changed

- 프리셋 `wiki-builder` — 일의 글이 여러 파일에 걸친 주제(요청이 지나는 길, 잠금을 잡는 순서 같은 것)를 이름하면 파일마다의 문서가 아니라 그 주제의 문서 하나를 쓴다.

### 알아 둘 것

- 주제 문서가 어떤 파일을 설명하면 모델이 그 파일의 문서를 따로 만들지 않을 수 있다.
- 주제 문서의 경로는 폴더라, 그 폴더의 어느 파일이 바뀌어도 다시 볼 문서가 된다.

실측 (Qwen4): 주제를 이름한 일 세 건 모두 주제 문서 하나를 썼다(6분, 8분, 19분). 주제가 없는 일에서는 주제 문서를 쓰지 않았다. 앞의 프리셋은 같은 일에서 파일마다의 문서만 썼다.

## [1.85.0] - 2027-01-02

### Added

- 딸려 오는 프리셋 셋. 모두 사람이 마지막에 받는다.
  - `code-review` — 모델 셋이 변경을 저마다 다른 눈으로 읽고, 한 단계가 지적마다 코드에서 확인한다. 코드는 고치지 않는다.
  - `doc-writer` — 저장소의 문서 하나를 쓰고, 그 안의 문장과 명령을 모두 코드에서 확인한다.
  - `research-report` — 모델 셋이 물음 하나를 조사하고, 보고서를 쓰고, 문장마다 출처와 맞춰 본다.
- `Describe the flow` 의 모델도 이 셋을 고를 수 있다.

### 알아 둘 것

- 새 프리셋 셋의 모델은 사고가 꺼진 채로 시작한다(`sw-improve` 와 `wiki-builder` 는 켜진 채다). 초안에서 바꿀 수 있다.
- 프리셋이 다섯이 되어 `Describe the flow` 가 모델에게 묻는 글이 5,384자에서 8,806자로 길어졌다.

실측 (Qwen4): 프리셋마다 일 네 건(저장소 있는 일 셋, 없는 일 하나), 열두 건 모두 사람 단계까지 갔다. `code-review` 는 커밋에 심어 둔 결함 셋을 모두 찾아 실행으로 확인했고, `doc-writer` 의 확인 단계는 틀린 문장 둘을 잡아 한 번 되돌렸으며, 저장소 없는 일은 셋 다 그렇게 적었다. 프리셋 다섯으로 `Describe the flow` 는 24회 중 23회 통과했고 틀린 프리셋을 고른 적은 없다. `sw-improve` 는 맞는 요청 넷 중 둘에서 골랐고(프리셋이 둘일 때는 넷 중 넷), 나머지는 비슷한 구조를 새로 짰다.

## [1.84.0] - 2027-01-01

> **흐름이 할 일을 글로 적으면 모델이 초안을 쓴다.** 새 흐름 화면의 `Describe the flow` 에 적고 `Write the flow` 를 누른다. 단계, 누가 하는지, 어디로 보내는지까지 쓰고, 맞는 프리셋이 있으면
> 그 프리셋에서 시작한다. 흐름을 만들지는 않는다 — 초안을 보고 고친 뒤 `Create flow` 를 누르는 것은 사람이다.

### Added

- 새 흐름 화면의 `Describe the flow`. 쓰는 모델은 `Written by` 에서 고르고, 그 값이 초안의 `Prompt writer` 로 이어진다. 쓰는 동안 `Stop` 으로 멈춘다.
- `POST /api/write-flow {text, writer}` → `{preset, flow}`. 못 하면 409 와 한 문장.
- 프리셋의 단계에 `does`(그 단계가 하는 일 한 줄). 흐름을 쓰는 모델이 읽고, 흐름의 정의에는 들어가지 않는다.

### Changed

- 딸려 오는 프리셋 둘의 `description` 이 네 줄이 되었다: 용도, `Use when:`, `Not for:`, `Needs:`. 시작 화면에 줄마다 보인다.
- `Write the prompt from this` 와 `Write the goal from this` 를 누르고 화면을 떠나면 그 런도 끝난다. 전에는 받을 화면이 없어도 끝까지 돌았다.

### 알아 둘 것

- 모델이 쓴 단계의 프롬프트는 한두 줄이다. `Write the prompt from this` 로 다 쓰게 하거나 직접 쓴다.
- 내 프리셋도 `description` 이 있으면 모델이 고를 수 있다. 흐름을 저장한 프리셋에는 `description` 이 없어 고르지 않는다. 그 이름이 딸려 오는 것과 같으면 딸려 오는 것도 가려진다.

## [1.83.0] - 2027-01-01

> **끝까지 갈 수 없는 흐름은 만들 수도 돌릴 수도 없다.** 어느 단계도 보내지 않는 단계가 있거나(`No step sends the task to verify.`), 어느 단계에서 마지막 단계로 가는 길이 없으면
> (`From survey, plan, write there is no way to the last step.`) 그 문장으로 거절한다.
>
> **이미 만든 그런 흐름은 멈춘다.** Start 를 눌러도 곧 멈추고 `Stopped — No step sends the task to verify.` 라고 말한다. 화면과 기록은 그대로 열리고 Drop 과 Delete 도 된다.
> `flows/<이름>/flow.json` 의 `to` 를 손으로 고치면 다시 돌릴 수 있다.
>
> **이미 떠 있는 흐름은 흐름 인스턴스를 다시 띄워야 바뀐다.** `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에
> 그 흐름을 볼 때 새 판으로 띄운다. 그때까지 그런 흐름은 Stop 으로 멈춘다.

### Added

- 흐름의 길 검사 — 초안의 검사 줄, `Create flow`, Modify 의 `Save`, 프리셋 목록(그런 프리셋은 고를 수 없다), 배차 바퀴가 같은 판정 하나(`definition.problem`)를 쓴다.

### Changed

- 첫 화면의 흐름 이름, `+ New flow`, 초안의 `Open` 은 늘 같은 탭에 열린다.
- 첫 화면의 체크박스는 방에만 쓰고, 글이 `Open rooms in this page` 로 바뀌었다. 켜 둔 값은 그대로다.

### 알아 둘 것

- 같은 탭에서 흐름을 여는 동안에는 첫 화면이 없어 방의 알림도 없다. 알림을 받으려면 첫 화면을 다른 탭에 열어 둔다.
- 마지막 단계로 가는 길이 있는데도 모델이 되돌리기를 되풀이하는 것은 막지 않는다.

## [1.82.1] - 2027-01-01

### Fixed

- 프리셋 `wiki-builder` — wiki 를 적지 않고 만든 흐름에서 방들이 wiki 의 자리를 스스로 골라(흐름의 shared 폴더, 또는 다른 wiki 폴더) 쪽이 흩어졌다. 이제 그런 흐름의 방은 wiki 가 없다고
  보고하고 아무것도 쓰지 않는다.

### 알아 둘 것

- 이미 만든 흐름은 프리셋을 다시 읽지 않는다. 그런 흐름은 Modify 에서 `Wiki` 칸을 채우면 된다.
- 실측(Qwen4): wiki 가 없는 흐름 2건은 방 10개가 모두 보고만 했고, 쓴 쪽은 0 이고 shared 폴더는 비어 있었다. wiki 가 있는 흐름 1건은 쪽 2개와 index 를 wiki 에 썼고 shared 폴더는 비어 있었다.

## [1.82.0] - 2027-01-01

> **올리기 전에 열린 일을 Accept 하거나 Drop 하세요.** 글이나 폴더를 복사해 시작한 열린 일은 다음 방이 빈 폴더에서 시작하고, 저장소를 함께 쓰던 열린 일은 다음 방이 저장소를
> 모른다. Accept 한 일은 `Result:` 에 새 글이 뜬 뒤에 올린다. 1.81.0 에서 목표가 만든 일은 그대로 이어진다.
>
> **사람이 넣는 일도 흐름이 가진 git 사본에서 일한다.** `Files from` 은 폴더의 경로 하나다. 복사와 함께 쓰기를 고르는 칸이 없어졌고, 원본 폴더에는 아무것도 적지 않는다. 결과는 사본의
> 브랜치이고, 원본에 합치는 명령은 일 화면이 보인다.
>
> **git 저장소면 시작할 브랜치를 고른다.** 새 일에도, 목표에도 `Branch` 칸이 있다.
>
> **이미 떠 있는 흐름은 흐름 인스턴스를 다시 띄워야 바뀐다.** `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에
> 그 흐름을 볼 때 새 판으로 띄운다.

### Added

- 새 일과 목표의 `Branch` — 그 저장소의 로컬 브랜치들. 처음 값은 지금 checkout 한 것이다. 정의의 `goal` 의 `branch`(없으면 그때 checkout 한 것).
- 쓸 수 없는 폴더나 브랜치면 그 칸 아래에 빨간 까닭이 나오고 칸의 테두리가 빨개진다. 새 일은 거절되어도 적던 것이 그대로 남는다.
- 목표의 폴더나 브랜치를 쓸 수 없으면 `Create flow` 와 Modify 의 `Save` 도 같은 문장으로 거절한다 — 다른 칸만 고쳤을 때도 그렇다.
- 받아들인 일의 명령의 첫 줄에 `git switch <시작한 브랜치>`.

### Changed

- 명령 `flow new [<folder> <copy> <branch> <commit>] FILE`.
- `GET /api/folder` 는 `{path, repo}` 이고 `repo` 는 `{branch, commit, branches}` 다. 커밋이 없는 저장소는 409.
- 목표는 같은 폴더의 같은 브랜치에서 시작한 결과에서만 이어 간다. 브랜치를 바꾸면 그 브랜치의 지금 모습에서 새로 시작한다.
- 앞으로 다시 들어온 단계의 옛 방은 바로 지워진다. 그 방의 브랜치는 남는다.
- 빈 브랜치를 지우기 전에 사본에서 `git worktree prune` 을 부른다.
- 프리셋 `sw-improve`: 방의 폴더에 파일의 사본이 있을 때를 말하던 두 문장을 뺐다.

### Removed

- 일을 보드의 글에서 시작하기, 폴더를 복사해 글을 만들기, 사람의 저장소에 바로 브랜치를 만들기.
- 받아들인 일의 방이 보통 글이 되던 것, 바뀐 파일을 보는 화면과 `flow diff`, 명령 `flow result`.
- `POST /api/posts` 의 `clone_files`·`clone_folder`, `GET /api/posts/{id}/files`, `POST /api/posts/{id}/release`, 흐름 인스턴스의 `GET /api/case/<n>/folders`. 글을 복제하는 `Clone` 은 전과 같다.

### 알아 둘 것

- git 저장소면 커밋한 것만 온다 — 고치던 파일, `.env`, `node_modules` 는 오지 않는다. 그 밖의 폴더는 `.gitignore` 에 적힌 것까지 전부 온다.
- 꺼내지 않은 결과는 흐름을 지우면 사본과 함께 `.trash` 로 간다.
- 앞 판에서 복사하거나 함께 써서 만든 닫힌 일의 화면에는 파일과 저장소의 줄이 없다. 결과 글과 브랜치는 그대로 있다.

## [1.81.0] - 2027-01-01

> **목표의 폴더는 흐름이 가진 git 사본 하나로 쓴다.** 복사와 함께 쓰기를 고르는 칸이 없어졌다. 일이 그 폴더에서 시작할 때마다 지금 모습을 사본에 가져오고, 방마다 그
> 사본의 자기 브랜치에서 일한다. 원본 폴더에는 아무것도 적지 않고, 받아들인 일마다 글이 남던 것도 없어졌다. 결과를 원본에 합치는 명령은 일 화면이 보인다.
>
> **목표의 글도 모델이 다 써 준다.** 한두 줄을 적고 `Write the goal from this` 를 누른다. Modify 화면에서도 된다.
>
> **이미 떠 있는 흐름은 흐름 인스턴스를 다시 띄워야 바뀐다.** `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에
> 그 흐름을 볼 때 새 판으로 띄운다.

### Added

- 흐름 화면의 `Goal: …` 아래에 목표의 글 — 처음 세 줄까지 보이고 `Show all` 을 누르면 전부다. `/api/state` 의 `goal_text`.
- 새 흐름 화면과 Modify 화면의 `Goal` 에 `Write the goal from this`. Modify 화면의 모델 단계마다 `Write the prompt from this`, 맨 위에 `Prompt writer`(저장하지 않는다 —
  열 때마다 보드의 기본 서버·모델). 누르기 전의 글은 `Undo` 로 한 번 되돌린다.
- 목표의 일의 화면: 첫 줄에 사본과 원본, Accept 뒤에 결과를 원본으로 가져오는 명령.

### Changed

- 목표의 폴더가 git 저장소면 커밋한 것만 온다. 그 밖의 폴더면 그 안의 파일 전부로 사본에 커밋 하나를 만든다. 사본은 `flows/<이름>/repos/` 에 있다.
- 폴더를 가져오는 것은 모델에게 묻기 전이다(`Goal: copying the folder…`). 그동안과 커밋을 푸는 동안의 Stop 은 도는 git 을 바로 끝낸다.
- 명령 `flow goal WHY [<folder> <copy> <branch> <commit>] FILE`.
- 글을 써 주는 요청은 `POST /api/write-text` `{flow, target, writer}` → `{text}` 하나다.

### Removed

- 정의의 `goal` 의 `how`(`copy`·`share`)와 그 라디오. 적혀 있어도 읽지 않는다.
- `POST /api/draft/write-prompt`.
- 목표가 복사하는 폴더면 `Origin` 없이 `clone_folder` 를 받던 예외. 폴더에서 글 만들기는 언제나 `Origin` 이 있어야 한다.

### 알아 둘 것

- 1.80.0 에서 목표가 만든 일의 결과에서는 이어지지 않는다 — 다음 일은 폴더의 지금 모습에서 시작한다. 이어 가려면 그 결과를 먼저 폴더에 합친다.
- git 저장소가 아닌 폴더는 `.gitignore` 에 적힌 파일까지 전부 사본에 들어간다.
- 앞 일의 결과에서 시작하는 일은 그 뒤에 원본에서 바뀐 것을 보지 못한다.
- 사람이 넣는 일(`Files from`)의 복사와 함께 쓰기는 전과 같다.

## [1.80.0] - 2026-12-31

> **흐름에 목표를 적으면 흐름이 다음 일을 스스로 만든다.** 열린 일이 없을 때 목표의 모델이 기록과 폴더를 읽고 일 하나를 넣는다. 그 일은 앞서 목표가 만들고
> 사람이 받아들인 일의 결과에서 시작한다. 받을지는 지금처럼 사람이 정한다.
>
> **목표가 끝나면 흐름이 멈춘다(Stopped).** 목표에 닿았거나, Start 뒤로 정한 수만큼 만들었거나, 다음 일을 얻지 못했을 때다. 까닭은 흐름 화면 맨 위에 남고,
> Start 를 누르면 다시 센다. 목표가 없는 흐름은 전과 같다.
>
> **이미 떠 있는 흐름은 흐름 인스턴스를 다시 띄워야 바뀐다.** `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에
> 그 흐름을 볼 때 새 판으로 띄운다.

### Added

- 새 흐름 화면과 Modify 의 `Goal` 절 — 글, 모델, `Thinking`, `Tasks per Start`(기본 10), `Its tasks start from`(폴더, 비우면 빈 방), git 저장소면
  `Copy it for every room`·`Rooms share it`. 정의의 `goal` 이다.
- 흐름 화면 맨 위의 `Goal: …` 한 줄, 목표가 만든 일의 칩 `AI`, 일 화면의 `Written by AI. <까닭>`.
- `flow goal WHY [copy <post> <folder> | repo <folder> <branch> <commit>] FILE` — 흐름 인스턴스가 목표의 일을 넣는 명령. `/api/state` 의 `goal` 과 건의 `ai`.

### Changed

- 폴더에서 글 만들기(`clone_folder`)는 `Origin` 이 없어도, 어느 흐름의 목표가 복사해 쓰는 폴더면 받는다. 그 밖의 폴더는 전처럼 403 이다.
- 프리셋 `sw-improve` 는 일의 작업 사본을 셋 중 처음 맞는 것으로 잡는다: `STEP.md` 에 저장소 절(`The repository`)이 있으면 그 worktree, 방의 폴더에 사본이
  있으면 그 사본(git 저장소가 아니면 `git init` 과 첫 커밋부터), 아니면 전처럼 `$FLOW_SHARED` 아래의 worktree. 전에는 언제나 마지막 것이어서, 복사 방식으로 넣은
  일이 받은 사본을 쓰지 않았고 결과가 다음 일로 이어지지 않았다. 이미 만든 흐름과 저장해 둔 프리셋(감사가 쓴 `sw-improve-audit` 도)은 바뀌지 않는다.

### Fixed

- 감사가 도는 서버에서 wiki 정리가 `Rooms at once` 의 수를 넘겨 함께 시작하던 것 — 이미 도는 것을 먼저 센다. 자리가 없으면 기다린다.

### 알아 둘 것

- 마지막 일 뒤의 wiki 정리와 감사가 끝나야 멈춘다. 그동안 맨 위 줄은 벌써 `Press Start …` 라고 말하지만 버튼은 아직 `Stop` 이다.
- 함께 쓰는 저장소의 결과는 건의 브랜치로 남는다. 보드는 합치지 않고, 첫 일 뒤에 사람이 한 커밋은 다음 일에 들어가지 않는다.
- 복사 방식은 받아들인 일마다 글이 하나씩 남는다.
- 멈춘 흐름에 넣은 일은 Start 를 눌러야 돌고, 그 일이 닫히면 목표가 다시 묻는다.

## [1.79.2] - 2026-12-30

> **흐름을 Start 하면 그 흐름의 wiki 폴더가 생긴다.** 전에는 첫 메모가 만들었다. 그전에 도는 방은 없는 폴더를 안내받아, 다른 wiki 에 문서를 쓴 일이 있었다.
>
> **이미 떠 있는 흐름은 흐름 인스턴스를 다시 띄운 뒤, 흐름 화면에서 Stop 과 Start 를 한 번씩 눌러야 폴더가 생긴다.** `flows/<이름>/serve.json` 의
> `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다. wiki 폴더가 이미 있는 흐름은 할 일이 없다.

### Changed

- 흐름의 Start 는 `~/.agent-cli/wikis/<이름>/` 이 없으면 빈 폴더를 만든다. 있는 wiki 는 건드리지 않는다. 못 만들면 흐름은 그대로 가고 흐름 화면이
  `Could not make the wiki folder: <까닭>` 이라고 말한다.
- 그래서 첫 메모 전에도 wiki 가 Wiki 화면에 보이고 정리할 모델을 고를 수 있다. 고르기 전에는 흐름 화면이 고르라고 말한다(`Tidy it when a task closes` 를
  껐으면 말하지 않는다).
- 문서가 없는 채로 건이 닫히면 흐름 화면의 커밋 줄이 `Nothing to commit in <이름>: no page changed.` 다.
- Wiki 화면의 빈 글이 흐름의 wiki 는 Start 때 나타난다고 말한다.

### 알아 둘 것

- 이름을 잘못 적고 Start 하면 빈 wiki 가 남는다. Modify 로 이름을 바꿔도 남는다. 폴더를 지우면 없어진다.

## [1.79.1] - 2026-12-30

> **흐름의 `New task` 칸이 그 흐름의 가장 최근 건이 쓴 폴더로 채워진 채 열린다.** 둘째 일을 글만 적어 넣어도 같은 저장소에서 시작한다. 파일이 필요 없는 일이면
> `Nothing — rooms start empty` 를 고른다.
>
> **저장소를 함께 쓴 건이 닫히면 보드가 그 건의 빈 브랜치를 지운다.** 일을 넣을 때의 커밋 그대로인 것만이고, 커밋이 있는 브랜치와 그 밖의 것은 그대로다. 올린 뒤 첫
> 바퀴에는 전에 닫힌 건의 빈 브랜치도 지운다.
>
> **이미 떠 있는 흐름은 흐름 인스턴스를 다시 띄워야 바뀐다.** `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에
> 그 흐름을 볼 때 새 판으로 띄운다.

### Added

- 새 일 칸의 시작값 — 경로와 `Copy it for every room`·`Rooms share it`. 가장 최근 건이 폴더에서 시작하지 않았으면 빈 칸이다. 1.79.0 이하에서 폴더를 복사해 만든 건은
  폴더가 적혀 있지 않아 빈 칸이다.
- 닫힌 건의 빈 브랜치와, 지워진 방의 worktree 기록 지우기. 못 하면 흐름 화면이 까닭을 말하고 다시 하지 않는다.
- `flow new copy <post> <folder> FILE` — 글이 어느 폴더의 사본인지도 적는다. `/api/state` 의 `last_folder`.

### Changed

- 채워진 폴더는 폼에 손을 댈 때 본다. 그전의 줄은 `Filled in from the last task.` 다.
- 화면은 쓰는 중이거나 그려진 값에서 바꾼 칸이 있을 때만 다시 그리기를 멈춘다. 전에는 `Files from` 에서 무엇이든 고르면 멈췄다.
- 닫힌 건의 화면은 커밋이 있는 브랜치의 명령만 보인다. 결과에 커밋이 없으면 `Result: no commits to merge` 다.
- 프리셋 `wiki-builder` — 저장소 없이 들어온 일은 그렇다고 보고하고 아무것도 하지 않는다. 목차 줄의 모양을 글로 준다. 이미 만든 흐름은 바뀌지 않는다.

### 알아 둘 것

- 흐름을 지우면 열린 건의 브랜치는 비었어도 남는다.

## [1.79.0] - 2026-12-29

> **흐름이 사람 없이 끝날 수 있다.** 새 흐름의 마지막 카드에서 `You close the task` 를 끄면 마지막 모델 단계가 건을 닫는다. 켜 두면(시작값) 전과 같다.
>
> **흐름의 건이 닫힐 때마다 그 흐름의 wiki 가 커밋된다.** 이 일에는 agent-cli 10.199.0 이상이 있어야 한다. agent-cli 를 먼저 올리고 보드를 다시 시작한다.
> 더 낮으면 건은 그대로 닫히고 흐름 화면이 `Could not commit <wiki>: agent-cli 10.199.0 or newer is needed.` 라고 말한다. 나머지는 1.78.0 과 같다.
>
> **이미 떠 있는 흐름은 흐름 인스턴스를 다시 띄워야 바뀐다.** `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에
> 그 흐름을 볼 때 새 판으로 띄운다.

### Added

- 모델이 닫는 마지막 단계 — 그 방의 `flow accept FILE`. 건을 닫는 모델은 하나다. 결과는 닫은 방의 폴더나 브랜치이고, 저장소를 함께 쓰는 건은 브랜치가 있어야
  닫힌다. 버리기(`Drop the task`)는 언제나 사람이 할 수 있다.
- 건이 닫히면(누가 닫든, Accept 든 Drop 이든) `agent-cli wiki commit` 을 한 번 — 방을 지운 뒤, 정리하기 전에. 결과의 한 줄이 흐름 화면에 보인다.
- wiki 를 쓰는 흐름의 방은 `STEP.md` 에서 wiki 폴더의 자리를 읽는다.
- 프리셋 `wiki-builder` — git 저장소 하나의 wiki 에서 빠진 것, 낡은 것, 틀린 것을 찾아 쓰고 코드와 견주어 본 뒤 스스로 닫는다. 고른 뒤 `Wiki` 칸에 이름을 적는다.

### Changed

- 단계가 모자란 흐름의 문장은 `A flow has at least two steps.` 다.

### 알아 둘 것

- 마지막 단계가 모델인 흐름은 1.78.0 이하의 보드에서 맞지 않는 정의다.
- 두 모델 단계가 건을 주고받는 횟수에 상한이 없다. 끊는 것은 `Drop the task` 와 Stop 이다.
- 커밋은 그때 wiki 에 있는 바뀐 문서를 모두 담는다 — 같은 wiki 를 쓰는 다른 방이 쓰던 것도 그 건의 이름으로 담길 수 있다.

## [1.78.0] - 2026-12-28

> **보드가 뒤에서 모델에게 묻는 두 일(흐름의 감사, `Write the prompt from this`)이 같은 모양으로 돈다** — 일에 쓰는 도구만 켜고, 답은 모델이 쓴 파일에서 읽는다.
>
> **두 일을 쓰려면 이제 wiki 를 쓰지 않아도 agent-cli 10.198.1 이상이 있어야 한다.** agent-cli 를 먼저 올리고 보드를 다시 시작한다. 더 낮은 판에서는
> 두 일이 답을 얻지 못하고 그 까닭을 말한다. 나머지는 1.77.0 과 같다.
>
> **이미 떠 있는 흐름의 감사는 흐름 인스턴스를 다시 띄워야 바뀐다.** `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에
> 그 흐름을 볼 때 새 판으로 띄운다.

### Changed

- 감사는 `read_file`·`write_file`·`edit_file` 만, 프롬프트 작성은 `write_file` 만 켠다. 셸과 나머지 도구, 감사자(`--auditor`), wiki 는 환경이 켜 두었어도 끈다.
- 프롬프트 작성의 답은 모델이 쓴 `prompt.md` 다. 런의 끝내는 말에서 `Checked:` 두 줄을 떼던 처리는 없앴다. 턴 상한은 3 에서 5 로 늘었다.

## [1.77.0] - 2026-12-27

> **방들이 배운 것을 wiki 로 쌓고, 다음 방이 읽는다.** 글이나 흐름에 wiki 의 이름을 주면 그 방은 wiki 의 문서를 읽고 메모를 남긴다. 머리줄의 `Wiki` 에서
> 문서와 정리 기록을 보고, 모델을 골라 메모를 문서로 정리한다. 이름을 주지 않은 글과 흐름은 그대로다.
>
> **흐름의 메모는 건을 닫은 뒤에, 그 건에서 한 결정과 함께 정리된다** — 되돌린 까닭과 Drop 한 까닭을 정리하는 모델이 함께 읽는다.
>
> **wiki 를 쓰려면 agent-cli 10.198.1 이상이 있어야 한다.** agent-cli 를 먼저 올리고 보드를 다시 시작한다. 10.198.0 에서는 새 wiki 의 첫 정리가
> 목차에서 멈춘다. 그보다 낮거나 보드를 다시 시작하지 않았으면 wiki 를 적은 흐름의 새 방이
> 만들어지지 않고 `Bad knob value: unknown knob 'wiki'` 라고 말한다. wiki 를 쓰지 않으면 10.197.0 그대로 된다.
>
> **이미 떠 있는 흐름에서 쓰려면 흐름 인스턴스도 다시 띄운다.** 옛 인스턴스는 wiki 를 모른다. 흐름마다 `flows/<이름>/serve.json` 의 `pid` 를 끝내면
> (POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다. 방과 일은 남는다.

### Added

- Wiki 화면(`/wiki`) — 문서, 기다리는 메모, 정리 기록, 쓰는 흐름과 글. `Tidy with` 와 `Tidy now`(`agent-cli wiki tidy`, 30분까지).
- 흐름의 `wiki` 와 `tidy` — 새 흐름과 Modify 의 `Wiki` 칸과 `Tidy it when a task closes`(켜진 채로 시작). 건이 닫힐 때마다 한 번, 감사와 방보다
  먼저, 그 서버의 자리 하나로 정리한다. 프리셋에는 담지 않는다.
- 새 글과 복제의 `⚙ Advanced` 에 `Wiki` 칸 — 있는 이름을 고를 수 있고, 새 글은 이 브라우저에서 마지막에 만든 글의 이름으로 채워진다.

### Changed

- 글로 적는 노브는 agent-cli 의 표가 말하는 모양과 다르면 글을 만들 때 거절한다. 빈 값은 카드의 `⚙` 표에 `(default)` 로 보인다.
- 흐름을 지우면 닫힌 건의 wiki 메모는 다음 정리로 넘어가고, 아직 열린 건의 것은 버려진다. wiki 는 남는다.

### 알아 둘 것

- 열린 건의 메모는 그 건이 닫힐 때까지 다른 방이 읽지 못한다.
- 정리하는 동안 그 서버에서 흐름의 다음 방이 기다린다(`Rooms at once` 가 1 이면). 정리에는 방들과 같은 모델을 고르는 편이 안전하다 — 다른 모델이면 서버에
  둘이 올라갈 수 있다.
- wiki 를 지우는 버튼은 없다. `~/.agent-cli/wikis/<이름>/` 을 지운다.

## [1.76.1] - 2026-12-27

> **흐름의 화면이 가끔 `The flow instance did not start: … Address already in use` 로 열리지 않던 것을 고쳤다.** 보드가 고른 포트를 흐름 인스턴스가
> 잡기 전에 다른 보드나 흐름, 방이 먼저 잡으면 그랬다. 이제 인스턴스가 OS 에서 빈 포트를 받는다. agent-cli 는 바뀌지 않는다.
>
> 떠 있는 흐름 인스턴스는 다시 띄우지 않아도 된다(v1.76.0 보다 앞의 판에서 바로 올리면 v1.76.0 의 안내를 따른다).

### Fixed

- 흐름 인스턴스를 띄울 때의 포트 경합. 흐름 인스턴스의 포트는 이제 50000~60000 밖일 수 있다. 방의 포트는 그대로다.

## [1.76.0] - 2026-12-27

> **흐름의 단계마다 도구를 끌 수 있다.** 새 흐름과 Modify 의 모델 단계마다 `Tools off: …` 와 `Edit…` 가 있다. 끈 도구를 방이 부르면 그 자리에서
> 거절된다. 새로 더한 단계는 `ask` 를 끈 채로 시작한다. v1.72.0 의 `Rooms may ask you questions` 는 이것으로 바뀌어 없어졌다.
>
> **올린 뒤 단계마다 `ask` 를 꺼서 저장한다.** 이미 있는 흐름은 모든 도구가 켜진 것으로 읽혀서, 지금 있는 방까지 다시 물을 수 있게 된다. 흐름을 멈추고
> Modify 에서 모델 단계마다 `Edit…` 를 눌러 `ask` 를 끄고 저장한다(바꾼 것 없이는 저장되지 않는다). 이 판 전에 만든 내 프리셋·감사 프리셋에서 시작한
> 흐름도 같다.
>
> **agent-cli 10.197.0 이상이 있어야 한다.** agent-cli 를 먼저 올리고 **곧바로** 보드를 올려 다시 시작한다 — 그 사이에는 내려가 있는 방이 열리지 않을 수
> 있다(옛 보드가 없어진 옵션을 넘긴다). 그러지 않으면 흐름의 새 방이 만들어지지 않고 `Bad knob value: unknown knob 'tools_off'` 라고 말한다.
>
> **올릴 때 흐름 인스턴스도 다시 띄워야 한다.** 인스턴스는 보드를 내려도 계속 돌고, 옛 인스턴스는 새 방을 만들지 못한다(`unknown knob 'ask'`). 흐름마다
> `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다. 방과 일은 남는다.

### Added

- 모델 단계의 `tools_off` — 그 단계의 방에서 꺼 두는 도구 이름의 목록, 없으면 모두 켜짐. 고를 이름과 묶음은 agent-cli 의 노브 표에서 온다.
  프리셋도 이 값을 갖는다. `sw-improve` 의 모델 단계는 `ask` 를 끈다.
- 카드의 칩 `🧰 3 off` 와 `⚙` 표의 꺼진 도구 이름. 새 글의 `Advanced` 에는 쉼표로 적는 칸.

### Changed

- Modify 저장이 방의 꺼 둔 도구도 맞춘다. 다른 방만 내려갔다가 다시 뜬다(대화는 이어진다). 없는 도구 이름은 저장되지 않는다.
- Accept 로 보통 글이 된 방은 모든 도구가 켜진다.
- 감사가 쓰는 프리셋에는 흐름의 같은 이름의 모델 단계의 값이 들어간다. 감사가 더했거나 이름을 바꾼 단계는 `ask` 만 끈다.

### Removed

- 흐름의 열쇠 `ask` 와 체크박스 `Rooms may ask you questions`. 옛 정의에 남은 열쇠는 읽지 않는다.

### 알아 둘 것

- `shell` 은 끌 수 없다 — 방은 `flow send` 로 건을 보낸다. 그래서 `write_file`·`edit_file` 을 꺼도 방은 명령으로 파일을 바꿀 수 있다.

## [1.75.0] - 2026-12-27

> **흐름의 방들이 git 저장소 하나를 함께 쓸 수 있다.** 새 일의 `Files from` 에 저장소를 적으면 `Rooms share it — each on its own branch` 를 고를 수
> 있다. 복사하지 않고, 방마다 그 저장소의 자기 브랜치(`flow/<흐름>-<건>-<단계>-<참가자>`)에 커밋한다. 결과는 브랜치로 남고, 합치고 치우는 명령은
> 닫힌 건의 화면이 보인다. 보드는 git 을 실행하지 않는다. agent-cli 는 바뀌지 않는다.
>
> **올릴 때 흐름 인스턴스도 다시 띄워야 한다.** 옛 인스턴스의 폼에서는 폴더 고르기가 멈춘다. 흐름마다 `flows/<이름>/serve.json` 의 `pid` 를 끝내면
> (POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다. 방과 일은 남는다.
>
> **v1.74.0 으로 되돌리기 전에 저장소를 함께 쓰는 일을 끝내거나 그만둔다.** 옛 판은 저장소를 몰라 빈 방을 만든다.

### Added

- 새 일의 폼: git 저장소를 적으면 `Copy it for every room`(기본, 전과 같다)과 `Rooms share it — each on its own branch`.
- 저장소 건의 방의 `STEP.md` 에 `## The repository` — 브랜치의 이름과 worktree 를 만드는 명령, 투표 단계에는 다른 결과를 읽는 `git diff`.
- 건 화면에 저장소와 방마다의 브랜치. 닫힌 뒤에는 결과를 합치는 명령(Accept 뒤에만)과 나머지를 치우는 명령.
- 명령 `flow new repo <folder> FILE`. `GET /api/folder` 의 답에 `path`·`repo`.

### Changed

- 저장소 건의 방은 자기 브랜치를 만들기 전에는 `flow send` 를 할 수 없다.
- 흐름의 화면은 글자를 고르는 동안 다시 그려지지 않는다.
- 브라우저 시험의 보드도 진짜 보드처럼 열린 연결을 5 초까지만 기다린다 — 시험이 끝난 뒤 `cannot schedule new futures after shutdown` 이 찍히던 것.

## [1.74.0] - 2026-12-27

> **흐름의 방이 한 서버에서 동시에 몇 개까지 일하는지 정할 수 있다.** 지금까지는 한 서버에 하나였다. 새 흐름이나 Modify 화면의 `Rooms at once` 에
> 서버마다 적는다. 적지 않으면 1 이고 지금까지와 똑같다. agent-cli 는 바뀌지 않는다.
>
> **올릴 때 흐름 인스턴스도 다시 띄워야 한다.** 인스턴스는 보드를 내려도 계속 돌아서, 보드만 다시 띄우면 적은 수를 모르고 하나씩 돈다. 흐름마다
> `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다. 방과 일은 남는다.

### Added

- 흐름의 정의에 `at_once` — 서버 이름 → 1 이상의 정수(`{"omlx": 2}`), 없으면 1. 새 흐름과 Modify 에 그 흐름이 쓰는 서버마다 숫자 하나.

### Changed

- `waiting for omlx` 는 그 서버의 자리가 찼다는 뜻이다. 수가 1 이면 전과 같다.
- `Save as preset` 은 이 수도 뺀다(컴퓨터마다 다른 값이다).

### 알아 둘 것

- 한 번에 일 하나는 그대로다. 그래서 모델이 여럿인 단계와 감사에서만 효과가 있다. 감사도 하나로 센다.
- 흐름마다 센다. 두 흐름이 같은 서버에 2 씩이면 넷이 돌 수 있다. 사람이 방에 직접 말을 걸면 적은 수를 넘을 수 있다.
- 서버가 그만큼 감당하는지는 보드가 재지 않는다.

## [1.73.0] - 2026-12-27

> **보드가 모델에게 한 번 묻는 길이 하나가 되었다.** 새 흐름의 `Write the prompt from this` 와 흐름의 감사가 같은 코드로 `agent-cli run` 을
> 돌린다. 감사가 모델에게 주는 것은 바뀌지 않는다. agent-cli 는 바뀌지 않는다.
>
> **올릴 때 흐름 인스턴스도 다시 띄워야 한다.** 인스턴스는 보드를 내려도 계속 돌아서, 보드만 다시 띄우면 감사의 고침이 들지 않는다. 흐름마다
> `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다. 방과 일은 남는다.

### Fixed

- 감사가 막 시작할 때 흐름 인스턴스가 끝나면 그 런과 임시 폴더가 남던 것. 인스턴스가 끝나기 시작한 뒤에는 새 감사가 뜨지 않는다.
- 프롬프트를 쓰는 중에 보드를 `kill` 로 끝내면 그 런과 임시 폴더가 남던 것.
- 프롬프트 쓰기가 보드의 환경 `AGENT_CLI_AUTO_APPROVE` 를 따라 자동 승인으로 돌 수 있던 것. 이제 감사처럼 늘 끈다.

### Changed

- 프롬프트를 쓰는 중에 보드를 Ctrl+C 로 끝내면 약 5 초 걸린다(전에는 곧바로). 런이 정리에 시간을 쓰면 최대 10 초 더 걸린다.
- 프롬프트 쓰기가 실패했을 때의 문장이 한 모양이 된다: `The model gave no prompt: <까닭>.` 까닭은 `it did not finish in 300 seconds`,
  `agent-cli could not start: …`, `there is no answer (agent-cli exit 1: …)`, `the answer is empty`.
- 300 초를 넘긴 프롬프트 쓰기는 곧바로 죽이지 않고 끝내라고 한 뒤 최대 10 초 기다린다.
- agent-cli 를 띄우지 못한 감사는 그 바퀴에 `Auditing…` 이 잠깐 보일 수 있다. 임시 폴더를 만들지 못하면 실패한 감사로 적는다.

## [1.72.0] - 2026-12-27

> **흐름의 방은 이제 사람에게 묻지 않는다.** 정할 것이 남으면 그럴듯한 기본값을 골라 일하고 무엇을 가정했는지 적는다. 묻게 하려면 새 흐름이나
> Modify 화면에서 `Rooms may ask you questions` 를 켠다. 보통 글은 바뀌지 않는다.
>
> **agent-cli 10.195.0 이상이 있어야 한다.** agent-cli 를 먼저 올리고 보드를 다시 시작한다. 그러지 않으면 흐름의 새 방이 만들어지지 않고 흐름의 문장이
> `Bad knob value: unknown knob 'ask'` 라고 말한다.
>
> **올릴 때 흐름 인스턴스도 다시 띄워야 한다.** 인스턴스는 보드를 내려도 계속 돌아서, 보드만 다시 띄우면 새 방이 여전히 물을 수 있다. 흐름마다
> `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다. 방과 일은 남는다.

### Added

- 흐름의 정의에 `ask`(true·false, 없으면 false) — 그 흐름의 모든 방의 노브 `ask`. 새 흐름과 Modify 에 체크박스 하나. 프리셋도 이 값을 갖고, 감사가 쓰는
  프리셋에는 흐름의 값이 들어간다.

### Changed

- 흐름의 새 방은 물을 수 없다.
- Modify 저장이 방의 `ask` 도 맞춘다. 이 판 전에 만든 방은 물을 수 있는 방이라, 다른 것을 고쳐 저장할 때 함께 내려갔다가 막힌 채로 다시 뜬다(대화는
  이어진다). 바꾼 것이 없으면 저장되지 않는다.
- Accept 로 보통 글이 된 방은 다시 물을 수 있다.

## [1.71.0] - 2026-12-26

> **흐름의 일을 이 컴퓨터의 폴더에서 시작할 수 있다.** 새 일의 `Files from` 에 폴더를 적으면 보드가 그 폴더를 복사해 보통 글 하나를
> 만들고, 일은 그 글에서 시작한다. 그 글은 일이 끝나도 남는다. 새 흐름 화면에서는 초안을 바로 버리고 프리셋을 다시 고를 수 있다.
> agent-cli 는 바뀌지 않는다.
>
> **올릴 때 흐름 인스턴스도 다시 띄워야 한다.** 인스턴스는 보드를 내려도 계속 돌아서, 보드만 다시 띄우면 옛 폼이 보인다(그 폼은
> 그대로 돈다). 흐름마다 `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로
> 띄운다. 방과 일은 남는다.

### Added

- `Files from` 의 `A folder on this computer…` — 경로를 적으면 파일 수와 크기를 보이고, `Add task` 를 누르면 복사가 끝난 뒤에 일이
  생긴다(`Copying files… 43%`). 못 쓰는 폴더면 그 자리에서 한 문장으로 말한다.
- 새 흐름 화면의 `Discard` — 화면 안에서 한 번 묻고, 버리면 곧바로 시작 화면이 나온다.
- API: `GET /api/folder?path=…`, `POST /api/posts` 의 `clone_folder`(브라우저의 요청만).

### Changed

- 새 일 폼의 `Start from` 이 `Files from` 으로, `Empty room` 이 `Nothing — rooms start empty` 로 바뀐다. 고른 것마다 무엇이 방에
  복사되는지 한 줄로 말한다.

### 알아 둘 것

- 보드의 자료 폴더와 겹치는 폴더는 받지 않는다. 보드를 자료 폴더의 기본값(`./data`)으로 저장소 안에서 띄웠다면 그 저장소는 고를 수
  없다 — 다른 자리의 clone 을 고른다.
- git worktree 와 submodule(맨 위의 `.git` 이 파일)은 받지 않는다. 사본의 커밋이 원본 저장소로 가기 때문이다.
- 맨 위의 `.agent-cli` 만 빼고 전부 복사한다(`.env`·`node_modules` 도). 크기 상한은 없다. 복사하는 동안 화면을 떠나면 글은 남고 일은
  생기지 않는다.

## [1.70.0] - 2026-12-26

> **흐름을 감사하는 모델을 둘 수 있다.** 흐름에 `Auditor` 를 고르면, 사람이 결정할 때마다(Accept·Drop·되돌리기·Pick·의견) 그 모델이
> 기록을 읽고 고친 흐름을 프리셋 `<흐름 이름>-audit` 으로 쓴다. 흐름 자신은 바뀌지 않는다 — 쓸지는 사람이 새 흐름의 시작
> 화면에서 정한다. 고르지 않은 흐름은 지금까지와 똑같다. agent-cli 는 바뀌지 않는다.
>
> **올릴 때 흐름 인스턴스도 다시 띄워야 한다.** 인스턴스는 보드를 내려도 계속 돌아서, 보드만 다시 띄우면 옛 판이 남아 감사가 돌지
> 않는다. 흐름마다 `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다.
> 방과 일은 남는다.

### Added

- 새 흐름과 Modify 화면의 `Auditor`(첫 항목 `No auditor`)와 `Thinking`. 정의의 열쇠는 `auditor`. 고른 흐름의 이름은 34자까지다.
- 흐름 화면: 도는 동안 `Auditing…`, 끝나면 `Audit: preset <이름>-audit updated 12-26 14:03.` 또는
  `The last audit gave no flow definition: <까닭>.`
- 시작 화면의 감사 프리셋에 `Audit report` — 보고 글과 `Why the steps changed`(바꾼 단계마다의 까닭).

### Changed

- `Save as preset` 은 감사 모델도 뺀다.

### 알아 둘 것

- 감사 모델의 서버는 감사하는 동안 그 흐름의 방에 쓰이지 않는다. 같은 서버를 쓰면 다음 방은 감사가 끝난 뒤에 깨어난다(감사 한 번은
  많아야 600 초).
- 통과하지 못한 감사는 앞선 프리셋을 건드리지 않는다. 그 기록은 다음 결정 뒤의 감사가 읽는다. Stop 은 도는 감사도 끝낸다.
- 프리셋은 감사마다 덮어쓴다. 손으로 고친 것을 남기려면 다른 이름으로 옮겨 둔다. 자세한 것은 [FLOW.md](docs/FLOW.md) "감사".

## [1.69.0] - 2026-12-26

> **보내지 않고 끝난 방을 한 번 다시 깨운다.** 방이 일을 다 하고도 `flow send`(투표면 `flow vote`) 없이 런을 끝내면 지금까지는 곧바로
> 사람을 기다렸다. 이제 흐름이 한 번 더 깨우고, 그래도 내지 않으면 지금처럼 `Ended without sending` 이다. 흐름의 정의와 일은
> 그대로 쓴다. agent-cli 는 바뀌지 않는다.
>
> **올릴 때 흐름 인스턴스도 다시 띄워야 한다.** 인스턴스는 보드를 내려도 계속 돌아서, 보드만 다시 띄우면 옛 규칙이 남는다. 흐름마다
> `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다. 방과 일은 남는다.

### Changed

- 명세 7-4 "보내지 않고 끝난 방은 다시 깨우지 않는다" 가 "한 번만 다시 깨운다" 로 바뀐다. 결과든 표든 같고, 할 일 하나에 한 번이다.
  흐름의 문장은 `Woke #3 build B again`. 다시 깨우는 말은
  ``The last cycle ended without sending. If work is left, finish it; then run `flow next` and end the cycle as it says.``
- 내려가 있는 방은 띄운 뒤에 깨운다. 띄운 것은 세지 않는다.

### 알아 둘 것

- 정말 내지 못하는 방이 사람에게 보이기까지 한 유예(10 초)와 한 런만큼 늦어진다. 그동안 `need you` 에 세지 않고 칩도 없다.
- 방 화면의 ■ 로 처음 깨운 런을 멈춰도 내지 않고 끝난 것이라 한 번 다시 깨운다. 흐름을 멈추려면 Stop 이다.

## [1.68.0] - 2026-12-26

> **흐름의 방이 무엇을 바꿨는지 볼 수 있다.** 건 화면에서 방마다 바뀐 파일과 그 줄을 보고, 방 안의 모델은 `flow diff` 로 본다.
> 글에서 시작한 건(`Start from`)에만 있다. 비교하는 것은 언제나 **시작한 글의 지금 모습**과 그 방의 폴더다. 빈 방에서 시작한 건은
> 지금까지와 똑같고, v1.67.0 의 흐름과 일은 그대로 쓴다. agent-cli 는 바뀌지 않는다.
>
> **올릴 때 흐름 인스턴스도 다시 띄워야 한다.** 인스턴스는 보드를 내려도 계속 돌아서, 보드만 다시 띄우면 옛 판이 남는다. 그동안
> 건 화면에는 새 줄이 없고 `flow diff` 는 `the flow's instance is from an older version and cannot compare` 로 거절한다. 흐름마다
> `flows/<이름>/serve.json` 의 `pid` 를 끝내면(POSIX 는 `kill <pid>`) 보드가 다음에 그 흐름을 볼 때 새 판으로 띄운다. 방과 일은 남는다.

### Added

- 건 화면에 방마다 `build — changed files`(지금의 폴더인 방은 끝에 `· files now`). 누르면 `build — 4 files changed` 와 파일마다
  종류와 `+12 −3`, 파일을 누르면 그 차이. 시작한 글이 지워졌으면 `The starting post is gone — no comparison.`
- 방 안의 명령 `flow diff [<model>] [FILE]` — 바뀐 파일의 목록, 파일을 적으면 그 차이. 같은 단계의 다른 모델의 것은 결과를 모으는 동안
  (고치는 바퀴 포함)에는 거절하고, 표를 내는 동안에는 보인다 — `flow show` 와 같은 판정이다.
- 글에서 시작한 건의 `STEP.md` 에 `flow diff` 를 알리는 한 줄. 투표 단계에서는 다른 모델의 것을 보는 법도 말한다.
- API: 흐름 인스턴스의 `GET /api/case/<n>/folders`(시작한 글과 방들의 작업 폴더) — `flow diff` 가 묻는다.

### 알아 둘 것

- 일을 시작한 뒤 그 글을 고치면 그것도 차이에 섞인다. 화면과 명령의 첫 줄이 `Compared with the post "<제목>" as it is now.` 라고 말한다.
- 시작한 글과 비교하므로 뒤 단계의 차이에는 앞 단계가 바꾼 것도 들어 있다.
- `.git`·`__pycache__`·`node_modules`·`.venv` 같은 폴더는 `__pycache__/ (38 files)` 한 줄로 접는다. 맨 위의 `.agent-cli/`·`STEP.md`·`tmp/` 는
  뺀다. 2 MB 를 넘는 파일과 글자가 아닌 파일은 줄을 비교하지 않고, 한 번에 500 줄까지 보인다. 실행 권한만 바뀐 것은 나오지
  않는다 — [FLOW.md](docs/FLOW.md) "바뀐 파일 보기".

## [1.67.0] - 2026-12-26

> **흐름의 일을 보드의 글에서 시작할 수 있다.** 방마다 그 글의 작업 폴더의 복사본에서 일하고, 고친 파일이 다음 단계로 넘어가며,
> Accept 하면 마지막 파일이 든 방이 새 글이 된다. 고른 글은 바뀌지 않는다. 글을 고르지 않은 일은 지금까지와 똑같고, v1.66.0 의
> 흐름과 일은 그대로 쓴다. agent-cli 는 바뀌지 않는다.

### Added

- 흐름 화면의 `New task` 에 `Start from` — 보드의 보통 글을 고른다(그대로 두면 `Empty room`). 고르면 방마다 복사될 양을 보인다 —
  `1,204 files · 38 MB — copied for every room of this task`. 명령은 `flow new <post> FILE`.
- 파일을 넘기는 것은 모델이 하나인 단계의 방, 투표 단계에서는 넘어간 결과를 낸 모델의 방이다. 머지 단계와 사람 단계는 글만 넘긴다.
  단계에 앞으로 들어오면 새 복사본에서 새 대화로 시작하고, 뒤로 되돌아오면 있던 방이 이어 간다.
- 복사하는 동안의 문장 `Copying files for #3 build B`. 실패하면 까닭을 말하고, Start 를 다시 누르거나 10 분이 지나야 다시 한다.
- 건 화면에 `Started from: <글>`, `Files now: design/B`, Accept 뒤 `Result: <새 글>`. 새 글의 제목은 일의 제목이고, 그 방의 대화가 남고,
  자동 승인은 꺼진다.
- API: 새 글의 `clone_files`(대화만 빼고 전부 복제), `GET /api/posts/{id}/files`(그 수와 크기), `POST /api/posts/{id}/release`(흐름의 방을
  보통 글로).

### Changed

- 사람이 하는 복제(`📋 Clone`)도 프로젝트의 `web.json`·`status.json`·`instance.log`·`schedules.json`·`schedule-log.jsonl`·`session.lock` 을
  복사하고 파일 수와 크기에 센다. 지금까지는 어느 폴더에 있든 말없이 빠졌다. 이제 이 이름들은 방의 상태가 있는 `.agent-cli/` 아래에서만
  뺀다.

### 알려진 한계

- 방마다 폴더를 통째로 복사한다. 큰 폴더는 그만큼 시간과 디스크를 쓴다.
- 고른 글의 폴더에 밖을 가리키는 링크가 있으면 모든 방이 그 너머의 같은 실제 폴더에 쓴다. git worktree 폴더의 커밋도 원래 저장소로
  간다 — [FLOW.md](docs/FLOW.md) "글에서 시작한 건".

## [1.66.0] - 2026-12-25

> **모델이 여럿인 단계가 투표로 끝날 수 있다.** 모두 결과를 내고, 모두 서로의 결과를 읽고 표를 낸다. 모든 표가 한 결과에 가면 그
> 결과가 다음 단계로 가고, 갈리면 지적된 것을 고쳐 다시 낸다. 머지로 끝나는 단계와 모델이 하나인 단계의 동작은 그대로이고,
> v1.65.0 의 흐름은 고치지 않고 쓴다. agent-cli 는 바뀌지 않는다.

### Added

- 새 흐름과 흐름 고치기의 `Ends by` 에 `Vote` — `Rounds`(1~10, 기본 10)가 바퀴의 상한이다. 한 바퀴에 모델마다 두 번 일하므로 한 건이
  많게는 `Rounds × 모델 수 × 2` 번의 런이다. 정의로는 `"ends": "vote"`, `"rounds": 10`.
- 방의 명령 `flow vote <model> FILE`. 모두 결과를 내기 전에는 받지 않는다. 표도 결과처럼 모두 낼 때까지 방끼리 보이지 않는다
  (사람은 본다).
- 상한까지 표가 모이지 않으면 그 건은 멈추고 `Waiting for your pick: #3 design` — 건 화면의 `Pick B` 로 고르면 그 결과가 간다. 다른
  건은 계속 진행한다. 상한 전에는 명령 `flow pick <model>` 로 끝낼 수 있다(화면에는 버튼이 없다).
- 건 화면의 맨 위에 투표가 어떻게 되었는지 한 문장 — `Vote finished in round 3 — Recommended: A (3 of 3).`, 도는 중이면
  `Round 2 of 4 — voting.`
- 건 화면의 `Votes at <step>` — 결과마다 득표와 `Recommended`, 바퀴마다 누가 누구에게 냈는지와 결과 한 줄(`Round 1: split 2–1 →
  round 2`), 마지막 표의 글. 흐름 화면의 한 줄에는
  바퀴가 붙는다 — `round 2 of 10 · voting · A voted · B working · C waiting`.

### Changed

- 흐름의 문장은 도는 것과 사람을 기다리는 것을 함께 말한다 — `A room is working: #2 design B · Waiting for you: 1 task(s)`. 전에는
  방이 일하는 동안 사람을 기다리는 건과 내지 않고 끝난 방(`Ended without sending: #1 write`)이 가려졌다. 흐름 화면의 그런 건에는 칩 `waiting for you` 가 붙는다.
- 흐름 고치기에서 끝내는 법을 바꾸는 것은 모델 수처럼 그 단계에 건이 없을 때만 된다.

### 알려진 한계

- 투표로 끝나는 단계의 모델에는 `Angle` 을 둘 수 없다 — 저마다 다른 기준으로 보면 표가 모이지 않는다. 관점은 머지에 쓴다.
- 다음 단계로 가는 것은 글이다(파일은 가지 않는다). 설계안·계획·검토처럼 글로 된 결과를 고르는 데 쓴다.

## [1.65.0] - 2026-12-25

> **흐름의 한 단계에 모델을 여럿 둘 수 있다.** 저마다 자기 방에서 다른 관점으로 같은 일을 하고, 모두 보내면 그 글이 전부
> 다음 단계로 간다. 모델이 하나인 단계의 동작은 그대로다. agent-cli 는 바뀌지 않는다.
>
> **올리기 전에: v1.64.0 이하의 흐름은 새 판에서 돌지 않고 화면도 열리지 않는다.** 정의의 모양이 바뀌었고 옛 모양은 읽지
> 않는다. 목록에는 `Step 1 (…) needs at least one model.` 로 남고, 건·글·공용 폴더·방은 지워지지 않는다. 돌던 일을 끝내고
> `Delete flow…` 한 뒤 새로 만들거나, `flow.json` 을 손으로 옮긴다 — [FLOW.md](docs/FLOW.md) "옛 흐름 옮기기". 내 프리셋도 같다.

### Added

- 새 흐름과 흐름 고치기의 모델 단계에 `+ Add model` — 둘 이상이면 줄마다 `A`·`B`·`C`… 와 `Angle`(그 모델이 볼 관점)·✕ 가 있고
  `Ends by: Merge` 가 보인다. 갈 곳은 하나다. 그림에는 이름 밑에 `3 models · merge`.
- 그런 단계에서는 모델마다 방이 하나다. 서버가 다르면 함께, 같으면 차례로 일하고, 다른 건은 그 단계가 끝난 뒤에 시작한다.
  모두 보내기 전에는 서로의 글이 방에 보이지 않는다(사람은 본다). 보내지 않고 끝난 모델이 있으면 나머지는 계속하고 건은 그
  단계에 머문다.
- 흐름 화면의 건 밑과 건 화면에 모델마다 지금 무엇을 하는지 한 줄 — `A sent · B working · C waiting for omlx`.

### Changed

- 흐름의 정의(`flow.json`): 모델 단계의 `endpoint`·`model`·`thinking` 은 `models` 목록의 한 줄이 된다. 둘 이상이면
  `"ends": "merge"`. 프리셋과 초안도 같다.
- 흐름의 방의 소속(글의 `flow`)에 `entrant` 가 더해지고, 방은 환경 값 `FLOW_ENTRANT` 를 받는다.
- 흐름 고치기에서 모델을 더하거나 빼는 것은 그 단계에 건이 없을 때만 된다.

## [1.64.1] - 2026-12-25

> **짧은 요청이 끝난 것도 알리고, 보드를 보고 있을 때는 토스트로 알린다.** agent-cli 는 바뀌지 않는다.

### Changed

- 종의 켜짐과 꺼짐이 한눈에 구별된다 — 꺼짐은 🔕, 켜짐은 강조색 바탕과 테두리의 🔔. 전에는 색의 유무만 달랐다.
- 종을 켠 채 보드 탭을 보고 있으면 브라우저 알림 대신 화면 아래의 토스트가 뜬다 — `Finished: <주제>`,
  `Needs your reply: <주제>`. 전에는 아무것도 뜨지 않았다.

### Fixed

- 보드가 방의 상태를 두 번 읽는 사이에 시작하고 끝난 짧은 런이 `Finished` 를 내지 않던 것 — 이제 바뀐 마지막 요청 시각으로
  안다. 메일(에이전트의 회신·모니터·끝난 백그라운드 작업)이 연 짧은 런은 그 시각을 바꾸지 않아 여전히 알리지 않는다.

## [1.64.0] - 2026-12-25

> **방이 답을 기다리거나 일을 끝내면 보드가 알린다.** 탭 제목의 숫자는 언제나, 브라우저 알림은 🔔 를 켜면 뜬다.
> 알림은 agent-cli 에 아무것도 요구하지 않는다. 노브의 범위 검사는 agent-cli 10.194.0 과 짝이다.

### Added

- 탭 제목에 답을 기다리는 방의 수가 보인다 — `(2) agent-board`.
- 헤더의 🔔 를 켜면, 보드 탭을 보고 있지 않을 때 방이 답을 기다리기 시작하거나(`Needs your reply`) 일하던 방이 끝나고
  5초가 지나면(`Finished`) 브라우저 알림이 뜬다. 기본은 꺼짐이고 브라우저마다 기억한다. 브라우저가 HTTPS 와 localhost 에서만
  허락하므로 평문 LAN 주소에서는 제목의 숫자만 된다. 보드가 방의 상태를 두 번 읽는 사이에 시작하고 끝난 짧은 런은
  `Finished` 를 내지 않는다. 백그라운드 작업은 `Finished` 를 미루지 않고, 남아 있으면 본문이 수를 말한다
  (`Finished · 2 jobs still running`).

### Changed

- 스트림을 놓은 숨은 보드 탭은 15초마다 목록을 받아 온다 — 그 탭에서도 숫자와 알림이 나온다. 그래서 15초까지 늦고,
  브라우저가 오래 숨은 탭의 타이머를 늦추면 1분 남짓까지 늦는다. 스트림을 놓는 규칙은 그대로다.
- 새 글과 복제는 범위 밖의 노브(예: `temperature` 3, 무진전 한도 `30`)를 이유와 함께 거절한다 — agent-cli 10.194.0 부터는 그런 값으로
  방이 뜨지 않는다. 범위는 agent-cli 의 노브 표에서 읽으므로, 범위를 내지 않는 낮은 agent-cli 에서는 전과 같다.

## [1.63.1] - 2026-12-25

> **대화가 긴 방이 많아도 목록이 보드를 붙잡지 않는다.** 화면에 보이는 값은 그대로다. agent-cli 는 바뀌지 않는다.

### Fixed

- 글 목록은 방마다 마지막 질의 하나를 찾으려고 대화 기록(`history.jsonl`) 전체를 읽었고, 그동안 보드의 다른 요청이
  기다렸다. 이제 기록의 끝에서부터 읽어 마지막 질의에서 멈추고(40 MB 기록에서 약 41 ms → 0.05 ms, 질의가 끝에 있을 때),
  목록의 행은 이벤트 루프 밖에서 만든다. 기록에 깨진 글자가 있어도 목록이 500 이 되지 않는다.
- 실시간 갱신의 스캔이 실패하면 아무 기록도 남지 않던 것 — 이제 까닭을 보드의 콘솔에 남긴다. 같은 예외는 스캔이 다시
  성공할 때까지 한 번만 적는다.

### Removed

- 부르는 곳이 없던 내부 함수 `sessions.last_query`·`sessions.status`·`Store.force_active_posts`.

## [1.63.0] - 2026-12-25

> **admin 의 모델 화면이 `supports_grammar` 가 쓰이지 않는 방언을 보인다.** agent-cli v10.193.0 이상에서 보인다 — 그
> 미만이면 전과 같은 화면이고, 올리는 순서는 상관없다.

### Changed

- 서버가 호출을 파싱하는 방언(`native_fc`)에는 디코딩 문법이 없어 `supports_grammar` 가 쓰이지 않는데, 화면은 쓰이는
  값처럼 보였다. 이제 모델 편집 폼에서 그런 방언을 고르면 칸이 흐려지고 아래에 `Not used with native_fc — the server
  parses tool calls` 가 보이며, 모델 표의 grammar 칸은 `–` 와 같은 툴팁이다. 값은 지우지 않고 그대로 저장한다 — 방언을
  바꾸면 다시 쓰인다.

## [1.62.2] - 2026-12-25

> **보드가 바쁠 때 있는 글이 없다고 읽히거나 다른 글과 섞이지 않는다 (Python 3.12 이상).** `board.db` 와 agent-cli 는
> 바뀌지 않는다.

### Fixed

- 보드는 SQLite 연결 하나를 여러 스레드가 함께 쓴다. Python 3.12 이상에서는 한 스레드가 읽는 도중에 다른 스레드의 질의가
  끼어들어, 있는 글이 없다고 읽히거나 다른 글이 대신 오거나 `InterfaceError` 가 났다. 이제 `Store` 의 호출은 모두 락 하나
  안에서 실행·읽기·커밋을 끝낸다. 복제가 "글이 지워졌다"로 잘못 읽고 되돌려질 수 있던 길도 이것으로 닫힌다.

## [1.62.1] - 2026-12-24

> **같은 초에 연 두 방이 모두 열린다 — 세션 번호는 그 글의 작업 폴더 안에서만 뜻이 있다.** `board.db` 는 보드가 뜰 때
> 한 번 새 모양으로 바뀐다(글의 값은 그대로). agent-cli 는 바뀌지 않는다.

### Fixed

- 방 둘을 같은 초에 처음 열면 둘째 Open 이 500(`UNIQUE constraint failed: posts.session_id`)이던 것. agent-cli 의 세션
  번호는 만든 시각(초)이고 겹침은 그 작업 폴더 안에서만 피하는데, 보드가 보드 전체에서 유일하다고 못박고 있었다.

### Changed

- `posts.session_id` 에 유일 조건이 없다. 조건이 있는 옛 DB 는 표를 새로 만들어 옮긴다 — 한 트랜잭션이라 도중에
  실패하면 옛 그대로다.
- 복제한 대화의 세션 번호를 적지 못하면(DB 오류) 복제가 실패하고 롤백되며 사유가 나온다. 전에는 알리지 않고 새 대화로
  시작했다.

### Removed

- 옛 DB 에 남아 있던 읽지 않는 열 `directive`(v1.6.0 부터)·`model_id`(v1.36.0 부터, 값은 `knobs` 로 옮긴 뒤)는 옮길 때
  버린다.

## [1.62.0] - 2026-12-23

> **탭을 많이 열어도 멈추지 않는다 — 다른 탭이 열릴 때 숨어 있는 탭은 스트림을 놓는다.** v1.62.0 은 **agent-cli
> v10.191.0 이상과 짝**이다(agent-cli 를 먼저 올릴 것): 그보다 낮은 방 페이지는 스트림을 놓지 않는데 가드는 없어졌다 —
> 보드와 방 탭의 합이 6이면 경고 없이 멈춘다.

### Changed

- 보드 탭은 뜰 때 같은 주소의 다른 탭에 알리고, 숨어 있을 때 그 알림을 받으면 `/api/events` 를 닫는다. 다시 보이면 붙어
  목록을 다시 읽는다. 세지 않으므로 보드 1 + 방 4 의 상한이 없어졌고, URL 직접 입력·탭 복제·탭 복원에도 같은 규칙이다.

### Removed

- 탭 가드(v1.14.0): 열기 전에 탭을 세어 4개면 경고, 5개면 거절하던 것과 그 토스트, `GET /api/gateway`(가드만 썼다).
  이 글의 방 탭이 이미 있으면 그 탭을 다시 쓰는 것은 그대로다.

## [1.61.9] - 2026-12-23

> **방·흐름으로 넘기는 연결 — Windows 보드 콘솔의 연결 리셋 기록.** 요청은 전과 같이 처리된다. agent-cli 는 바뀌지 않는다.

### Fixed

- Windows 보드 콘솔에 `Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)` /
  `ConnectionResetError: [WinError 10054]` 가 찍히던 것(요청은 정상, VM 확인). 까닭은 둘이다:
  - 보드가 방으로 쓴 연결을 보관했다 — 방이 쉰 연결을 먼저 닫고(VM 실측 약 5분 뒤) 보드는 다음에 풀을 쓸 때에야 낡은
    연결을 닫아, 방이 닫은 지 약 2분이 넘었으면 닫는 순간 리셋이 났다. 이제 보드는 방·흐름으로 가는 연결을 보관하지 않는다(응답이 끝나면
    보드가 먼저 닫는다 — `router.proxy_client`, 방과 흐름 화면이 같은 설정).
  - 본문 없는 GET 도 `Transfer-Encoding: chunked` 본문을 붙여 흐름 인스턴스로 보냈다 — 흐름 인스턴스는 그 끝 표시를
    읽지 않고 닫았다. 이제 본문은 들어온 요청에 있을 때만(`content-length`·`transfer-encoding` 헤더) 넘긴다.
- 테스트 `test_proxy_connections`(두 OS): 방·흐름 모두 GET 에 본문 헤더가 없고 POST 본문은 그대로, 요청마다 다른 연결.

## [1.61.8] - 2026-12-21

> **Windows 4단계 — 남은 작은 수정 넷.** Linux·macOS 의 동작은 바뀌지 않는다. 보드는 아직 Windows 를 공식 지원하지 않는다.
> agent-cli 는 바뀌지 않는다.

### Fixed

- `scripts/migrate_short_post_ids.py` 가 Windows 에서 `--help` 와 마른 실행의 출력에서 `UnicodeEncodeError`(cp949 에
  없는 `—`)로 죽던 것(VM 확인) — 맨 앞에서 `osdep.utf8_stdio()` 를 부른다(세 번째 진입점, 보드·흐름 엔진과 같다).
- 시험: `test_packaging` 의 기대 경로를 `/` 로(wheel 안의 이름), `test_session_schedules` 의 spawn 시험이 앞선 시험이
  채운 버전 기억에 기대던 것(홀로 돌리면 Linux·macOS 에서도 실패했다), `test_flows` 의 멈추기·폴더 지우기를 `osdep` 으로.

## [1.61.7] - 2026-12-21

> **Windows 4단계 — 복제의 링크(결정 ④: 링크는 링크로, 못 만들면 그 항목 실패).** Linux·macOS 의 동작은 바뀌지 않는다
> (POSIX 구현은 옮겨 오기 전 문장 그대로). 보드는 아직 Windows 를 공식 지원하지 않는다. agent-cli 는 바뀌지 않는다.

### Added

- `osdep.is_link`·`read_link`·`copy_link`·`copy_tree`. 테스트 `test_osdep_link`(두 OS 4개, Windows 만 2개 — 정션, 권한 없음).

### Changed

- 복제가 링크를 보고·읽고·만드는 자리(`clone.py` — 고른 항목, 폴더 안, 트리 목록의 🔗 와 대상, 크기·개수 세기, 경로
  다시 쓰기의 건너뛰기)는 `osdep` 을 부른다. Windows 에서:
  - 정션도 링크로 본다(따라 들어가 내용을 복사하지 않는다).
  - 링크의 대상 글자는 만들 때 적은 그대로다 — `os.readlink` 가 절대 대상에 붙이는 `\\?\` 를 뗀다(트리의 대상 표시도).
  - 폴더를 가리키는 링크는 폴더 링크로, 정션은 폴더 심볼릭 링크로 만든다(전에는 폴더 링크가 파일 링크로 만들어졌다).
  - 링크를 만들 권한이 없으면 복제가 `Could not copy the link <경로>: creating links on Windows needs Developer Mode or
    administrator rights.` 로 실패한다(작업 실패의 길은 그대로 — 방은 되돌리고 모달·토스트에 사유).

### Fixed

- 복제가 새 방의 `.agent-cli` 안 글에서 옛 작업 폴더 경로를 고쳐 쓸 때 JSON 안의 경로도 고친다 — Windows 경로는 JSON
  에서 `\` 가 `\\` 로 이스케이프되어 바뀌지 않았다(세션의 `_meta.workspace`·대화 기록에 옛 경로가 남았다, VM 확인).
  agent-cli 처럼 `ensure_ascii=False` 로 이스케이프한 모양을 찾는다. Linux·macOS 의 경로는 두 모양이 같아 결과가 같다.
- 경로 고쳐 쓰기와 트리의 폴더 크기가 링크 너머로 들어가지 않는다 — Windows 의 `Path.rglob` 은 정션 안으로 들어가
  (VM 확인) 정션 너머 밖의 파일을 고쳐 쓸 수 있었다. Linux·macOS 의 `rglob` 도 심볼릭 링크 폴더로 들어가지 않아
  결과가 같다(Python 3.10·3.11·3.12·3.14 확인).
- 시험: `test_clone` 의 Windows 전제(링크 대상 비교·상대 링크의 `/`·손으로 이어 붙인 JSON), 타이밍 두 곳
  (`test_flow_serve` 의 깨우는 요청이 끊기는 경합, 브라우저 `test_flow_draft` 의 그림 다시 그리기). 새 시험
  `test_clone_rewrite`. `test_clone` 의 결과 비교·`test_app` 의 링크 대상 비교도 JSON 이스케이프 경로와 `osdep.read_link` 로.

## [1.61.6] - 2026-12-21

> **Windows 4단계 — 폴더 지우기·바꿔 넣기·빈 포트 고르기를 `agent_board/osdep` 으로.** Linux·macOS 의 동작은 바뀌지
> 않는다(POSIX 구현은 옮겨 오기 전 문장 그대로). 보드는 아직 Windows 를 공식 지원하지 않는다. agent-cli 는 바뀌지 않는다.

### Added

- `osdep.remove_tree`·`osdep.replace`·`osdep.prepare_listener`(agent-cli 와 같은 이름·같은 방식).
- 테스트 `test_osdep_fs`(두 OS): 읽기 전용 파일·다른 프로세스가 잠시 쥔 파일·작업 폴더로 쥔 폴더가 든 트리 지우기,
  덮기·폴더 옮기기, 다른 소켓이 듣는 포트에는 바인드되지 않음.

### Changed

- 글 지우기·복제 되돌리기·초안 버리기·초안의 임시 폴더는 `osdep.remove_tree` 로 지운다 — 지울 수 있는 만큼 지우고 오류는
  삼키는 것은 그대로. Windows 에서는 읽기 전용 파일(`.git/objects`)의 표시를 지우고, 다른 프로세스가 쥔 파일·폴더면
  0.1초씩 20번까지 다시 한다 — 방을 멈춘 직후 venv 런처(`agent-cli.exe`)가 작업 폴더를 붙들고 있는 찰나. 글을 지운 뒤
  작업 폴더가 Windows 에서 남던 것(VM 확인)을 겨냥한 것이고, 고쳐졌는지는 VM 확인 전이다.
- 원자 쓰기(admin·예약·초안·흐름 고치기)와 폴더 옮기기(흐름·프리셋 휴지통, 복제의 세션 폴더)는 `osdep.replace` —
  Windows 는 `PermissionError` 면 짧게 기다렸다 다시 한다.
- 빈 포트를 고르는 시험 바인드(보드의 포트, 방의 포트)는 `osdep.prepare_listener` — Windows 는 `SO_EXCLUSIVEADDRUSE`
  (`SO_REUSEADDR` 는 다른 프로세스가 듣는 포트에도 바인드를 허락한다).

## [1.61.5] - 2026-12-21

> **Windows 4단계 — 기존 시험의 Windows 전제를 고친다.** 보드 코드는 바뀌지 않는다(시험만). Linux·macOS 의 시험 결과는
> 같다. 보드는 아직 Windows 를 공식 지원하지 않는다. agent-cli 는 바뀌지 않는다.

### Changed

- 시험의 글자 입출력 107곳(test_clone·test_endpoints·test_flow_*·test_flows·test_instances·test_knobs_spec)에 인코딩을
  적었다 — 파일은 `"utf-8"`, 자식 프로세스의 출력과 `serve.log` 는 `osdep.TEXT_ENCODING`(보드 코드와 같은 규칙). Windows
  에서 UTF-8 출력·파일을 로캘(cp949)로 읽어 실패하던 것.
- `test_flow_serve` 의 흐름 인스턴스는 새 프로세스 그룹으로 띄우고 `osdep.terminate` 로 멈춘다. `serve.json` 의 pid 는
  `osdep.spawned` 로 본다(Windows venv 의 런처).
- 실행 비트로 도는 가짜 agent-cli(셸 스크립트·셔뱅) 8개가 든 시험 파일은 Windows 목록 밖에 둔다.

## [1.61.4] - 2026-12-21

> **Windows 4단계 — v1.61.2 의 Windows 멈추기 결함 수정.** Linux·macOS 의 동작은 바뀌지 않는다. 보드는 아직 Windows 를
> 공식 지원하지 않는다. agent-cli 는 바뀌지 않는다.

### Fixed

- Windows 의 venv 에서 방·흐름 인스턴스를 멈추는 Ctrl+Break 가 대상이 아니라 보드 자신에게 갔다(v1.61.2 부터, VM 확인).
  venv 의 `python.exe`·`agent-cli.exe` 는 런처라 진짜 프로세스를 자식으로 띄우고, 방·흐름 인스턴스가 적는 pid
  (web.json·serve.json)는 그 진짜 프로세스의 것이다. Ctrl+Break 는 그룹 우두머리(런처)의 pid 로만 닿는다 — 이제
  `osdep.terminate` 는 적힌 pid 에서 부모를 거슬러 올라 우두머리를 찾아 보낸다. 띄운 보드가 끝난 뒤(보드 재시작)에도 같다.
- Windows 의 venv 에서 흐름 인스턴스가 `The flow instance did not start` 로 뜨지 않던 것, 방의 세션을 pid 로 찾지 못해
  방이 열리지 않던 것(`agent-cli.exe` 런처, 2026-12-21 VM 확인) — 같은 까닭(`Popen.pid` ≠ 적힌 pid). "내가 띄운 것인가" 는 `osdep.spawned(popen_pid, pid)` 가 본다(POSIX 는 `==` 그대로).

### Added

- `osdep.spawned`. `osdep.on_terminate` 는 이전 처리기를 돌려준다(agent-cli 와 같게).
- 테스트 `test_osdep_launcher`(두 OS): `sys.executable` 로 띄운 자식이 적은 pid 로 `terminate`·`kill`·`spawned`, 띄운 쪽이
  끝난 뒤의 `terminate`, 보낸 쪽에도 처리기를 걸어 받지 않았는지 — v1.61.2 의 시험은 `Popen.pid` 로만 보내 이것을 못 봤다.

## [1.61.3] - 2026-12-21

> **Windows 4단계 인코딩 묶음 — 글자 입출력의 인코딩과 줄바꿈을 정한다(agent-cli 와 같은 규칙).** 보드가 쓰고 읽는
> 파일·agent-cli 가 쓴 파일·딸려 온 글은 언제나 UTF-8, 다른 프로그램의 출력은 OS 의 값(`osdep.TEXT_ENCODING`), 보드가
> 쓰는 글자 파일은 언제나 LF. Windows 에서 보드가 뜬다(시작 배너가 cp949 에서 죽지 않는다 — VM 확인). 흐름 엔진의
> 출력(cp949 `UnicodeEncodeError` 로 rc 1 이던 것)도 같은 진입점 처리로 UTF-8 이 된다(VM 확인 전). 보드는 아직 Windows 를 공식 지원하지 않는다. agent-cli 는 바뀌지 않는다.

### Added

- `osdep.TEXT_ENCODING`(POSIX None, Windows `"utf-8"`)·`osdep.utf8_stdio()`(POSIX 아무것도 안 함, Windows 표준 입출력을
  UTF-8 로) — agent-cli 와 같은 이름·같은 값. 두 진입점(`agent-board`, `python -m agent_board.flow`)이 맨 앞에서 부른다.
- 가드 `tests/test_osdep_guard.py` — `agent_board` 의 글자 입출력은 `encoding` 을, 글자 쓰기는 `newline="\n"` 을 적는다
  (agent-cli 의 같은 검사를 그대로 옮김). 그 밖에 `test_stdio_utf8`, `test_text_encoding_now`(자식 출력을 읽는 자리의
  POSIX 값 고정).

### Changed

- 다른 프로그램의 출력(agent-cli `--version`·`knobs --json`·`run`, 흐름 엔진 명령)과 남이 쓴 글(`serve.log`, `flow send`
  의 파일)은 `osdep.TEXT_ENCODING` 으로 읽는다 — Linux·macOS 는 None 이라 전과 같다.
- 보드가 쓰고 읽는 파일(초안, `flow.json`, 프리셋, `STEP.md`, `serve.json`, `board.lock`, `flow` 실행 스크립트), agent-cli
  가 쓴 `--result-file`, 딸려 온 `write_prompt.md`·`common.md` 는 언제나 UTF-8 로 읽고 쓴다(전에는 로캘의 인코딩).
  macOS 와 C/POSIX·UTF-8 로캘의 Linux 는 전과 같다. **UTF-8 이 아닌 로캘의 Linux 에서 옛 판이 로캘로 쓴 비ASCII 파일은
  새 판이 읽지 못하거나 다르게 읽을 수 있다.** 딸려 온 글과 `--result-file`(둘 다 UTF-8)은 그런 로캘에서 지금까지 잘못
  읽히던 것이 바로잡힌다.
- 보드가 글자 모드로 쓰는 모든 파일은 줄바꿈 LF(`newline="\n"`) — Linux·macOS 는 결과가 같고, Windows 에서 CRLF 가
  되지 않는다. 읽을 때 CRLF 를 LF 로 바꾸는 것은 그대로다.

## [1.61.2] - 2026-12-21

> **Windows 4단계 묶음 1 — 방·흐름 인스턴스를 띄우고 멈추는 일을 `agent_board/osdep` 으로.** Linux·macOS 의 동작은
> 바뀌지 않는다(POSIX 구현은 옮겨 오기 전 문장 그대로). Windows 에서는 방·흐름 인스턴스가 보드의 콘솔에 붙은 새
> 프로세스 그룹으로 뜨고 Ctrl+Break 로 멈춘다. 보드는 아직 Windows 를 지원하지 않는다. agent-cli 는 바뀌지 않는다.

### Added

- `osdep` 의 이름 다섯: `pid_alive`(Windows 는 `OpenProcess`+종료 코드 — `os.kill(pid, 0)` 은 끝난 pid 에도 돌아와 쓸 수
  없다), `group_popen_kwargs`(POSIX `start_new_session`, Windows `CREATE_NEW_PROCESS_GROUP`), `terminate`(SIGTERM /
  Ctrl+Break), `kill`(SIGKILL / `TerminateProcess`), `on_terminate`(SIGTERM / `SIGBREAK` 처리기). `terminate`·`kill` 은 없거나
  끝난 pid 에 두 OS 모두 `ProcessLookupError`.
- Windows 에서 보드가 시작할 때 시작 배너 뒤에 한 줄 — `Rooms and flows run attached to this console window. Closing the
  window ends them at once, skipping their shutdown; stop them from the board first.` (`osdep.console_note`, POSIX 는 None
  이라 배너가 지금과 같다).
- 테스트: `test_console_note`(POSIX 는 None, Windows 문장은 영어), `test_osdep_process`(실제 자식으로 처리기·강제 종료·끝난
  pid·없는 pid — 두 OS 같은 시험; 둘은 `tests/windows.txt` 에), `test_flow_serve_end`(흐름 인스턴스가 `flow.json` 이
  사라지면 종료 코드 0·한 줄·`serve.json` 지움 — Windows 목록에는 인코딩 묶음에서 더한다).

### Windows 에서 확인한 것 (VM, Windows 11 ARM64, Python 3.12.10)

- 새 프로세스 그룹으로 띄운 자식에 Ctrl+Break 를 보내면 자식의 `SIGBREAK` 처리기가 돌고 종료 코드 0, 보드는 영향 없다.
  `DETACHED_PROCESS`·`CREATE_NO_WINDOW` 로 띄우면 Ctrl+Break 가 닿지 않는다 — 그래서 방·흐름 인스턴스는 보드의 콘솔에 붙는다.
- 끝난 pid 에도 `os.kill(pid, 0)`·`os.kill(pid, CTRL_BREAK_EVENT)` 는 예외 없이 돌아온다(살아 있나는 `OpenProcess`+종료
  코드로 본다). 없는 pid 는 `OSError`(winerror 87) — `terminate`·`kill` 은 이것을 `ProcessLookupError` 로 바꿔 올린다.
- 새 그룹으로 띄우지 않은 pid 에 Ctrl+Break 를 보내면 대상이 아니라 보낸 쪽이 받는다. 보드가 띄운 방·흐름 인스턴스는
  언제나 새 그룹이다 — `web.json` 의 pid 가 다른 프로세스에 재사용된 경우는 아직 다루지 않는다.
- 콘솔 창을 닫으면 보드와 방이 몇 초 안에 함께 끝나고, 방의 정리(`SIGBREAK` 처리기)는 돌지 않는다.

### Changed

- `instances.stop_instance`·`spawn`, `flows.spawn`·`end`, 흐름 인스턴스의 처리기가 `osdep` 을 부른다(동작 같음).
  `instances.pid_alive` 는 `osdep.pid_alive` 를 가리키는 이름으로 남는다.
- 흐름 인스턴스가 `flow.json` 이 사라져 스스로 끝날 때 자기에게 SIGTERM 을 보내지 않고 서버를 멈춘다
  (`server.shutdown`) — 결과는 같다(종료 코드 0·한 줄·`serve.json` 지움). Windows 의 `os.kill(pid, SIGTERM)` 은 `TerminateProcess`
  라(Python 문서) 처리기도 `finally` 도 돌지 않는다.

## [1.61.1] - 2026-12-21

> **Windows 4단계 묶음 0 — 보드의 OS 의존 자리 `agent_board/osdep`.** Linux·macOS 의 동작은 바뀌지 않는다(POSIX 구현은
> 옮겨 오기 전 문장 그대로). 보드는 아직 Windows 를 지원하지 않는다 — 이음매를 하나씩 옮기며 Windows 에서 도는 테스트를 늘린다.
> agent-cli 는 바뀌지 않는다.

### Added

- `agent_board/osdep` — `__init__` 가 OS 에 따라 `posix`·`windows` 를 고르고 같은 이름을 재수출한다. 이름은 `try_lock`
  하나(보드 한 개 잠금): POSIX 는 `fcntl.flock` 그대로, Windows 는 agent-cli 와 같은 `LockFileEx`(파일 내용 밖 1 GiB
  자리를 잠가 거절당한 쪽이 `board.lock` 의 pid 를 읽을 수 있다). 규칙은 docs/DESIGN.md §1.
- CI 의 `windows` 작업 — `tests/windows.txt` 에 적힌 파일만 돈다(지금 27개). agent-cli 는 test 잡처럼 git main 에서 설치.
- 테스트: `test_osdep_parity`(두 구현의 이름·인자 모양), `test_osdep_selects`(Linux·macOS 의 재수출 = posix 객체),
  `test_board_lock`(거절·쥔 pid 읽기·닫으면 풀림 — Windows 에서도 돈다).

### Changed

- `acquire_singleton_lock` 이 `fcntl` 대신 `osdep.try_lock` 을 부른다(동작 같음).

## [1.61.0] - 2026-12-19

> **흐름(실험 기능)을 고칠 수 있다 — 멈춰 있을 때만.** 저장은 그 흐름의 모든 방을 새 정의에 맞춘다: 방마다 `STEP.md`
> 를 다시 쓰고, 서버·모델·사고가 바뀐 단계의 방은 내려갔다가 새 값으로 다시 뜬다(대화는 이어진다). 방은 지우지 않는다.
> 흐름 엔진·장부·agent-cli 는 바뀌지 않는다.

### Added

- 흐름 화면 머리줄의 `Modify` — 멈춰 있으면 고치기 화면 `/f/<이름>/modify` 로, 돌고 있으면 눌리지 않고
  `Stop the flow to modify it.`.
- 고치기 화면: 단계마다 이름·갈 곳은 읽기만, 모델 단계는 서버·모델·사고·프롬프트, 맨 아래 `Rules`. 단계를 더하거나
  빼거나 옮기는 것은 없다(구조는 새 흐름으로). `Review changes` 가 화면 안에 바뀌는 것과 다시 뜰 방(`#<건> <단계>`)을
  보이고, `Save` 뒤 멈춘 흐름 화면에 `Saved. N room(s) will restart with the new settings. Press Start to go on.`.
  서버·모델 고르기는 새 흐름 화면과 같은 조각이다.
- 저장은 받을 때 다시 판정한다 — 돌고 있으면, 구조(흐름 이름, 단계의 수·순서·이름·누가·갈 곳)가 다르면, 정의가 맞지
  않으면(`definition.problem`), 서버·모델이 없으면 409 와 한 문장이고 아무것도 쓰지 않는다. 브라우저의 요청만 받는다.
- `GET /api/flows/<이름>`, `POST /api/flows/<이름>/preview`(쓰지 않는다), `POST /f/<이름>/modify`.

### Changed

- 흐름 화면 `Steps and prompts` 의 `To change the steps, make a new flow.` 는 고치기 화면의 안내 문장으로 옮겼다.
- 흐름의 방의 서버는 흐름을 고칠 때 바뀔 수 있다(방을 내린 뒤에 바꾼다) — "기록된 서버는 복제로만 옮긴다" 의 예외 하나.

## [1.60.0] - 2026-12-19

> **흐름(실험 기능)에 프리셋.** 프리셋은 초안의 시작값이다 — 고르면 초안에 복사되고, 그 뒤로 프리셋과 흐름은 아무 관계가
> 없다. 흐름 엔진·방·장부·agent-cli 는 바뀌지 않는다.

### Added

- `+ New flow` 의 시작 화면(초안이 없을 때만): `Start from` 아래 `Blank` 와 프리셋들 — 이름, 설명, 단계 줄, `Start`. 고르면
  이름은 프리셋 이름, 모델 단계마다 보드의 기본 서버·기본 모델로 채운 초안이 만들어지고 지금의 편집 화면으로 간다. 초안이
  이미 있으면 곧바로 편집 화면이다(초안을 프리셋으로 덮어쓰지 않는다).
- 프리셋 파일: `flow.json` 과 같되 `name` 과 모델 단계의 `endpoint`·`model` 이 없고 `description` 한 줄이 있다. 파일 이름이
  프리셋의 이름이다. 딸려 오는 것 `agent_board/flow/presets/`, 사용자의 것 `<보드 데이터 폴더>/flows/.presets/` — 같은 이름이면
  사용자의 것. 읽을 수 없는 프리셋은 흐린 줄과 까닭 한 문장(`definition.problem` 과 같은 판정)으로 보이고 고를 수 없다.
- 흐름 화면 `Steps and prompts` 의 `Save as preset` — 흐름의 정의에서 이름과 서버·모델을 뺀 것을 `flows/.presets/<흐름 이름>.json`
  으로. 같은 이름이 있으면 버튼이 `Replace preset <이름>` 이고 덮어쓴다. 시작 화면의 내 프리셋 줄(`· yours`)에 `Delete`
  (`flows/.trash/` 로). 쓰기는 브라우저의 요청만 받는다.
- `GET /api/presets`, `DELETE /api/presets/<이름>`, `POST /f/<이름>/save-preset`.
- 딸려 오는 프리셋 `sw-improve` 하나 — 지금 상태를 고정하고(baseline), 바꾸고(change), 고정한 것에 비춰 확인한다(verify).
  실측 범위:
  - Qwen4-35B, 사고 켬.
  - 앞선 판의 프롬프트로 작은 저장소 과제 10건과 agent-board 복제본 과제 2건.
  - 같은 결함 과제를 5회씩 돌린 짝 비교(앞선 판 대 이 판): 옳은 수정 5/5 대 5/5. baseline 이 완료 조건에 바꾼 뒤의
    통과 개수·출력 글자를 지어 적은 건은 5/5 → 1/5.
  - 앞선 판은 다른 한 번의 실행에서, 지어 적은 출력 글자를 맞추려다 테스트는 통과하지만 틀린 수정(반올림)을 사람
    단계까지 보냈다. 이 판에서 그 일이 없어졌다고 잰 것은 아니다.
  - 방이 보고서를 쓰고 과제를 보내지 않은 채 끝난 일이 한 번 있었다(화면에 `Ended without sending` 으로 보이고
    사람이 그 방에 말을 걸면 이어진다).
  - 다른 모델·사고 끔·회사 저장소에서는 재지 않았다.

## [1.59.0] - 2026-12-19

> **흐름(실험 기능)에 바깥의 검토자가 쓰는 길.** 검토자는 읽기·되돌리기·의견 남기기 셋만 한다 — 승인과 버림은 사람의
> 버튼으로만. 장부 구조·`flow.json`·agent-cli 는 바뀌지 않는다.

### Added

- 흐름 인스턴스의 JSON 길(보드 경유 `/f/<이름>/api/…`): `GET /api/case/<n>`(엔진의 `view-case` 그대로, 없는 건이면
  404), `POST /api/case/<n>/send` `{"to", "note"}`·`POST /api/case/<n>/note` `{"note"}` → `{"state"}`, 거절은 409
  `{"error"}` — 화면과 같은 판정·같은 문장. JSON 이 아니면 415·400. 승인(`accept`)·버림(`drop`)·새 일·Start·Stop 은
  `/api/` 에 없다.
- 새 명령 `flow note FILE` — 사람만, 닫히지 않은 건에 의견 하나. 건은 그 자리에 있다(사건 `"<상태> note"`). `next` 의
  "몇 번째 왔다" 에 세지 않는다.
- 건 화면의 `Add a note`(사람 차례가 아니어도), `Written so far` 의 `note at <state>`, 의견이 달린 건(마지막 사건이
  의견)의 칩 `note` — 건 화면 머리와 흐름 화면의 건 옆. `/api/state` 의 열린 건에 `noted`.
- 되돌리기만은 약속이지 벽이 아니다 — 인스턴스의 loopback 포트와 `/f/<이름>/…` 에는 인증이 없어 같은 컴퓨터의
  프로세스는 폼 길로 승인·버림도 보낼 수 있다(docs/FLOW.md "바깥의 검토자").
- 실측: Qwen4 개선 흐름의 건 여섯을 새 요청만으로 검토 — 의견 둘, 되돌림 하나가 1분 10초에 고쳐져 돌아왔다.

## [1.58.1] - 2026-12-16

> **흐름(실험 기능)이 caddy 게이트웨이에서도 돈다.** agent-cli 는 바뀌지 않는다(요구 버전 그대로).

### Fixed

- caddy 게이트웨이에서 흐름이 방을 열고 `the room … did not become ready in 30s`, 이어 `Could not wake #n <step>: …` 로
  멈추던 것. 흐름 인스턴스가 보드의 `/s/<id>/…` 로 방에 말했는데, caddy 게이트웨이에서 보드는 그 길을 대신 전하지 않는다.
- 규칙 하나: 흐름 인스턴스는 방에 그 방의 loopback 포트로 직접 말하고(준비 확인·깨우기·멈춤), 보드에는 보드의 일
  (글 목록·만들기·열기·지우기)만 묻는다. 게이트웨이는 브라우저의 길이다 — 두 게이트웨이에서 같은 코드다.
- `GET /api/posts` 의 글에 `port`(떠 있으면 그 방의 포트, 아니면 null).
- 깨우기에 방이 답하지 않으면 `Could not wake #n <step>: the room did not answer` — 다음 바퀴가 보드의 status 로 보고 다시 띄운다.
- docs/DEPLOY.md 의 "흐름은 caddy 게이트웨이에서 아직 돌지 않는다" 문단을 지웠다.
- 확인한 범위: Caddy 2.11.4, TLS + basic auth, 127.0.0.1. 도메인 이름 배포(`AGENT_BOARD_ALLOWED_HOSTS`)는 확인하지 않았다.

## [1.58.0] - 2026-12-15

> **v1.57.0 이하의 흐름은 읽지 않는다 — 목록에 나오지 않고, 그 흐름의 방은 올리기 전에 지운다.**
> 옛 흐름 폴더(`lab.toml`)는 목록에 나오지 않고 지워지지도 않는다. 옛 흐름의 방(글의 `flow` 가 `{name, role, case}`)은
> 열면 오류가 나고, 남겨 둔 채 같은 이름의 새 흐름을 만들면 그 흐름의 배차가 멈추고 보드 목록이 그려지지 않는다.

### Changed — 프롬프트 흐름 (실험 기능)

- 흐름은 `flows/<이름>/flow.json` 하나다: 이름·`rules`·단계 목록. 단계 = 프롬프트 하나 + 보낼 곳(`to`), 누가는
  모델 또는 사람. 규칙 하나: 단계는 일을 마치면 건을 자기 갈 곳 가운데 한 곳으로 보낸다(곳이 여럿이면 보내는 쪽이 적는다).
  판정은 `definition.problem` 하나(초안의 검사 줄·Create·엔진).
- 엔진 명령: `flow new|send [<step>]|accept|drop` 와 읽기(`next`·`show`·`status`·`todo`·`view`·`view-case`·`step-text`·
  `room-settings`). 방의 지침 `STEP.md` = 프롬프트 + 명령 표 + 공통 글 + rules. 방 폴더는 `STEP.md`·`tmp/` 만.
- 명령 이름 `forge` → `flow`, 환경 값 `FORGE_*` → `FLOW_NAME`·`FLOW_STEP`·`FLOW_CASE`(별칭 없음). 사건의 '누가' 열은 `by`.
- 새 흐름 화면(시안): 머리줄·`New task`/`Add task`·단계마다 열과 `done`·`Steps and prompts`(그림, 읽기만)·`Delete flow…`.
  건 화면: `Task`·결정 칸(갈 곳마다 `Send to`, 마지막 단계의 `Accept`, 어느 상태에서든 `Drop the task`)·`Written so far`.
  보드 목록의 흐름 줄 아래에 단계 이름 줄. 멈춰 있으면 칩과 겹치는 "Stopped" 문장은 감춘다(멈춤 메모는 보인다).
- 흐름 만들기: `+ New flow` → 초안 화면 `/flows/new`(방을 만들지 않는다). 초안은 하나(`flows/.draft/flow.json`), 고칠 때마다
  통째로 저장하고 검사의 한 문장·그림은 저장의 답으로. Create·Discard 는 `Origin` 필수. 목록에 초안 줄(Open·Discard).
- 프롬프트 자동 작성: 단계 카드의 `Write the prompt from this` / `Undo`. 초안의 `Prompt writer`(서버·모델·Thinking —
  초안에만 있고 만든 `flow.json` 에는 없다)로 `agent-cli run` 을 빈 임시 폴더에서 한 번. 답 끝의 `Checked:`/`Not checked:`
  두 줄은 뗀다. 질의는 명령의 정확한 모양을 주고, 사용자의 글을 지시로 옮기게 하며, 지어낸 자리표시자를 금한다.
- 공용 폴더 `flows/<이름>/shared/`: 모든 단계·모든 건이 함께 쓰고 건이 닫혀도 남는다. 방은 `FLOW_SHARED` 와 `STEP.md` 에서 안다.
- 답을 기다리는 방(`awaiting_input`)은 깨우지 않고 그동안 흐름을 진행하지 않는다 — `Waiting for your answer`. 보내지 않고
  끝난 방은 다시 깨우지 않고 다른 건은 진행한다 — `Ended without sending`. 둘 다 `need you` 에 세고 그 방으로 가는 링크.
- 바퀴 간격 60 초 → 5 초. 깨운 뒤 유예(10 초) 동안은 그 방을 일하는 중으로 본다 — 바퀴가 곧바로 다시 돌 때 같은 방을
  두 번 깨우던 경합도 막는다. 한 번에 방 하나가 일한다.
- 보드가 거절하면 흐름의 문장은 그 까닭이다(`Could not create the room for #n step: …`). `Board is not reachable` 은 닿지 못했을
  때만. 거절의 사유 detail 에 사람이 읽는 `message` 를 함께 준다 — 보드 화면과 흐름이 같은 문장을 쓴다.

### Removed

- 스크립트 단계·판정·되돌림·상한·`needs-human`·git(seed·브랜치·`repo/`·Gerrit)·열린 건 상한·자동 시작, `forge init`·`setup`·
  `ci-run`, 내장 템플릿(`flow/flows/`), 흐름을 만드는 방(`draft.py`·`draft_page.py`·`maker.md`·`MAKER.md`·`forge draft-set`·
  `/draft/<방>/…`·`/api/drafts`), 엔진의 Python 3.11 요구, `OldLedger`, 안 쓰던 코드와 거짓 주석(덩어리 c).

## [1.57.0] - 2026-12-14

> **실험 기능(흐름).** 템플릿에 없는 단계를 사람이 서술하면 흐름을 만드는 방이 그 서술에서 역할 글과 스크립트를 쓴다.

### Added — 만드는 방이 단계를 쓴다

- 초안 화면의 `Write prompt and script`(쓰인 단계는 `Write again`)가 고른 단계의 서술·종류·역할·되돌림과 그 종류가 요구하는
  것을 담은 보통의 요청 하나를 만드는 방에 보낸다. 사람만(브라우저의 폼), 방이 내려가 있으면 띄운다. 서술이 빈 단계는 꺼진다.
  보낸 뒤 화면은 그 한 문장만 보인다(상태 저장 없음) — 방의 답을 읽는 코드는 없고, 사람은 그 방에 보통의 대화로 더 말할 수
  있다.
- `forge draft-set <step> FILE` — 방이 쓴 단계를 적는 단 하나의 길(화면의 고침과 같은 함수·같은 잠금). 그 단계의 스크립트 키를
  적고 "쓰였다" 를 남긴다. 되돌림이 갈 수 있는 곳은 사람이 고르고, 실패의 까닭마다 그 가운데 어디로 갈지는 방이 적는다.
  이름·순서·서술·종류·역할·되돌림의 갈 곳·흐름 설정은 사람의 것이라 받지 않는다. 스크립트는 초안 안의 실행 파일이어야 한다.
- 만드는 방의 안내 글 `MAKER.md`(패키지의 `maker.md`, 보드가 초안을 시작할 때와 요청마다 쓴다) — 초안 폴더의 모양, 스크립트의
  계약과 받는 사실, 종류마다 필요한 것, `forge draft-set`.
- 만드는 방은 뜰 때 초안 폴더(`FORGE_DRAFT`)와 흐름의 방과 같은 `forge` 를 받는다. 흐름의 방처럼 자동 승인으로 만들어진다
  (새 방 폼의 값보다 앞선다 — 방이 쓴 스크립트는 사람이 Create 확인 화면에서 읽는다).

### Fixed

- 템플릿의 `_flowlib.judged` 는 스크립트의 끝이다 — 통과여도 0 으로 끝나 그 뒤의 줄은 돌지 않는다(통과 뒤에 실패 줄을 이어
  쓰면 깨끗한 코드도 실패했다). 이미 만든 흐름은 템플릿의 복사본을 쓰므로 그대로다 — 고치려면 그 흐름의 `flow/scripts/_flowlib.py`
  를 새 템플릿의 것으로 바꾼다.

## [1.56.0] - 2026-12-14

> **실험 기능(흐름).** 흐름을 보드에서 만든다 — 모델 없이 템플릿에서 시작해 설정과 단계를 고쳐 Create 까지(방이 서술에서
> 역할 글·스크립트를 쓰는 일은 다음 판).

### Added — 흐름 만들기

- `+ New flow`: 보통의 새 방 폼에 흐름의 이름·템플릿을 더한다. 보드가 흐름을 만드는 방을 만들고 그 작업 폴더의 `draft/` 에
  템플릿에서 초안을 시작한다. 초안은 실제 흐름과 같은 모양의 폴더이고, `steps.json`(단계와 흐름 설정)만 화면이 쓰며
  `lab.toml`·`flow/flow.toml`·`house-rules.md` 는 그것에서 만들어 낸다.
- 목록의 초안 줄(점선): 이름·`Draft`·`Open`·`Create`(검사가 통과할 때만)와 검사의 한 문장. 같은 이름의 흐름이 있으면
  그리지 않는다(Create 한 뒤 — 파일은 그대로).
- 초안 화면 `/draft/<방>/`: 단계의 그림(되돌림은 점선 호), 단계 더하기·옮기기·지우기, 단계 패널(이름·역할·서술·누가 정하는지·
  되돌림의 갈 곳·상한에서 할 일), 흐름 설정(받을 주소·기준 브랜치·방의 서버·모델·사고와 역할별 모델·열린 건 상한·스크립트가
  읽는 설정). 칸을 바꾸면 곧바로 저장된다. 서술·역할·종류를 고치거나 단계를 더하면 그 단계는 쓰이지 않은 것이 되고 Create 가
  꺼진다.
- 검사 — 따로 된 검증기 없이: 단계가 모두 쓰였는가, 엔진이 만들어 낸 폴더를 흐름으로 읽는가(엔진의 문장 그대로), 원본에
  기준 브랜치가 있는가(`git ls-remote`, 60초). 흐름·단계·역할의 이름은 소문자·숫자·`-` 의 규칙 하나.
- Create 확인 화면: 받을 주소·기준 브랜치·받아들일 때 도는 스크립트·방·Stopped, 설치될 파일(스크립트마다 `template` 또는
  `written by the room`, 방이 쓴 것은 펼쳐 둠). Create flow 는 `flows/<이름>/` 에 복사하고 `forge init` — 흐름은 Stopped 로
  생긴다. 같은 이름은 거절, 못 하면 막 만든 폴더를 치운다.
- 두 템플릿에 단계의 서술(`about`, 엔진은 읽지 않는다)과 스크립트가 읽는 설정의 예(`settings.toml`, 초안의 시작값).

### Added — 흐름 지우기

- 흐름 화면 맨 아래의 `Delete flow…` — 화면 안에서 이름을 다시 적어 확인한다. Stop(일하던 방과 스크립트까지) → 인스턴스 종료
  → 그 흐름의 방을 지움 → 폴더를 `flows/.trash/<이름>-<날짜시각>/` 로(되옮기면 돌아온다).
- 흐름 인스턴스는 자기 `lab.toml` 이 없어지면 스스로 끝난다(손으로 지워도).

### Fixed

- 엔진의 `forge init` 이 원본을 clone 할 때 주소 앞에 `--` — `-` 로 시작하는 `seed` 가 git 옵션이 되지 않는다(초안 검사의
  `git ls-remote` 도 같다).

### Changed — 사람만 하는 요청

- Create 와 Delete 는 브라우저의 폼에서 온 요청만 받는다 — 요청 출처 규칙의 같은 함수가 `Origin` 이 없는 요청도 거절한다.
  셸을 가진 방이 그 머리글을 적어 보내는 것까지는 막지 못한다.

## [1.55.0] - 2026-12-14

> **실험 기능(흐름).** 이 판에서 이미 있는 흐름이 옮길 것: 표의 네 키(`assign`·`check`·`nothing`·`run`)를 스크립트
> 경로로 바꾸고, 그 스크립트와 `scripts/_flowlib.py` 를 템플릿에서 흐름의 `flow/scripts/` 로 복사하고, 장부를 옮긴다 —
> 건의 `lens`·`area` → `cases.assignment`, 사건에 `events.back`. 옛 장부는 엔진이 한 문장으로 거절한다(옮기는 코드는
> 없다, 옮기는 SQL 은 docs/FLOW.md).

### Changed — 단계가 하는 일은 모두 흐름의 스크립트

- 표에서 일을 가리키는 키 여섯(`start`·`assign`·`check`·`nothing`·`run`·`do`)이 모두 흐름 폴더 기준 스크립트 경로의
  목록이고 한 계약으로 돈다: 사실은 표준 입력(JSON), 종료 코드 0 이 성공, 표준 출력은 기록에 남기는 말, 실패하면
  표준 오류의 마지막 줄이 까닭. 엔진 안의 검사 이름(`branch_pushed`·`files_in_area`·`tests_only`·`broken_pushed`·
  `ci_steps`·`fails_without_fix`·`fails_when_broken`)과 관점×구역 배정은 없어지고, 같은 일을 하는 스크립트가 두 템플릿에
  있다. 방이 읽는 까닭 문장과 스크립트 판정의 결과 표는 글자 그대로다.
- `assign` 은 건을 만들 때(`start` 뒤) 한 번 돌고, 표준 출력이 건의 배정 글로 남는다(`next`·`show` 에 전문, `status`·
  건 화면에 첫 줄). 실패하면 건을 만들지 않는다. 배정 글의 "이미 낸 것" 은 건을 만들 때까지의 제목이다.
- 스크립트가 받는 사실에 `settings`(lab.toml)·`table`(flow.toml)·건의 `assignment` 와 키마다의 `note`·`workspace`
  (check·nothing)·`cases`(assign)·`worktree`·`log`(run)가 더해진다. `flow_dir` 은 흐름의 정의 폴더다.
- 시간 상한은 키마다 한 표: `run` 2400초, 나머지 300초. 시간 초과 문장이 쓰인 상한을 말한다.
- 엔진이 `lab.toml` 에서 읽는 키는 `flow`·`seed`·`base`·`open_cases`·`[rooms]` 뿐이다. 역할 글의 `{키}` 는 `lab.toml` 의
  최상위 문자열 값 모두로 채운다.
- 옛 이름이나 `assign = true` 는 무엇을 쓸지 한 문장으로 거절한다. 옮기는 표는 docs/FLOW.md.

### Added — 되돌림이 갈 곳 여럿

- 판정의 `back` 은 앞의 만들기 단계 하나 또는 그 목록이다(없으면 지금처럼 가장 가까운 앞의 만들기). 하나면 지금과 글자까지
  같다. 여럿이면 고르는 기본값 없이 되돌리는 쪽이 언제나 갈 곳을 적는다: 모델은 `forge return <step> FILE`(없거나 허용 안 된
  이름은 허용된 이름을 말하며 거절, `next` 의 사용법과 역할 글의 명령 표도 그렇게), 스크립트 판정과 `do` 는 항목의
  `{ script, back }`, 엔진의 병합 실패는 판정의 `merge_back`, 사람은 건 화면에서 갈 곳마다 버튼 `Return to <step>`
  (`labels.return` 은 갈 곳이 하나일 때만). 갈 곳이 빠진 표는 읽을 때 거절한다.
- 되돌림은 앞으로만 가고, 횟수는 되돌아간 만들기 단계마다 따로 센다.

### Changed — 장부

- 건: `lens`·`area` 열 → `assignment`(배정 글).
- 사건: `back` 열 — 모든 되돌림이 가려던 곳을 적는다(상한에 닿아 needs-human·closed 로 가도). 되돌림 횟수와 needs-human
  에서 사람이 돌려보내는 곳은 이 열만 읽는다. 사건 이름은 그대로 `"<판정> return"`.
- `do` 의 사실 `description` 은 그 판정의 `back` 단계들 가운데 가장 최근에 낸 글이다(갈 곳이 하나면 지금과 같다).
- 옛 장부는 한 검사가 거절한다: `… was written by an older agent-board (it has no cases.assignment or events.back);
  move it by hand (docs/FLOW.md) or start a new ledger`.

## [1.54.0] - 2026-12-13

> **실험 기능(흐름).** 이 판의 흐름은 `lab.toml` 에 `base` 가 있어야 뜬다 — 기존 흐름은 한 줄을 더한다.

### Changed — 흐름의 기준 브랜치는 `lab.toml` 의 `base` (필수)

- `base = "scsc-mx-dev"` 처럼 원본의 브랜치를 준다. 없으면 엔진이 한 문장으로 거절한다(`main` 으로 짐작하지 않는다).
- init 의 clone, 검사, CI 의 병합·"수정 없이는 실패"·"망가뜨리면 실패", `forge show`, 건 화면의 Changes, 스크립트의
  `base_branch` 가 모두 이 값으로 돈다. 역할 글은 `{base}` 로 받는다.

### Changed — 받아들일 때 하는 일은 흐름의 스크립트 (`do`)

- 판정의 `do` 는 흐름 폴더의 스크립트 경로다 — `start` 와 같은 표 검사·실행·시간 상한, 사실에 `case`·`title`·
  `case_branch`·`description` 이 더해진다. 실패하면 받아들이지 않고 그 까닭으로 되돌린다(지금과 같은 전이).
- 엔진의 `merge` 는 없어지고 `scripts/merge-local` 이 같은 일을 한다. 고쳐 쓴 흐름 폴더에 `do = ["merge"]` 가 남아
  있으면 표 오류다 — `scripts/merge-local` 로 바꾸고 스크립트를 템플릿에서 복사한다.

### Added — `scripts/gerrit-push`: 원본에 리뷰로 올린다

- 두 템플릿의 사람 판정이 가리킨다(버튼 "Accept and push to Gerrit"). `git push <seed> <커밋>:refs/for/<base>` —
  원본 기준 브랜치 끝 위의 커밋 하나(건의 변경만), 건마다 고정된 `Change-Id`, 작성자·커미터는 이 컴퓨터의 git 설정(없으면
  실패), 입력을 기다리지 않는다. 원본에 브랜치를 만들지 않고 흐름의 저장소에도 병합하지 않는다 — 원본에서 병합된 것이
  다음 건의 당기기로 들어온다. 거절되면 서버의 거절 줄이 건의 되돌림 글로 화면에 보인다.
- 성공하면 `pushed <Change-Id> to refs/for/<base>` 와 서버가 `remote:` 줄로 말한 change 의 주소를 남긴다(아래).

### Changed — 흐름의 스크립트는 엔진의 파이썬으로 돈다

- 엔진이 스크립트에 주는 `PATH` 맨 앞에 자기 파이썬의 폴더를 둔다 — `#!/usr/bin/env python3` 가 PATH 의 다른 python3
  (예 macOS 의 /usr/bin/python3 3.9)가 아니라 엔진이 도는 인터프리터로 잡힌다. 두 템플릿의 스크립트는 3.9 에서도 돈다.

### Added — 받아들임은 어디로 갔는지 남긴다

- 성공한 `do` 스크립트의 표준 출력(앞뒤 공백을 떼고 4000자까지)이 받아들임 사건의 글에 붙어 건의 History 에 보인다.
  아무것도 안 찍으면 아무것도 붙지 않는다.

### Added — 옛 git 이면 스크립트가 한 문장으로 말한다

- 스크립트마다 쓰는 옵션에서 정한 최소 git 과 찾은 판을 말하고 실패한다 — `gerrit-push` 2.40, `pull-merge`·`merge-local`
  2.38(`pull-reset` 은 보지 않는다).

## [1.53.0] - 2026-12-13

> **실험 기능(흐름).** 흐름 엔진은 Python 3.11 이상 — 3.10 의 보드는 흐름을 띄우지 않고 그 줄에 그 사실을 보인다.

### Added — 흐름이 보드에 나온다

- 보드가 흐름 폴더(`<데이터 폴더>/flows/<이름>/lab.toml`)마다 흐름 인스턴스를 띄우고, 목록 맨 위에 흐름마다 한 줄을
  보인다 — 이름(흐름 화면으로 가는 링크)·상태·사람을 기다리는 건·Start/Stop 버튼·인스턴스의 한 문장·열린 건. 그 흐름의 방은
  일반 목록에서 빠져 그 줄 아래에 접혀 있다. 줄의 Start/Stop 은 흐름 화면의 버튼과 같은 요청이고, 판정 버튼은 건 화면에만
  있다. 보드는 흐름을 저장하지 않는다.
- 흐름 화면과 건 화면을 승인된 시안의 생김새로(빵부스러기 `agent-board › <흐름> flow › #<n>`, 칩, 노란 사람 열, 결정 칸,
  두 열, 접힌 기록). 거절된 결정은 쓰던 사유를 둔 채 결정 칸에 엔진의 문장으로.
- 흐름 화면은 `/f/<이름>/` 에 있다 — 게이트웨이(board-proxy·caddy)와 무관하게 보드가 인스턴스로 넘긴다.
- 인스턴스는 방처럼 자기 세션의 프로세스라 보드가 내려가도 돈다. 보드가 다시 뜨면 살아 있는 것을 잇고(흐름 폴더의
  `serve.json`), 죽은 것은 보드가 뜰 때·`/f/<이름>/` 요청에서·목록을 그릴 때 다시 띄운다.
- `GET /api/flows`.

### Changed — 흐름 인스턴스의 포트·보드 주소는 보드가 준다

- `serve <이름> --port N --board URL --base-path /f/<이름>`. `lab.toml` 의 `port`·`board` 는 읽지 않고, 있으면
  엔진이 한 문장으로 거절한다 — 지운다. 흐름 화면의 링크·폼 주소는 base path 를 단다.

### Changed — 흐름의 Stop 은 지금 하는 일도 멈춘다

- 배차를 끄고, 그 흐름에서 일하는 방의 턴을 멈추고(방 화면의 ■ 와 같은 요청), 도는 스크립트 판정을 끝낸다. 방·장부·
  저장소는 남는다. 끊긴 건은 그 단계에 서 있다가 Start 뒤 같은 방이 잇고, 끊긴 판정은 적히지 않고 다음 바퀴에 다시 돈다.
  멈추지 못한 방이 있으면 흐름의 한 문장이 말한다.

### Added — 결정 버튼의 글자는 흐름의 표가

- 판정 단계의 `labels = { accept = "…", return = "…" }` — 글자가 없는 명령은 이름 그대로. 두 템플릿은 "Accept and merge"·
  "Return to <되돌림이 가는 역할>".

### Known limit

- caddy 게이트웨이에서는 흐름이 아직 돌지 않는다(흐름 인스턴스가 방에 보드의 `/s/…` 프록시로 말한다) — 흐름에는 기본
  게이트웨이(board-proxy)가 필요하다.

## [1.52.0] - 2026-12-13

> **agent-cli v10.189.0 과 함께 올립니다.** 그 agent-cli 의 방은 다른 `Origin` 의 쓰기 요청을 거절하므로, 보드가
> `Origin` 을 떼고 넘기는 이 버전이 필요하다(옛 보드 뒤에서는 보드 화면에서 보낸 입력이 방에서 403).

### Security — 요청 출처를 본다

- 다른 사이트가 브라우저에게 시킬 수 있는 요청을 막는다. 보드(API·화면·방 프록시 `/s/…`)와 흐름 화면이 다른 무엇보다
  먼저 두 가지를 본다 — agent-cli 방과 같은 규칙, 판정 함수 하나(`agent_board/request_origin.py`).
  - 요청의 `Host` 이름이 IP 주소·`localhost`·이 컴퓨터의 이름(과 `.local` 꼴)·`AGENT_BOARD_ALLOWED_HOSTS` 의 이름이
    아니면 403(모든 메서드 — DNS rebinding 을 막는다).
  - 상태를 바꾸는 요청에 `Origin` 이 붙어 있으면 그 `host:port` 가 `Host` 와 같아야 한다(`Origin: null` 은 다르다).
    `Origin` 이 없는 요청(curl·스크립트·흐름 배차)은 받는다.
- 종전엔 다른 사이트의 페이지가 본문 없는 `POST /api/posts/<id>/open`, `text/plain`·form 으로 보낸 방 입력
  (`POST /s/<id>/api/input` — 방이 그 입력으로 턴을 돌았다), 흐름 화면의 `POST /stop` 을 보낼 수 있었고,
  `Host` 를 속인 요청(DNS rebinding)도 보드·방·흐름 화면이 받았다.
- 보드의 프록시는 방으로 넘길 때 `Host` 처럼 `Origin` 도 뗀다.
- `localhost`·LAN IP 로 쓰는 경우와 `deploy/Caddyfile.lan` 은 설정 없이 그대로다.

### Added — `AGENT_BOARD_ALLOWED_HOSTS`

- 브라우저가 보드를 부르는 이름(쉼표로 나눔). 도메인으로 여는 caddy 구성(`deploy/Caddyfile`)은 그 이름을 적어야 한다 —
  [docs/DEPLOY.md](docs/DEPLOY.md). 보드가 같은 목록을 방에 `--allowed-host` 로 넘긴다(agent-cli ≥ 10.189.0 — 그 미만에는
  넘기지 않는다). 떠 있는 방은 띄울 때의 목록을 쓴다 — 바꾸면 보드와 방을 다시 띄운다.

## [1.51.0] - 2026-12-13

> **실험 기능.** 흐름은 아직 보드 화면에 나오지 않고 명령으로 띄운다. 흐름 엔진은 **Python 3.11 이상**이 필요하다 —
> 보드 자체는 종전처럼 3.10 에서도 돈다(보드는 엔진을 import 하지 않는다).

### Added — 흐름 엔진 `agent_board.flow`

- 여러 방(역할)이 단계마다 일을 넘겨받는 흐름의 엔진을 보드 패키지에 싣는다. `python -m agent_board.flow <명령>` 이
  엔진 명령, `python -m agent_board.flow serve <이름>` 이 흐름 인스턴스(배차·스크립트 판정·자기 화면)다.
  내장 흐름 정의 둘(`code-improve`, `test-reinforce`)이 wheel 에 들어 있다. 사용법은 [docs/FLOW.md](docs/FLOW.md).
- 흐름 하나의 데이터는 `<데이터 폴더>/flows/<이름>/` 이다. 엔진은 그 뿌리를 `AGENT_BOARD_FLOWS` 로, 흐름 이름·역할·
  건 번호를 `FORGE_FLOW`·`FORGE_ROLE`·`FORGE_CASE` 로 받는다. 전역 명령 `forge` 는 설치하지 않는다.
- Python 3.10 에서 `python -m agent_board.flow` 는 `Flows need Python 3.11 or newer; this is Python 3.10.` 한 문장으로 끝난다.
- 흐름이 도는 정의(`flow.toml`, `roles/`, `scripts/`)는 그 흐름의 폴더 `<이름>/flow/` 에 있다. 패키지의 정의는
  템플릿이다 — `forge init` 이 `lab.toml` 의 `flow` 가 가리키는 템플릿을 한 번 복사하고, 이미 있으면 덮어쓰지 않는다.
- 표의 `start = [...]`: 새 건을 만들기 전에 차례로 도는 그 흐름의 스크립트. 표준 입력으로 사실(JSON)을 받고,
  실패하면(0 이 아닌 종료 — 표준 오류의 마지막 줄이 이유, 또는 시간 상한 300초) 건을 만들지 않고 그 이유로 거절한다.
  두 템플릿은 `scripts/pull-merge`(원본을 병합해 당긴다)를 가리키고, `scripts/pull-reset`(원본으로 덮어쓴다)도 들어 있다.
  병합이냐 덮어쓰기냐는 흐름이 정한다.
- 흐름 인스턴스의 건 화면: 사유 칸 하나를 결정 버튼들이 함께 쓰고(`Accept` 가 주 버튼), 본문은 두 열이다.

### Added — 글의 `flow`·`workspace`

- `POST /api/posts` 가 선택 필드 `flow` = `{"name", "role", "case"}`(흐름의 방의 소속)를 받아 저장하고, 목록이
  돌려준다. 일반 글에는 없다. 옛 데이터는 그대로 읽힌다(컬럼을 더할 뿐, 그 글들은 흐름의 방이 아니다).
- 모든 글의 JSON 에 작업 폴더의 절대 경로 `workspace` 가 실린다.
- 흐름의 방을 띄울 때만 환경에 위 네 값을 넣고 `PATH` 앞에 `<데이터 폴더>/flow-bin`(`forge` 하나 — 보드를 돌리는
  파이썬으로 `python -m agent_board.flow` 를 부른다)을 둔다. 일반 방의 환경은 종전 그대로다.
- 화면은 바뀌지 않았다.

## [1.50.4] - 2026-12-13

### Fixed — 브라우저 탭이 열려 있어도 보드가 끝난다

- 보드는 종료(SIGTERM·Ctrl-C) 때 열린 연결이 닫히기를 **끝없이** 기다렸다. 보드 목록 탭(`/api/events`)이나 방 화면이
  열려 있으면 보드가 끝나지 않았고, 옛 프로세스가 data_dir 잠금을 쥔 채 남아 다시 띄운 보드가
  `agent-board is already running on this data_dir` 로 거절됐다 — 탭을 닫아야 풀렸다.
- 이제 5초를 기다린 뒤 남은 연결을 끊고 끝난다. 끊긴 페이지는 스스로 다시 붙는다(새 보드가 뜨면 이어진다).
- 5초 넘게 걸리는 요청(큰 업로드 등)은 종료 때 끊긴다.

## [1.50.3] - 2026-12-12

### Fixed — agent-cli 읽기 실패를 기억하지 않는다

- 보드는 `agent-cli --version` 과 `agent-cli knobs --json` 을 한 번 읽고 결과를 프로세스 동안 기억했는데, **실패한 결과도** 기억했다.
  보드가 떠 있는 동안 agent-cli 를 업그레이드하다 한 번 읽기가 실패하면, 재시작할 때까지 ⚙ 관리 페이지에
  `The agent-cli version could not be read` 가 뜨고 방에 `--endpoint`·`--title` 을 넘기지 않았다. 노브 표는 말없이 모델 칸만 남았다.
- 이제 읽힌 결과만 기억한다. 실패는 다음 호출이 다시 읽으므로 agent-cli 가 고쳐지면 보드 재시작 없이 풀린다.
- 읽힌 버전·표는 종전처럼 기억한다 — agent-cli 를 새 버전으로 올린 뒤에는 보드 재시작이 여전히 필요하다.

## [1.50.2] - 2026-12-11

### Fixed — 모델 프로브가 방과 같은 인증서 설정을 쓴다

- ⚙ 관리 페이지의 모델 프로브는 `httpx` 로, agent-cli(방·부트 조회·자동 탐지)는 `requests` 로 모델 서버를 불렀다. 사내 인증서를
  `REQUESTS_CA_BUNDLE` 로만 잡은 머신에서는 방은 붙는데 프로브만 `CERTIFICATE_VERIFY_FAILED` 로 실패했다.
- 프로브도 `requests` 로 부른다 — 인증서(`REQUESTS_CA_BUNDLE`·`CURL_CA_BUNDLE`)와 프록시 변수가 방과 같게 듣는다. `requests` 를 의존성에 적었다.
- 인증서를 `SSL_CERT_FILE` 로만 잡은 머신은 이제 프로브가 실패한다(그 설정은 agent-cli 방도 붙지 않는다) — `REQUESTS_CA_BUNDLE` 로 잡는다.

## [1.50.1] - 2026-12-11

### Fixed — Anthropic 서버의 모델 프로브 주소

- ⚙ 관리 페이지의 모델 프로브가 provider `anthropic` 서버에 `{base_url}/v1/models` 를 불렀다. agent-cli 는 `base_url` 에
  `/v1` 을 담아 쓰므로(`{base_url}/messages`) 방이 도는 설정에서는 주소가 `/v1/v1/models` 가 되어 프로브가 실패했다.
- 이제 provider 와 무관하게 `{base_url}/models` 하나다 — agent-cli 의 부트 조회와 같은 주소. provider 가 가르는 것은 헤더뿐이다.
- `base_url` 을 `/v1` 없이 저장한 Anthropic 서버는 프로브가 실패한다(그 설정은 agent-cli 방도 뜨지 않는다) — `base_url` 끝에 `/v1` 을 적는다.

## [1.50.0] - 2026-12-05

> agent-cli v10.180.0 의 영상 입력 키. 그 미만의 방은 두 키를 읽지 않는다(무해).

### Added — 모델 편집의 영상 두 칸

- 모델 편집 폼에 **`video_input`**(적지 않음 · `video_url` · `file` · `input_video`)과 **`separate_media`**(체크). 영상은 탐지하지
  않으므로 여기서 적는 값이 전부다 — `video_url` 은 oMLX 로 확인했고, `file`·`input_video` 는 각 서버의 문서에서 가져온 모양이라 살아 있는 서버로 확인하지 않았다.
- 모델 표에 **video** 칸(값, 한 요청에 한 종류면 `· separate`).
- 저장은 모르는 `video_input` 값·불리언 아닌 `separate_media` 를 거절한다(agent-cli 는 모르는 `video_input` 에서 부팅을 멈춘다).
- 종전엔 폼이 아는 키만 저장해, 손으로 적은 두 키가 그 모델을 한 번 저장하면 사라졌다.

## [1.49.0] - 2026-11-26

> agent-cli v10.165.0 이상의 방에서 보인다(`status.json` 의 `waiting`·`agents.waiting`). 그 미만의 방은 종전과 같다.

### Changed — 기다림을 기다림으로

- 카드 상태에 **`Waiting`** — main 이 제자리에서 기다리는 중(작업·에이전트의 회신 등, 일하는 에이전트 없음). 점은
  Responding 과 같은 색이고 깜박이지 않는다. 종전에는 기다리는 main 도 `Responding` 이었다.
- `Responding` 은 main 이 일하는 중(모델 호출·도구)일 때만. main 이 에이전트의 회신을 기다리고 그 에이전트가 일하면
  `Agents working`.
- 상태는 표 하나에서 위에서부터 처음 맞는 것: `❗ Needs your reply` > `Responding` > `Checking result` >
  `Agents working` > `Waiting` > `Idle`/`Off`. 질문·확인을 기다리는 방은 여전히 `❗ Needs your reply`.
- 🤖 칩: 기다리는 에이전트가 있으면 `🤖 1/2 · ⏸ 1`, 툴팁은 그 에이전트를 `waiting` 으로.

## [1.48.0] - 2026-11-17

> **⚠ agent-cli v10.144.0 과 함께 올려야 합니다.** 모델 서버 설정이 서버 여러 개를 이름으로 저장하는 모양이
> 됐고, 옛 모양 파일은 읽지 않습니다 — admin 이 셋업 화면이 되고, 첫 서버를 저장할 때 옛 파일은
> `config.json.v1`·`models.json.v1` 로 이름만 바뀌어 남습니다.

### Added — 모델 서버 여러 개, 방마다 고르기

- admin: 왼쪽 서버 목록(`● default`·호스트·모델 수·방 수, `+ Add server`), 오른쪽 그 서버의 설정·Extra
  headers·모델 표. `Make default`, `Delete`(쓰는 방 수를 보여 주고 확인, 기본 서버는 못 지움). 서버가
  없으면 "Add your first server" 셋업 화면 → 저장 → 모델 조회 → 기본 모델 고르기. agent-cli 가 10.144.0
  미만이면 맨 위 안내.
- 새 글 폼: Server 선택(기본 = 선택된 서버) — 바꾸면 Model 선택지가 그 서버의 것으로, 그 서버의 기본 모델이
  골라진다. 서버가 없으면 admin 으로 가는 안내. 글에 서버 이름을 기록하고 spawn 마다 `--endpoint` 로 넘긴다.
- 카드의 🖥 서버 칩(읽기 전용), 복제 폼이 원본의 서버를 미리 고른다. 지운 서버를 기억하는 방은 카드 안내 +
  Open 409 `endpoint_missing`. 옛 글은 방이 `web.json` 에 보고한 서버 이름을 배운다.
- API: `/api/endpoints`(이름·호스트만), `/api/models?endpoint=`, `/api/admin/endpoints[/{name}[/default·/models…]]`.

### Changed

- `/api/admin/config`·`/api/admin/models*` 는 서버별 `/api/admin/endpoints/{name}…` 로 옮겼다.
- admin 의 서버 저장은 바뀐 칸만 보내고, 서버는 저장 요청 시점에 파일을 다시 읽어 받은 키만 고친다 — 폼을 연
  뒤 방이 저장한 값(`default_model` 등)을 덮지 않는다.

## [1.47.1] - 2026-11-14

### Changed — admin 화면 다듬기 (여백·입력 컨트롤)

`/admin` 본문이 화면 왼쪽 끝에 붙어 있던 것과 브라우저 기본 모양 입력칸을 고쳤습니다. CSS 와 감싸는
요소 둘(`<main class="adm-main">`, 모델 표의 `.adm-table-wrap`)만 바뀌었고 `admin.js`·API 는 그대로입니다.

- 본문 좌우 20px(640px 이하 14px — 머리줄과 같은 거터), 최대 폭 72rem 왼쪽 정렬.
- config.json·models.json 두 섹션을 `--surface` 판(테두리·radius 10px)으로. 경로 노트는 제목 아래 고정폭 한 줄.
- 입력 한 벌: text·password·number·select(dialog 포함)가 메인 새 글 입력과 같은 모양 — hover 테두리,
  `:focus-visible` 은 `--focus-ring` 테두리 + `--accent-soft` 3px 그림자, placeholder `--muted`,
  select 는 인라인 SVG 화살표(어두운 테마 넷·light 각각), 체크박스 `accent-color`, `color-scheme` 으로
  스피너·빈 체크박스도 테마 명암을 따름. 같은 줄 버튼은 입력과 같은 높이.
- 표 머리 11.5px 대문자·`--text-2`, 행 hover `--surface-2`, 숫자 열 `tabular-nums`.
- 400px 폭에서 모델 표가 페이지를 가로로 밀던 것(scrollWidth 717)을 표 안 가로 스크롤로 — 페이지는 400.
- 좁은 화면에서 폼·dialog 는 라벨 위·입력 아래 한 열.

## [1.47.0] - 2026-11-14

### Added — admin 의 Extra headers (agent-cli `extra_headers`)

모델 서버로 가는 요청에 임의 헤더(`x-service-id` 등)를 붙이는 agent-cli v10.134.0 의
`extra_headers` 를 admin 에서 편집합니다. config.json 폼 아래 표 — 행마다 체크박스(켬)·name·
value(`type=password`)·Remove, `+ Add header`, 저장은 기존 `💾 Save` 와 함께.

- `GET /api/admin/config` 에 `extra_headers: [{name, value, enabled}]` — 값은 api_key 처럼 `***`
  (빈 값은 빈 문자열). 평문 값은 브라우저로 나가지 않습니다.
- `PUT` 은 목록 전체를 받아 저장 — `***` 는 같은 이름(대소문자 무시, 같은 이름이 여럿이면 순서대로)
  의 저장된 값 유지, 저장된 적 없는 이름에 `***` 면 400. 검증은 agent-cli 의
  `validate_extra_headers` 하나(규칙이 둘이 되지 않게) — 위반이면 이름만 담은 400, 파일은 그대로.
  agent_cli 를 import 할 수 없으면 탐지 경로와 같은 친절한 오류.
- 모델 목록 프로브(`list_served_models`)의 헤더를 보드 자체 코드 대신 agent-cli
  `credentials_from_config(cfg).headers(provider)` 로 만듭니다 — 런타임과 같은 모양이고 켜진 추가
  헤더가 같이 갑니다. Anthropic 프로브는 이제 `anthropic-version` 다음 `x-api-key`(키가 있을 때만)
  순서입니다(종전 `x-api-key` 를 빈 키여도 먼저 보냈음). 🔍 Detect 는 새 서명(`Credentials`)으로
  agent-cli 탐지기를 부릅니다.
- 원격 경고(AUDIT B-2)가 추가 헤더도 셉니다: `sends the API key and 2 extra headers to a remote host`
  (값 없이 개수만). 키 없이 추가 헤더만 있어도 경고합니다.
- 실브라우저 테스트 `tests/browser/test_admin_headers.py`(추가·끄기·지우기·저장·다시 열기에서 `***`,
  금지 이름 거절). 실브라우저 스택은 이제 admin 이 편집할 config 를 테스트 디렉터리에 둡니다.

**필요한 agent-cli: ≥ 10.134.0** — 그 미만이면 admin 의 Extra headers·모델 목록 프로브·🔍 Detect
가 오류입니다(보드 CI 는 agent-cli main 을 깔므로 agent-cli 머지 뒤에 이 판이 따라갑니다).

## [1.46.2] - 2026-11-14

### Changed — 교차 저장소 계약 테스트가 agent-cli 의 새 모듈 경로를 읽는다

agent-cli v10.133.12 가 `web.json`·`status.json` 을 쓰는 모듈을 `agent_cli.web.instance_file`
에서 `agent_cli.instance_file` 로 옮겼습니다(렌더러가 web 패키지를 지연 import 하던 매듭을 푼 것).
보드 제품 코드는 이 모듈을 import 하지 않고 파일만 읽으므로 동작은 그대로이고, agent-cli 가 쓴
`status.json` 을 보드 파서로 읽어 보는 계약 테스트 둘(`tests/test_sessions.py`)의 import 경로만
바꿨습니다. 이 두 테스트는 같이 깔린 agent-cli 가 v10.133.12 이상이어야 돕니다.

## [1.46.1] - 2026-11-13

### Changed — README 는 설치·사용 예시만

`README.md` 를 처음 온 사람이 읽을 순서로 줄였습니다: 무엇인가 → 요구사항 → 설치·실행 →
글 만들기·방 열기·카드 읽기·관리(스크린 캡처 세 장, `docs/images/`) → 더 보기. 사용자 설치
명령(`pip install "git+ssh://…/agent-board.git"`)을 먼저 적고 개발 설치는 "개발" 절로 옮겼습니다.
레퍼런스(상태·칩, 새 글과 노브, 열기·재실행·유지·삭제, 복제, 예약, admin, 탭 가드, 환경변수,
로그, agent-cli 버전별 기능)는 `docs/REFERENCE.md`, 게이트웨이와 caddy 배포는 `docs/DEPLOY.md`
로 옮겼습니다. 옮기면서 지금 코드와 어긋난 서술을 고쳤습니다 — 없어진 카드 모델 드롭다운과
"모델 변경" 항목을 지우고, 화면 라벨을 실제 문자열(`Create clone`·`Cancel`·`Open`·`Keep`·
`🔍 Detect`·`🗑 Clean up all missing`·`Answer in the room`·admin 표의 `grammar` 열)로 맞추고,
`❗ Needs your reply` 상태와 환경변수 `AGENT_BOARD_ALLOW_UNAUTH_LAN`·`AGENT_BOARD_AGENT_CLI_CONFIG`
를 더했습니다. 가드 `tests/test_readme_brief.py` 가 README 길이(150줄)·버전 이력 없음·그림(있고
1 MB 이하, 안 쓰는 그림 없음)·세 문서의 상대 링크와 앵커를 지킵니다. 제품 동작은 바뀌지 않았습니다.

## [1.46.0] - 2026-11-10

### Added — 🧵 작업 칩

방이 `status.json` 에 쓰는 돌고 있는 백그라운드 작업 요약(`jobs: {count, list: [{id, pid,
owner, command, started_at}]}`, agent-cli v10.121.0)을 카드에 `🧵 N` 칩으로 보입니다. 뷰어가
없는데도 방이 꺼지지 않는 이유(돌고 있는 작업은 방의 할 일이라 `--idle-timeout` 이 거두지
않는다)가 카드에 보입니다. 마우스를 올리면 작업마다 `#N 명령 — started HH:MM` 이 나옵니다 —
경과가 아니라 시작 시각이라 툴팁이 낡지 않습니다. 칩은 📋 칩 뒤에 서고 `status.json` 이 바뀌면
다른 배지처럼 실시간으로 따라 바뀝니다. 필드가 없는 방(구버전 agent-cli·꺼진 방·작업 없음)은
칩이 없고, 모양이 깨진 값은 무시합니다. 멈추는 곳은 방 안의 🧵 칩 ■ 입니다 — 보드는 방에
쓰지 않습니다. `/api/posts` 의 각 글에 `jobs`(없으면 `null`)가 실립니다.

## [1.45.0] - 2026-11-08

### Added — 🔁 제자리 배지

방이 `status.json` 에 쓰는 제자리 요약(`stuck: {turns, since_turn, asking}`, agent-cli
v10.120.0)을 카드에 `🔁 N turns` 배지로 보입니다. 방의 main 런이 새 결과 없이 N 턴째 돌고
있다는 뜻이고, 마우스를 올리면 `No new results for N turns` 가 나옵니다. 방이 멈춰 사람에게
Continue/Stop 을 묻는 중이면(`asking: true`) 배지가 경고색이 되고 툴팁에
`— waiting for your answer in the room` 이 붙습니다. 배지는 상태 라벨 바로 뒤·📋 칩 앞에
서고, `status.json` 이 바뀌면 다른 배지처럼 실시간으로 따라 바뀝니다. 필드가 없는 방(구버전
agent-cli·꺼진 방·제자리 아님)은 배지가 없고, 모양이 깨진 값(`turns` 가 정수가 아님)은
무시합니다. 답은 방에서 합니다 — 보드는 방에 쓰지 않습니다. `/api/posts` 의 각 글에
`stuck`(없으면 `null`)이 실립니다.

## [1.44.0] - 2026-11-08

### Added — 📋 열린 항목 칩

방이 `status.json` 에 쓰는 열린 항목 장부 요약(`open_items: {count, ids, oldest_turns,
budget_left}`, agent-cli v10.119.0)을 카드에 `📋 N` 칩으로 보입니다. 모델이 아직 갚아야 할
항목(사람 요청 `u-`·메일 `n-`·회신 빚 `r-`·질문 `q-`)의 수이고, 칩에 마우스를 올리면 id 가
열린 순서로 `u-2 · n-1 · r-1` 처럼 나옵니다. 되묻기 예산이 바닥나면(`budget_left` 0) 칩이
경고색이 됩니다. 칩은 상태 배지 바로 뒤에 서고, `status.json` 이 바뀌면 다른 배지처럼 실시간으로
따라 바뀝니다. 필드가 없는 방(구버전 agent-cli·꺼진 방)이나 항목이 0 이면 칩이 없습니다.
보드는 수만 보이고 상세는 방의 📋 띠에서 봅니다 — 보드는 방에 쓰지 않습니다. 모양이 깨진 값
(`count` 가 정수가 아니거나 `ids` 가 문자열 목록이 아님)은 무시합니다. `/api/posts` 의 각 글에
`open_items`(없으면 `null`)가 실립니다.

## [1.43.1] - 2026-11-07

### Fixed — 게시글 카드가 창 폭을 쓰지 않던 것

게시글 목록 컨테이너의 폭 상한(`max-width: 880px`, v1 초기 프론트부터)을 없앴습니다. 카드의
오른쪽 묶음(상태·모델 칩·시계·톱니·Keep·새로고침·Clone·Open·휴지통)은 자기 폭을 다 가져가고
왼쪽(제목·에이전트·id·시각)이 나머지를 받는 구조라, 1920px 창에서도 왼쪽 열이 79px 로 눌려
에이전트 이름이 잘리고 시각이 세 줄로 접혔습니다. 좁은 창의 줄바꿈(640px 미디어 쿼리)은 그대로입니다.

## [1.43.0] - 2026-11-07

### Changed — 📋 복제는 심링크를 링크로 보존 (감사 B-11 닫힘)

방을 복제할 때 폴더 안의 심링크를 **링크 그대로** 새 방에 만듭니다. 종전엔 링크를 따라가
가리키는 내용 — 워크스페이스 밖의 `/etc` 나 홈 디렉터리까지 — 을 실제 파일로 복사했습니다.
이제 안을 가리키든 밖을 가리키든 깨졌든 규칙은 하나("방에 있는 것을 그대로")이고, 건너뛰거나
거절하거나 경고하지 않습니다. 직접 고른 항목이 링크여도 링크로 복사됩니다(종전엔 밖을 가리키는
링크를 고르면 복제가 실패했습니다). 상대 링크(`../shared/x`)는 대상도 함께 고르면 새 방 안에서
풀리고, 아니면 깨진 링크로 남습니다. 복제 트리에서는 🔗 로 보이며 고를 수 있지만 펼칠 수는
없습니다. 진행바의 파일 수·바이트는 링크를 세지 않습니다(복사되는 내용이 없어서).

### Added — 모달을 닫은 뒤 복제가 실패하면 토스트

복제 중 `Close` 로 모달을 닫은 뒤(또는 페이지를 새로 열어 카드만 보던 중) 복제가 실패하면,
카드가 롤백으로 사라지면서 `Clone failed: <사유>` 토스트가 납니다. 종전엔 사유가 10분 동안
`GET /api/posts/{id}/clone` 에만 남았습니다. 모달이 열려 있으면 종전처럼 모달에만 보입니다.

## [1.42.0] - 2026-11-07

### Added — 📋 복제 진행바, 모달은 명시적으로만 닫힘

사용자 요청 둘: 방 복제에 진행바가 있으면 좋겠다, 복제 창을 띄운 채 다른 곳을 누르면 창이
사라진다.

- **복제는 서버의 백그라운드 작업**입니다. `POST /api/posts`(clone 포함)는 방을 만들고 작업을
  시작한 뒤 바로 돌아오고, 진행은 새 `GET /api/posts/{id}/clone`(`state`·바이트·파일 수·지금
  파일·실패 사유)이 알려 줍니다. 모달에는 진행바와 `Cloning… 12.3M / 48.0M · 37 / 120 files ·
  <파일>` 줄이 나오고, 끝나면 모달이 저절로 닫힙니다. 큰 파일도 4 MiB 조각으로 복사하며 바가
  움직입니다.
- 복제 중 `Close`(✕·Esc 도 같음)는 **모달만 닫습니다** — 작업은 계속되고 그 글의 카드가
  `Cloning… N%` 와 작은 바를 보여 줍니다. 끝날 때까지 열기·🔄·📋 Clone 은 숨고, 서버도 열기·
  재시작을 409 `cloning` 으로 거절합니다.
- **바깥 클릭으로는 닫히지 않습니다.** ✕·Cancel·Esc 만 닫습니다.
- 실패(경로 이상 등)는 종전처럼 방을 되돌리고 모달에 사유를 보여 줍니다 — 다만 이제 POST 의
  400 이 아니라 작업의 `failed` 로 옵니다.

**알아 둘 것**: 진행 상태는 보드 프로세스 메모리에만 있습니다. 복제 중에 보드를 재시작하면
작업은 사라지고 반쪽 방이 남습니다(복구하지 않습니다 — 지우고 다시 복제하세요). 복제
취소(서버 작업 중단)는 없습니다.

## [1.41.0] - 2026-10-25

### Changed — 🧠 사고 노브는 on/off 둘 (agent-cli ≥ 10.72.0 짝)

agent-cli 10.72.0 이 사고 노브를 `off`/`on` 스위치 하나로 줄이고 `auto` 선택지와 정도
노브 `reasoning_effort` 를 삭제했습니다(정도는 모델마다 키·어휘가 달라 하니스가 번역하면
조용히 틀려서 — 서버·모델 기본값에 맡깁니다). 보드는 `agent-cli knobs --json` 표를 읽어
그리므로 코드 변경은 없고, 새 글 ⚙ Advanced 의 🧠 셀렉트가 둘로 줄고 노력 줄이 사라집니다.
테스트 픽스처의 가짜 표를 새 모양에 맞췄습니다.

**저장된 글 주의**: 종전에 `thinking: auto` 로 저장한 글은 다음 🔄 재시작에서 agent-cli 가
`auto` 를 거절해 방이 뜨지 않습니다(부트 사유에 `expected one of off, on` 이 보입니다).
복제(새 글 폼은 원본 노브로 채워짐)해서 🧠 를 `on`/`off` 로 고르면 됩니다. 저장된
`reasoning_effort` 값은 표에 없는 노브라 spawn 에서 조용히 빠집니다.

## [1.40.0] - 2026-10-24

### Added — 글 제목을 방에 (agent-cli ≥ 10.71.0 `--title` 짝)

방을 띄울 때 글의 topic 을 `--title` 로 넘깁니다. agent-cli 10.71.0 은 이것을 헤더 첫
자리·브라우저 탭(`<제목> · agent-cli`)·배너 `Title:` 줄·`web.json` 에 보이고 세션 메타에
남깁니다 — 방을 여럿 열어도 탭만 보고 고를 수 있습니다. 제목의 주인은 글이고 spawn
마다 넘기므로 바꾼 제목은 다음 🔄 재시작에 들어옵니다(떠 있는 방엔 쓰지 않는 거울
규칙). 제목 수정 UI 는 넣지 않았습니다(당장 필요 없음 — 사용자 결정). 구버전·버전
미상 agent-cli 에는 넘기지 않습니다(모르는 옵션은 부트에서 거절돼 방이 안 뜹니다).

## [1.39.0] - 2026-10-24

### Added — 모델 편집기의 기본 샘플링 `temperature`·`top_p` (agent-cli ≥ 10.69.0 짝)

어드민 models.json 표에 `sampling` 열(`T 0.2 · p 0.95` / `—`=키 없음), 편집 폼에 숫자
칸 둘(temperature 0~2 · top_p 0~1). agent-cli 10.69.0 의 🎲 샘플링 노브는 세 층 —
세션 노브 > models.json 엔트리 > 서버 기본 — 으로 값을 정하는데, 가운데 층(모델별
기본값)을 적는 UI 가 이 편집기뿐입니다(하니스의 프로브는 이 두 키를 채우지 않습니다).
빈 칸 = 키를 적지 않음(서버 기본), 범위 밖·숫자 아님은 저장 거절(400). 세션 노브
쪽(새 글 ⚙ Advanced 의 🎲 두 줄, 카드 칩, spawn 인자)은 `agent-cli knobs --json` 표에서
자동으로 늘어 보드 코드 변경이 없습니다.

## [1.38.0] - 2026-10-23

### Added — 모델 편집기의 `supports_vision` (agent-cli ≥ 10.68.0 짝)

어드민 models.json 표에 `vision` 열(✓/✗/`?`=키 없음), 편집 폼에 3값 선택(미기록 /
true / false). 편집기에 `supports_thinking`·`supports_grammar` 는 있었는데 vision 만
없어서 손으로 파일을 열어야 했습니다. 미기록이면 인스턴스가 첫 이미지에서 한 번
프로브하고, agent-cli 10.68.0 부터는 그 판정을 엔트리의 빠진 키에 적습니다.

## [1.37.0] - 2026-10-21

### Changed — 화면 문자열 영어 단일화 (agent-cli ≥ 10.62.2 짝)

보드·어드민 화면의 사용자 문자열(카드 상태 "Responding/Idle/Off/Agents working/
Checking result/❗ Needs your reply", 버튼 "Open/Clone/Keep", 새 글·복제 폼, 노브
패널, 토스트, 어드민 표·사유)과 서버 오류 문구를 전부 영어로 — agent-cli 가
v10.62.0~10.62.2 에서 같은 결정을 했고, 보드가 그대로 보여 주는 노브 표(`agent-cli
knobs --json`)도 이제 영어라 한 화면에 두 언어가 섞이지 않습니다. 주석·docstring·
문서는 한글 그대로. 회귀 가드 `tests/test_ui_english.py` 가 정적 파일의 주석 밖
한글을 막습니다.

## [1.36.0] - 2026-10-17

### Changed — 보드는 방의 거울 (agent-cli ≥ 10.46.0 짝)

모델을 포함한 세션 노브는 **새 글 폼(`⚙ 고급`)에서 한 번** 받고, 그 뒤엔 방 안의
칩에서 바꿉니다. 보드는 방이 `status.json` 에 보고한 `knobs` 를 카드(🤖 모델 칩·
노브 칩·`⚙` 읽기 전용 패널)에 보여 주고 기록해, 다음 재시작에 같은 플래그로
돌려줍니다 — 방에서 🤖 로 바꾼 모델이 재시작 뒤에도 남습니다(종전엔 보드의 옛
모델로 되돌아갔습니다). 폼의 컨트롤과 spawn 플래그는 `agent-cli knobs --json` 의
표에서 나오므로 보드에 노브 이름이 박혀 있지 않습니다.

### Removed

- 카드의 모델 드롭다운, `POST /api/posts/{id}/model`, "아무도 안 볼 때만 변경"
  게이트(busy/viewers 409)와 force-active 재spawn. 뜰 수 없는 방은 📋 복제로
  다른 모델을 골라 이어갑니다.
- `posts.model_id` 컬럼 — 첫 열기에 `knobs["model"]` 로 옮깁니다(멱등).

### Added

- `GET /api/knobs/spec` (표, 구버전 agent-cli 면 `full: false` → 폼 숨김),
  `POST /api/posts` 의 `knobs`(표로 검증, 400 `bad_knob`), 복제 폼의 노브 프리필.

## [1.35.0] - 2026-10-17

### Added — 카드 상태 "결과 확인 중" (agent-cli ≥ 10.42.0 세션 감사자 짝)

agent-cli 10.42.0 의 세션 감사자(`AGENT_CLI_AUDITOR` / 🔎 칩)는 팀원이 아니라
하니스 작업이라 🤖 칩에 들지 않습니다. 대신 인스턴스가 `status.json` 과
`/api/health` 에 `auditing`(감사 런 진행 중)을 적고, 보드는 main 이 유휴일 때
그 값을 🟠 **결과 확인 중** 으로 그립니다. 우선순위는 ❗ 응답 필요 > 응답 중 >
결과 확인 중 > 에이전트 작업 중 > 대기. 구버전 인스턴스는 키가 없어 종전과
같습니다.

## [1.34.2] - 2026-10-05

### Fixed — 새 글 줄의 모델 선택 높이가 제목 입력과 달랐던 것

제목 입력·모델 선택·`+ 새 글` 버튼이 각자 브라우저 기본 높이로 그려져
(Chromium 실측 34 / 35 / 33.6px) 줄이 어긋나 보였습니다. 줄을 늘여 맞춤
(`align-items: stretch`)으로 바꿔 셋이 같은 높이(36px)가 됩니다. 모델 선택의
글꼴도 입력과 같게 맞췄습니다.

## [1.34.1] - 2026-10-05

### Fixed — 모델 탐지가 "쓸 수 없는 모델" 에서 500 을 내던 것

관리 화면의 🔍 탐지를 컨텍스트 창이 agent-cli 최소치(16,384) 미만인 모델에
누르면 `Internal Server Error` 와 traceback 이 났습니다. agent-cli 의 탐지기는
이 경우를 `None` 이 아니라 `UnsupportedModelError` 로 알리는데 보드가
`AdminError` 만 잡았기 때문입니다. 이제 사유 문구가 그대로 화면에 뜹니다
(예: `context window 8,192 is below the 16,384 minimum`).

## [1.34.0] - 2026-10-04

### Changed — 예약을 agent-cli 세션으로 넘김 (agent-cli 10.12.0 짝, 호환 없음)

보드는 더 이상 스케줄러가 아닙니다. 예약은 그 방의 agent-cli 세션이 소유하고
그 프로세스가 발화합니다(세션 폴더의 `schedules.json`). 보드 없이 쓰는
`agent-cli web`/`run` 에서도 예약이 동작하게 하려는 변경입니다.

- **삭제**: `scheduler.py` · `sched_contract.py` · `cron.py`, `schedules` 테이블,
  예약 API 여섯 개(`/api/posts/{id}/schedules`, `/api/schedules/...`), 카드의
  예약 패널, spawn 시의 `AGENT_CLI_SCHEDULER` env, 워크스페이스 파일 계약
  (`schedule-requests.jsonl` / `schedule-state.json`).
- **남는 것**: 카드의 ⏰ 개수 배지와 놓친 예약 안내(세션 폴더의 파일을 읽기만
  한다 — `session_schedules.py`). 목록·추가·실행/건너뛰기는 방 화면의 ⏰ 서랍.
- **다시 띄우기** (`ScheduleReviver`): 켜진 예약이 있는 방의 인스턴스가 죽으면
  보드 기동 때와 죽음 감지 때 다시 띄웁니다. 방 하나당 60초에 한 번.
- **일회성 이전**: 첫 기동 때 DB 의 예약을 각 방의 세션 폴더로 옮기고 테이블을
  지웁니다. 떠 있는 인스턴스는 먼저 멈춥니다(예약 파일은 기동 때만 읽습니다).
  세션이 없는 방의 예약은 로그에 남기고 버립니다.
- **복제**: 예약 파일·이력·세션 잠금은 복제본에 복사하지 않습니다.

## [1.31.3] - 2026-09-30

### Changed — 파일 계약의 식별자 키 `schedule_id` → `id` (agent-cli 9.25.4 짝, 호환 없음)

`schedule-requests.jsonl` 의 `delete` 요청, `schedule-state.json` 의 스케줄
행과 `add` 결과가 식별자를 `id` 로 부릅니다. agent-cli 의 `schedule` 도구가
`id` 하나로 통일되면서(다른 도구가 전부 `id` 라 모델이 `schedule_id` 를 끝내
쓰지 못했다) 파일 계약도 같은 철자로 맞췄습니다. 옛 cli 의 `schedule_id`
삭제 요청은 "no such schedule" 로 거절됩니다 — cli 9.25.4 이상과 짝지어
쓰세요. DB 열·REST 경로(`/api/schedules/{schedule_id}`)는 보드 내부라 그대로.

## [1.31.2] - 2026-09-30

### Fixed — ⏰ 예약 패널이 카드 밖으로 넘치던 것

패널(`.sched-panel`)은 카드의 flex 항목이라 기본 `min-width:auto`, 즉 내용의
최소 폭을 갖는다. 프롬프트 행이 `white-space:nowrap` 이라 긴 프롬프트 한 줄이
곧 최소 폭이 되어, 패널과 추가 폼이 카드를 넘어 화면 가로 스크롤을 만들었다
(2an3cv, 프롬프트 300자 × 5건). `min-width:0` 으로 카드 폭에 가두고,
프롬프트는 말줄임 대신 **줄바꿈해 3줄까지** 보이며 클릭하면 전부 편다.

### Changed — 예약의 목적지 표시

각 행의 `as ⏰ Scheduler` 를 `→ main as ⏰ Scheduler` 로, 패널 머리말을
"발화 시 이 글의 main 에 채팅으로 주입" 으로. 표시 이름만 보여서는 어느
에이전트가 받는지 알 수 없었다 — 예약은 언제나 그 글의 main 에 채팅으로
들어가며 특정 에이전트로 보내는 예약은 없다. 동작 변경 없음.

## [1.31.1] - 2026-09-26

### Changed — `supports_grammar` 미기록의 뜻 (agent-cli 9.24.0 짝)

agent-cli 가 부트 프로브를 없앴습니다(모델 서버가 바쁠 때 그 요청 하나에
인스턴스 열기가 수십 초 밀리는 것을 실측). 이제 키가 없으면 인스턴스의 📐 는
**미확인으로 잠기고**, admin 의 감지(프로브)를 돌리면 판정이 채워집니다. 편집
폼의 첫 항목 라벨·툴팁과 README 를 그 뜻으로 고쳤습니다. 동작 변경 없음.

## [1.31.0] - 2026-09-26

### Added — 📐 문법 제약 표시 (agent-cli 9.24.0 짝)

- 글 카드: 문법 제약 디코딩이 실리는 세션에 📐 배지. 소스는 인스턴스의
  `status.json`(폴백 `/api/health`)의 additive `grammar` — 구버전 인스턴스는
  키가 없어 배지도 없다.
- admin models.json: 표에 `문법` 열(✓/✗/`?`), 편집 폼에 `supports_grammar`
  3값(auto/true/false). auto 는 필드를 **적지 않아** 인스턴스가 첫 요청 전에
  프로브하도록 둔다 — 모름을 false 로 뭉개지 않는다.

### Fixed — 두 글을 연달아 열면 두 번째 인스턴스가 포트 충돌로 죽던 것

사용자 제보(2026-09-26 08:23): `RuntimeError: instance for y9cs76 did not
become ready`. 인스턴스 로그엔 `[Errno 48] address already in use (50000)`.
5초 전에 연 다른 글(yg8q18)도 50000 을 받았습니다.

- **원인.** `pick_free_port` 는 "지금 bind 되는가"만 봅니다. `agent-cli web`
  은 스폰 후 실제로 bind 하기까지 몇 초가 걸려(임포트·세션 복원·프로브), 그
  창 안에서 다른 글을 열면 같은 포트가 다시 나왔습니다. 보드가 나눠 준 포트를
  어디에도 기억하지 않는 게 빈틈이었습니다.
- **수정.** 오케스트레이터가 스폰 중인 포트 집합(`_ports_in_flight`)을 들고
  `pick_free_port(exclude=…)` 로 건너뛰게 합니다. 스폰이 끝나면(ready 든 실패든)
  풉니다. agent-cli 쪽 변경 없음 — cli 는 받은 포트를 bind 할 뿐입니다.
- 테스트: 스폰이 진행 중인 동안 들어온 두 번째 open 이 다른 포트를 받는지,
  실패한 스폰의 예약이 풀리는지, 좁은 범위 스캔에서 예약 포트를 건너뛰는지.

## [1.30.1] - 2026-09-22

### Fixed — 제목 엔터 시 같은 글이 두 개 생기던 것

사용자 제보: "게시글 제목을 쓰고 엔터를 치면 같은 이름으로 2개가 만들어질 때가
있네." **한글로 칠 때만** 재현되는 것이 단서였습니다 — 이중 발화 경로가 둘입니다.

- **IME 조합 확정.** 한글 조합을 Enter 로 확정하면 `keydown` 이 한 번
  (`isComposing=true`), 실제 제출로 또 한 번 — 둘 다 같은 제목을 읽습니다. 보드
  전체에 `isComposing` 검사가 하나도 없었습니다(agent-cli 쪽은 이미 쓰고 있습니다).
- **진행 중 가드 부재.** `create()` 가 입력을 `await` **뒤에** 비워서, 요청이 떠
  있는 동안 들어온 두 번째 호출이 같은 값을 그대로 통과시켰습니다. `submitClone()`
  도 같습니다 — `.disabled` 는 **버튼 클릭만** 막고 Enter 경로는 그대로 들어옵니다.

`tests/browser/test_create_post.py` 가 실브라우저로 두 경로를 다 재현합니다
(`AGENT_BOARD_BROWSER_TESTS=1`).

### Added — 릴리스 자산 자동 첨부

`.github/workflows/release.yml`: 릴리스를 발행하면 wheel + sdist 를 빌드해
붙입니다. 손으로 올리던 절차라 v1.29.0 은 sdist 가 빠져 있었습니다. 태그와
`agent_board.__version__` 이 어긋나면 올리기 전에 멈춥니다.

## [1.30.0] - 2026-08-30

> ⚠ **기존 설치는 마이그레이션이 필요합니다.** 워크스페이스 루트 이름과 post_id
> 형식이 둘 다 바뀝니다. 보드와 인스턴스를 **모두 정지한 뒤**
> `python scripts/migrate_short_post_ids.py` (드라이런) →  `--apply` 를 실행하세요.

### Changed — 워크스페이스 경로를 짧고 추적 가능하게

`post_id` 는 세 가지를 겸합니다: `posts` PK · 라우트 `/s/<post_id>` · **워크스페이스
디렉토리명**. `uuid4().hex`(32자)는 앞의 둘엔 문제없었지만 세 번째가 나빴습니다 —
디스크의 `cf2dad8ec6894e6583a72b0ba02fe98e` 가 어느 글인지 알 수 없었고, 절대경로가
파일 조작마다 에이전트 컨텍스트에 실려 들어가는데(경로는 `action_input` 으로 매 턴
재공급되고 compaction 파일 목록에도 누적) hex 는 토큰 효율이 나쁩니다.

- **post_id: 6자 소문자 base32** (`agent_board.ids`). Crockford 에서 혼동 글자
  `i`/`l`/`o`/`u` 를 뺀 32자 알파벳, `secrets` 추첨.
  - **소문자 전용** — 대소문자 무시 파일시스템(macOS/Windows)에서 서로 다른 PK 가
    **같은 디렉토리**가 되는 것을 막습니다.
  - **`random` 이 아니라 `secrets`** — 기본 `board-proxy` 게이트웨이는 `/s/<id>` 에
    인증이 없어 id 가 인스턴스를 가리는 유일한 가드입니다.
  - **엔트로피는 줄었습니다**: 32^6 ≈ 1.07e9(약 30비트, uuid4 의 122비트에서 감소).
    보드가 localhost 이거나 `caddy_basic_auth` 뒤에 있다는 전제에서 충분합니다.
    직접 노출한다면 `ids.ID_LENGTH` 를 올리세요 — 모든 소비자가 id 를 불투명
    문자열로 취급하므로 그 상수 하나만 바꾸면 됩니다.
  - **할당**: `store.create_post` 가 PK 충돌과 **디렉토리 선점**(삭제가 덜 끝나 남은
    고아 디렉토리) 양쪽을 확인하고 재추첨합니다. 고아 디렉토리를 새 글에 물려주면
    남의 파일을 상속하게 되므로.
- **기본 워크스페이스 루트: `<home>/workspaces` → `<home>/ws`.** 경로의 나머지 절반도
  매번 컨텍스트에 실리므로. `AGENT_BOARD_WORKSPACES` 오버라이드는 그대로입니다.
- 합쳐서 경로가 약 33자 짧아집니다:
  `…/data/workspaces/cf2dad8ec6894e6583a72b0ba02fe98e/` → `…/data/ws/k7m2xq/`.
- **`workspace_for()` 의 "파생, 미저장" 불변식은 유지**됩니다 — 매핑 컬럼을 새로
  저장하지 않으므로 사용자 입력 경로가 없고 traversal·공유 충돌 위험도 그대로 0.

### Added

- **대시보드 카드에 워크스페이스 id 칩** (`.ws-id`, 클릭 = 복사). 짧은 랜덤 id 는
  그 자체로 어느 글인지 말해주지 않으므로, 이게 없으면 이번 변경은 토큰만 줄이고
  **매핑 문제를 그대로 남깁니다**. 디스크의 디렉토리명을 카드에서 되짚을 수 있습니다.
- **`scripts/migrate_short_post_ids.py`** — 기존 보드를 새 형식으로 이전. 워크스페이스
  루트를 먼저 옮기고(옛 기본 이름일 때만; `AGENT_BOARD_WORKSPACES` 를 지정한 운영자의
  선택은 건드리지 않음), 그다음 글마다 디렉토리 rename → 행/스케줄 FK 갱신을 글 단위
  트랜잭션으로 처리합니다. 디렉토리를 **먼저** 옮겨서, 중간에 죽어도 DB 가 존재하는
  디렉토리를 가리키게 둡니다(그 반대보다 복구가 쉬움). 기본은 드라이런.
  세션 히스토리 안에 이미 기록된 절대경로는 고치지 않습니다(고아 참조로 남음).

### Fixed

- id 칩의 복사가 `navigator.clipboard` **거부** 시에도 `execCommand` 로 폴백합니다.
  종전 패턴은 API 부재만 폴백하고 거부는 무시해, 권한 없는 컨텍스트(LAN http,
  헤드리스)에서 클릭이 조용히 아무 일도 안 한 것처럼 보였습니다.
- (테스트) `tests/browser/conftest.int_from` 이 post_id 를 hex 로 가정하던 것 수정 —
  새 알파벳에서 `ValueError` 였습니다.


## [1.28.1] - 2026-08-16

### Reverted

- **1.28.0 (Hypercorn TLS+HTTP/2+인증) 되돌림** — ASGI 서버를 다시 uvicorn 으로
  복귀. 1.28.0 에서 추가했던 Hypercorn 전환·`AGENT_BOARD_TLS_CERT/KEY`·컨트롤플레인
  인증(`auth.py`)·`/api/gateway` h2 필드를 모두 원복한다(`git revert`). 동작·의존성은
  1.27.0 과 동일. TLS/h2/인증 임베딩은 추후 재검토.

## [1.27.0] - 2026-08-16

### Added

- **예약 실행 표시 이름(nickname) 지정** — 스케줄 발화 시 주입되는 프롬프트가
  트랜스크립트·팀뷰에 표시될 이름을 예약별로 정할 수 있다. 사용자(추가 폼) 또는
  에이전트(파일 계약 `nickname` 필드)가 지정하며, 비우면 기본값 **`⏰ Scheduler`**.
  - **DB**: `schedules.nickname TEXT NOT NULL DEFAULT ''` 컬럼 추가. 마이그레이션은
    `PRAGMA table_info` 기반 additive `ALTER TABLE ADD COLUMN` 으로 재구성 —
    1.26.0 이전 DB 재열기 시 기본값 `''` 로 무손상 추가.
  - **저장 원본(`nickname`, `''` 허용) vs 표시값(`effective_nickname`) 분리**:
    API 목록·상태 뷰가 둘 다 노출해, 비어 있으면 `⏰ Scheduler` 로 귀속.
  - **발화**: `scheduler.fire` 가 `sched.nickname or "⏰ Scheduler"` 를
    `/api/input` 의 `nickname` 으로 주입.
  - **API/UI**: `POST /api/posts/{id}/schedules` 가 `nickname?` 수용; 목록 행에
    `as <표시이름>` 표기 + 추가 폼에 표시 이름 입력(선택) 추가.
  - 검증: board 유닛 추가(API add with/without nickname·contract add·상태 뷰
    effective_nickname·scheduler 기본값/커스텀 주입). 전체 364 통과.

## [1.26.0] - 2026-08-13

### Added

- **⏰ 게시글별 예약 실행 (schedules)** — `docs/schedule-design.md`. 게시글마다
  cron 식 주기로 LLM 요청을 자동 주입한다("매주 월 9시 주간 보고" 류).
  - **엔진**: `cron.py`(5필드 cron 파서/next·prev_fire/한국어 라벨 — 의존 0) +
    `scheduler.py`(**sleep-until-next + rearm** — 폴링 아님; 변이 시 즉시 재무장,
    300s 상한 = 시스템 sleep/시계점프 안전망; `last_fired_at` exactly-once 가드).
  - **발화 = spawn-then-inject**: 인스턴스가 꺼져 있으면 orchestrator.open
    (spawn-or-attach, `--resume`)으로 되살린 뒤 `/api/input` 에 주입 —
    `⏰ schedule` 닉네임 귀속(cli ≥ 8.9.0; 구버전은 '?' 로 표시). 주입은 큐잉이라
    busy 인스턴스에도 안전(턴 경계 주입).
  - **놓친 발화 = 자동실행 없이 질문** (사용자 결정): 보드/머신 다운으로 지나친
    발화는 `missed` 로 스탬프되어 카드 배너에서 **[지금 실행] [건너뛰기]** 를
    묻는다. 여러 주기 놓쳐도 질문 1건. fire 실패(스폰 실패 등)도 missed 로 강등.
  - **DB**: `schedules` 테이블(post 종속, `IF NOT EXISTS` additive — 구 DB 무손상).
    글 삭제 시 스케줄 cascade 삭제.
  - **API 6종**: GET/POST `/api/posts/{id}/schedules`, DELETE
    `/api/schedules/{sid}`, `/toggle`, `/run-now`, `/dismiss-missed`. 뮤테이션은
    scheduler rearm + SSE post_update push(`schedules` 요약이 post 행에 동봉).
  - **UI**: 카드 ⏰ 버튼(+개수 배지) → 패널(👤/🤖 소스 배지·cron 라벨·다음 발화·
    ON/OFF·▶즉시실행·🗑) + 추가 폼(cron 프리셋 도우미) + 놓친 예약 warn 배너.
  - **에이전트 파일 계약** (`sched_contract.py`): 에이전트가
    `<ws>/.agent-cli/schedule-requests.jsonl` 에 add/delete/list 를 append 하면
    live 스캐너(기존 1s 루프에 stat 1개 추가 — 새 폴링 0)가 반영하고
    `schedule-state.json` 으로 ack. **에이전트 등록분 post 당 5개 캡**, 자기 post
    만 접근(파일 위치로 자연 격리), 오프셋 idempotent(재처리 없음), 기동 시
    catch-up. spawn env `AGENT_CLI_SCHEDULER=1` 전달(일반화 신호 — cli ≥ 8.9.0 이
    schedule 도구 등록, 구버전 무시).
  - **상시성 전제**: `deploy/com.agentboard.plist`(macOS launchd, KeepAlive) 신규 —
    리눅스는 기존 systemd 유닛. 보드가 꺼진 동안의 발화는 missed 질문으로 수습.
  - 테스트 84 신규(cron 41·store 10·scheduler 12·contract 11·API 11·scanner 3 등) +
    뮤테이션(exactly-once 가드·missed 자동실행 금지 — 제거 시 해당 테스트 실패 확인).

## [1.25.0] - 2026-08-09

### Security

- **기본 바인드를 loopback 으로 (AUDIT B-1).** `AGENT_BOARD_HOST` 기본이
  `0.0.0.0`→`127.0.0.1`. board-proxy 게이트웨이는 자체 인증이 없어 비-loopback
  바인드 시 spawn/kill/delete/admin 이 무인증으로 네트워크에 노출됐다. 이제
  `main()` 이 board-proxy + 비-loopback 바인드를 **기동 거부**(SystemExit)한다 —
  LAN 노출은 `gateway=caddy`(라우트 인증) 또는 명시 opt-in
  `AGENT_BOARD_ALLOW_UNAUTH_LAN=1` 로만. (기능 보존, 기본값만 변경.)
- **admin 모델 프로브의 API 키 원격 전송 가시화 (AUDIT B-2, 심층방어).**
  attacker-repointed `base_url` 로 저장된 API 키가 유출될 수 있던 표면 —
  1차 방어는 B-1(무인증 원격 접근 차단), 추가로 프로브 대상이 비-loopback 이면
  키가 off-box 로 나감을 stderr 경고. (정상 원격 LLM 사용은 무영향; 완전한
  내부자 방어는 per-user 권한=v2.) `get_config` 의 키 마스킹은 계약 테스트로 고정.

### Changed

- **버전 단일 소스화**: `pyproject.toml` 의 리터럴 `version` 제거,
  `dynamic = ["version"]` + `[tool.setuptools.dynamic] attr = agent_board.__version__`.
  종전 2중 소스(pyproject+`__init__`) 드리프트 위험 해소 (agent-cli 와 동형).

### Internal

- ruff 정책을 agent-cli 와 동형으로 명시(`[tool.ruff.lint]` — BLE001/S110/S112
  deliberate ignore) + 기존 린트 잔여 정리(subprocess `check=`, nested-with 등).
- agent-cli 통합 테스트(capability 탐지·wire-format·status 계약)에
  `importorskip("agent_cli")` — 미co-install 환경에선 fail 대신 skip(정직한 그린).

## [1.22.1] - 2026-07-19

### Tests

- clone 경로 재작성이 memory.jsonl(<session>/memory.jsonl)까지 커버함을
  명시 회귀 테스트로 고정 — .agent-cli rglob 순회가 특정 파일을 빠뜨리는
  리팩터를 잡는다(사용자 확인 요청). 뮤테이션으로 캐치 검증.


## [1.22.0] - 2026-07-19

### Fixed

- clone 이 대화(.agent-cli)까지 복제할 때 history.jsonl·중첩 agents/*/
  history.jsonl·session.jsonl _meta 에 박힌 **이전 workspace 절대경로**
  가 그대로 남아 이어받은 대화에서 모델을 혼란시키던 것 — 복사·세션
  remap 후 `.agent-cli` 하위 모든 텍스트 파일에서 옛 workspace 경로를
  새 것으로 치환(워크스페이스 밖 절대경로·바이너리는 무영향). (사용자
  보고: be49f2e… 같은 옛 post_id 경로 잔존)


## [1.21.1] - 2026-07-19

### Fixed

- 문서 최신화: README admin 필드에서 제거된 structured/strict 잔재 삭제
  + 해석 체인 기본 md_array→json_fc, DESIGN §3/§4 에 clone(/tree
  엔드포인트·세션 remap) 반영, DESIGN gateway 예시 traefik 제거.

### Tests

- clone 엣지 유닛 보강(감사): corrupt _meta 첫 줄·session.jsonl 부재·
  다중 세션 dir(첫 것만 remap)·set_session_id 충돌 강등(200/fresh).
  탭 가드 held:false 필터를 열기 게이트 경유 브라우저 테스트로 결정적
  고정(뮤테이션 캐치). admin structured/strict dead-필드 부재 가드.


## [1.21.0] - 2026-07-19

### Changed

- **복제 UX 를 모달로** — 새 글 폼의 clone 패널·📋 복제 토글을 제거하고,
  각 글 카드에 `📋 복제` 버튼(열기 옆)을 두어 그 글을 원본으로 모달을
  연다. 한 창(native `<dialog>`)에서 새 주제·모델·파일 트리를 다 설정,
  `복제 생성` 으로 진행. 닫기(backdrop/Esc/✕)나 `취소` = 중단. 원본이
  카드로 미리 스코프되므로 원본 선택 드롭다운도 불필요.


## [1.20.2] - 2026-07-19

### Fixed

- clone 트리가 "복사할 파일이 없습니다" 로 오표시되던 케이스 — 정적
  (app.js)만 새로고침되고 board **프로세스가 구버전**(GET /api/posts/
  {id}/tree 미탑재)이면 트리 요청이 404 인데, 이를 빈 디렉토리로
  삼켰다. 이제 404/에러를 빈 워크스페이스와 구분해 "board 프로세스가
  구버전일 수 있습니다 — 재시작 후 다시 시도하세요" 안내. (실제 원인:
  clone 은 서버 재시작이 필요한 신기능.)


## [1.20.1] - 2026-07-19

### Fixed

- clone 패널에서 "체크하세요" 힌트만 뜨고 **선택 창(트리)이 안 보이던**
  혼란 — 원본 글을 아직 안 골랐거나 원본 워크스페이스가 비었을 때
  트리가 빈 채였음. 상태별 안내로: 미선택→"먼저 복제 원본을 선택하세요",
  빈 워크스페이스→"복사할 파일이 없습니다(한 번도 열지 않았거나 빈
  워크스페이스)", 파일 있음→트리. 트리 박스에 테두리+최소 높이.


## [1.20.0] - 2026-07-19

### Added

- **대화방 clone** — 새 글 생성 시 `📋 복제` 로 원본 글 선택 + 워크스페이스
  파일 트리(체크박스, lazy 로드)에서 복사할 파일/폴더 선택. `POST
  /api/posts` 가 `{clone_from, clone_paths}` 수용, `GET /api/posts/{id}/tree`
  신설(board 가 fs 직접 — 인스턴스 미기동도 동작). `.agent-cli/sessions/
  <sid>` 포함 시 세션 remap(새 sid rename + session.jsonl `_meta`
  재작성 + web/status/instance.log 제외 → 첫 open 시 `--resume` 로 대화
  이어받기), 미포함 시 파일만 fresh. 경로 traversal 가드 + 실패 시 방
  롤백. `agent_board/clone.py`(순수 함수, 유닛) + 브라우저 e2e.


## [1.19.0] - 2026-07-19

### Added

- **실브라우저 테스트 (`tests/browser/`, playwright)** — 탭 가드(여러 실
  탭의 BroadcastChannel 연결 카운트→열기 차단)와 에이전트 상태 칩(🤖
  칩·보라 dot·hover 상세) 처럼 실 브라우저 없이는 검증 못 하는 프런트
  계약을 고정. 옵트인 `AGENT_BOARD_BROWSER_TESTS=1`, 그 외엔 루트
  conftest collect_ignore 로 미수집(pytest-asyncio 수집-단계 이벤트루프
  누출 방지 — agent-cli 실측 교훈). 이 저장소는 아직 CI 없어 로컬 전용.


## [1.18.0] - 2026-07-18

### Added

- **LAN 용 Caddy 템플릿 `deploy/Caddyfile.lan`** — 도메인 없이
  `https://<LAN_IP>:8443` + `tls internal`(로컬 CA)로 caddy 게이트웨이
  운용. h2 멀티플렉스로 브라우저 origin 당 6연결 제한이 사라져 방을
  몇 개 열든 고갈이 없고(탭 가드 자동 해제), secure context 확보.
  **두 게이트웨이(board-proxy/caddy)는 모두 공식 지원** — 이 템플릿을
  안 쓰면 기본(board-proxy)으로 동작. 실검증(playwright, LAN https):
  h2 협상·방 스폰·8탭 동시 보유 무고갈·revive 전부 확인.

### Fixed

- **좀비 pid 로 caddy revive 고착** — 인스턴스가 크래시/외부 kill 로
  죽으면 부모(board)가 wait 하지 않아 좀비 잔존, `os.kill(pid,0)` 이
  좀비도 살아있다고 판정 → death edge 미발화 → 죽은 라우트가 502 로
  영구 고착(board-proxy 는 lazy revive 라 무증상). `pid_alive` 가
  좀비를 죽은 것으로 판정 + 자식이면 reap.


## [1.17.0] - 2026-07-18

### Added

- **상주 에이전트 상태 표시** (agent-cli ≥ 7.10.0 의 status.json `agents`
  필드) — 행에 `🤖 작업중/전체` 칩 + hover 에이전트별 상세. main 유휴
  + 에이전트 작업 중이면 새 상태 **🟣 "에이전트 작업 중"**(동일 원형
  dot, board 전용 토큰 `--agent-work` 보라 — "응답 중"과 구분해 main
  은 지금 말 걸어도 됨을 보존). 구버전 인스턴스는 필드 부재 → 자동
  숨김.


## [1.16.0] - 2026-07-17

### Changed

- **탭 가드 카운트를 ping/pong 샘플링(창 300ms)으로 복귀** — v1.15 의
  Web Locks 는 secure context 전용이라 LAN http(주 운용)에서 락 API 가
  노출되지 않아 무동작이었다. 열기는 사람 속도의 버튼 클릭이라 샘플링
  으로 충분(agent-cli v7.7.0 board-경유 운용 전제와 세트). 대시보드
  SSE 슬롯 게이트·`#live-wait` 힌트 제거 — 무조건 연결(v1.14 동작).


## [1.15.0] - 2026-07-17

### Changed

- **탭 가드 카운트를 Web Locks 로** (agent-cli v7.6.0 프로토콜) — ping/pong
  샘플링(150ms 창)의 과소/잔존 집계 레이스 제거. 열기 게이트는
  `locks.query()` 의 `agentcli-conn-slot-*` held 정확값을 읽고, 재사용
  path 판정만 비콘 유지.
- **대시보드도 슬롯 보유** — 자기 /api/events SSE 를 열기 전에 슬롯을
  획득, 없으면 목록 정적 표시 + `#live-wait` 힌트 + 슬롯이 나는 순간
  자동 연결. (없으면 방 5 + 대시보드 = 6 포화 구멍)


## [1.14.1] - 2026-07-17

### Fixed

- 탭 가드 카운트가 agent-cli ≥7.5.0 의 **파킹 탭(held:false pong)** 을
  보유로 오집계하던 것 수리 — SSE 를 안 잡은 탭이 열기 한도를 잡아먹지
  않는다. 재사용 path 판정에는 파킹 탭도 포함(named window 는 파킹
  탭도 재사용).


## [1.14.0] - 2026-07-17

### Added

- **탭 가드** — board-proxy 에서 브라우저 origin 당 6연결(HTTP/1.1) 고갈로
  방 UI 전체가 조용히 멈추던 실사고(agent-cli v7.2.0 confirm-starvation)
  예방. 열기 전 BroadcastChannel(`agentcli_tab_presence`) 로 연결 보유 탭
  카운트(방 탭=agent-cli ≥7.3.0 비콘, 대시보드 탭=자체 pong) → 4개째 경고
  토스트, 5개째 차단. 같은 글 재열기는 named window(`agentcli-<post_id>`)
  로 기존 창 재사용(가드 면제 — pong 의 path 로 식별). `GET /api/gateway`
  신설 — gateway=caddy(h2) 면 가드 자동 해제.

### Fixed

- admin: agent-cli v6/v7 잔여 정리 — structured 컬럼·supports_structured_
  output/supports_strict_schema 체크박스 제거(v7.0.0 에서 필드 삭제),
  wire 드롭다운 기본 체인 표기 md_array→json_fc.


## [1.13.0] - 2026-07-17

### Added

- **⚙ admin 모델 행 wire format 바인딩 드롭다운** — agent-cli v5.19.0 모델별
  wire format 바인딩(models.json entry `wire_format`)을 admin 에서 편집.
  테이블에 wire 컬럼, entry 다이얼로그에 드롭다운 (auto = 필드 미기록 —
  해석 체인 위임). 옵션은 agent-cli `list_names()` lazy import — 자유입력
  금지 (agent-cli 부트가 unknown 이름에 fail-fast 하므로 오타 원천 차단),
  미설치 환경은 auto + 현재값 보존만.

### Fixed

- entry 다이얼로그 저장이 entry 를 재조립하며 손으로 넣은 `wire_format` 을
  조용히 떨구던 클로버 — 명시 필드로 승격해 봉합.
- `agent_board.__version__` 드리프트 동기 (1.10.1 → pyproject 추종).


## [1.12.0] - 2026-07-12

### Added

- **🎨 테마 피커 + agent-cli 공유 디자인 시스템** — agent-cli 웹 UI(v5.5.0)와 동일한
  5개 테마(Amber 기본/Slate/Midnight/Terminal/Light) 토큰과 버튼 체계(변형 4종:
  primary/ghost/danger/icon + UA-기본 차단 베이스)를 이식. localStorage 키
  `agentcli_theme` 를 공유하므로 board 프록시로 여는 방들과 테마가 함께 움직인다.
  admin 페이지도 동일 테마 적용(하드코딩 색 → 토큰). 기존 하드코딩 팔레트
  전면 토큰화 — 게시글 카드·상태 점·토스트·모델 셀렉트 등 전부 테마 추종.

## [1.11.1] - 2026-07-12

### Fixed

- **정적/페이지 응답 no-cache** — plain `StaticFiles`/`FileResponse` 는 `Cache-Control`
  미설정이라 브라우저가 HTML/JS 를 휴리스틱 캐시 → 코드를 교체 재기동해도 열려 있던
  탭엔 옛 UI 가 남음 (v1.11.0 의 ⚙ admin 링크가 안 보이던 실사례). `/`·`/admin`·
  `/static/*` 전부 `no-cache, must-revalidate` 스탬프 (`_NoCacheStaticFiles`,
  agent-cli 동형 — 304 fast path 유지). **이번 한 번만 브라우저 새로고침 필요**,
  이후는 서버 재기동만으로 반영.

## [1.11.0] - 2026-07-12

### Added

- **⚙ admin 페이지 (`/admin`)** — agent-cli `config.json`/`models.json` 편집 표면
  (기존 "board 는 registry 를 읽기만" 경계를 의도적으로 반전 — 사용자 결정).
  - `config.json`: 알려진 4필드(provider/base_url/api_key/default_model) 폼 편집 —
    api_key 는 GET 마스킹(`***`)·PUT keep-sentinel 로 평문 키가 브라우저에 안 나감,
    폼 밖 키 보존.
  - `models.json`: endpoint `GET /models` 프로브와 병합해 served/missing/NEW 분류.
    missing 은 개별/일괄 삭제(항상 confirm — 자동 삭제 없음), NEW 는 **agent-cli 의
    capability 탐지기 재사용**(`_detect_runtime_capabilities` lazy import, executor
    오프로드)으로 entry 초안 생성 → 검토 후 저장, 실패 시 수동 입력 폴백.
  - 도메인 로직은 `agent_board/admin.py` (FastAPI 무의존), 라우트
    `GET/PUT /api/admin/config`·`GET /api/admin/models`·`POST …/models/detect`·
    `PUT/DELETE /api/admin/models/{id}`. 쓰기는 원자적(mkstemp+replace — agent-cli
    인스턴스의 auto-detect 동시 저장과 안전). `Config.agent_cli_config_json` knob 추가.
  - 프로브 실패는 degrade(상태 `unknown`·registry 편집은 계속 가능), Anthropic 은
    `/v1/models`+`x-api-key` 로 프로브.

## [1.10.0] - 2026-07-05

### Added

- **Caddy 게이트웨이도 idle-reap 인스턴스를 자동 재기동(revive)** — board-proxy 와 파리티.
  `LiveEvents` 스캐너가 pid alive→dead 엣지를 감지하면 `on_death`→`router.remove_route` 로
  Caddy 동적 라우트를 삭제(≤1s), 그러면 Caddyfile 의 `everything→board` catch-all 이 보드로
  흘려 새 `/s/{id}` revive 핸들러가 `orchestrator.open`(spawn-or-attach + 라우트 재등록) 후
  302 redirect → 재시도가 살아난 라우트에 안착. GET/HEAD 한정(POST body 재생 불가 → 503),
  `?__revive=1` sentinel 로 무한루프 차단. 예전엔 Caddy 에서 죽은 방 직접 재접속이 **502** 였음.
- **`Router` ABC + 교차 파리티 테스트** — 두 라우터(board-proxy·caddy)는 메커니즘이 완전히
  달라 동작이 조용히 갈릴 수 있다(위 revive 가 그 사례였음). `Router(ABC)` 를 **순수 인터페이스**
  (공유 구현 0)로 두고 `ensure_route`/`remove_route`/`set_reopen`/`mount` 를 `@abstractmethod`
  로 선언 → 메서드 누락 구현은 **인스턴스화 시 `TypeError`**(구조적 강제). 인터페이스로 표현
  못 하는 창발 동작은 `tests/test_router_parity.py` 가 두 라우터를 parametrize 해 고정
  (down→GET→reopen 호출). "새 기능은 abstractmethod, 새 동작은 parity 테스트" 규율.

### Fixed

- **라우터 httpx 클라이언트가 종료 시 안 닫히던 gap** — `BoardProxyRouter.aclose()`(공유
  AsyncClient 정리)가 정의만 있고 **어디서도 호출되지 않았다**(보드 재시작마다 클라이언트 누수).
  `aclose` 를 `Router` 계약(abstractmethod)으로 올리고 `CaddyRouter` 에도 구현(sync 클라이언트
  close), lifespan finally 에서 `await router.aclose()` 로 배선. 파리티 작업 중 표면 비대칭으로
  드러난 건.

## [1.9.1] - 2026-07-05

### Added

- **기동 로그에 활성 게이트웨이 표시** (`gateway_banner`) — `board-proxy`(기본, in-process
  프록시) 인지 `caddy`(admin 주소 포함) 인지 한 줄로 출력. 예전엔 무표시라 실제로는 board-proxy
  로 돌면서 Caddy 로 착각하기 쉬웠음.

### Docs

- `docs/DESIGN.md` §9 에 **두 게이트웨이의 기능 동등성 표** 추가 — 전송(SSE 무버퍼·업로드·
  라우트 등록)은 같지만, board-proxy 만 **idle-reap 방을 접속 시 자동 재기동**하고 caddy 만
  **TLS·`/s/<id>` basic-auth** 를 제공(전환 시 UX/보안 차이 유의).
- `README.md` 설정 표 정정 — `AGENT_BOARD_DATA` 기본값 오기(`$HOME`→`base`/`./data`) 수정 +
  누락 변수(`GATEWAY`·`CADDY_ADMIN`·`CADDY_BASIC_AUTH`·`MODELS_JSON`) 추가.

## [1.9.0] - 2026-07-05

### Added

- **싱글 인스턴스 가드 (`board.lock` flock)** — 같은 `data_dir` 에서 agent-board 를 두 번째로
  띄우면 즉시 거부한다(보유 pid 안내 후 종료). `main()` 시작 시 `<data_dir>/board.lock` 에
  배타 `flock`(`acquire_singleton_lock`)을 걸어 프로세스 수명 동안 보유.
  - **왜**: per-post spawn 락이 프로세스-로컬 `asyncio.Lock` 이라 두 보드 사이엔 조율이 안 됨
    → 같은 `board.db` 를 경쟁하고, 같은 글을 동시에 open 하면 한 워크스페이스에 agent-cli
    인스턴스가 **이중 spawn**(세션 파일 경합)될 수 있었다. 가드가 그 근원(두 프로세스 공존)을 차단.
  - flock 은 보유자 사망 시 커널이 자동 해제 → **stale 락 수동정리 불필요**(pidfile 단독의 약점 회피).
  - 여러 보드가 필요하면 `AGENT_BOARD_DATA`/`AGENT_BOARD_WORKSPACES` 를 분리.

## [1.8.0] - 2026-07-05

### Changed

- **목록을 5초 폴링 대신 SSE 라이브 push 로 갱신** (`live_events.py`) — 프론트가 매 5초
  `/api/posts` 를 통째로 다시 불러오던 것을 걷어내고, 보드가 변화를 감지해 바뀐 행만
  밀어주는 방식으로 바꿨다. 백그라운드 스캐너(`LiveEvents`)가 1초마다 각 글의 **on-disk
  시그니처**(`status.json` mtime + `history.jsonl` mtime + pid 생존)를 표집해, 바뀐 글만
  `_post_view` 로 재계산 → `/api/events`(SSE) 구독자에게 `post_update`/`post_removed` 로
  broadcast 한다. 프론트는 `EventSource` 로 받아 해당 카드만 in-place 교체/삭제.
  - **pid-생존 항**: `status.json` 정리 없이 죽은(SIGKILL) 인스턴스도 `off` 로 확실히 뒤집음.
  - **heartbeat 워치독**: 주기 full-list 폴링을 없앤 대신 SSE 가 15초마다 `ping` 을 실어보내고,
    프론트 워치독이 30초 무수신 시 half-open(sleep/wake·불안정 망)으로 보고 강제 재연결한다.
    매 (재)연결마다 프론트가 한 번 full `load()` 하므로 공백 구간 이벤트도 유실 없음.
  - **비침습**: agent-cli 무수정. 스캔은 executor(별 스레드)에서 돌려 이벤트 루프를 안 막고,
    스캔 예외는 삼켜 루프를 유지한다. (보드 폴링 제거 로드맵 Phase 2 — 1단계는 v1.7.0.)

## [1.7.0] - 2026-07-05

### Changed

- **인스턴스 라이브 상태를 `/api/health` 폴링 대신 `status.json` 파일로 읽음** — 목록의
  status/busy/awaiting/viewers 를 매 새로고침마다 인스턴스별 HTTP `GET /api/health` 로
  폴링하던 것을, agent-cli(≥ 4.27.0)가 기록하는 `<session_dir>/status.json` **로컬 파일 read**
  로 대체했다. `instances.read_status_json` 추가, `sessions.live_state` 가 파일을 우선 읽고
  **없으면(옛 인스턴스) 기존 `/api/health` 로 폴백**(같은 `{busy, awaiting_input, viewers}`
  형태) → N개 인스턴스 × 새로고침마다의 HTTP 팬아웃 소멸. (보드 폴링 제거 로드맵 1단계.
  Phase 2 예정: FS watch + 보드 SSE 로 프론트까지 push.)

## [1.6.0] - 2026-07-05

### Removed

- **새 글 폼의 DIRECTIVE.md 입력 제거** — 2줄 textarea 로 directive 를 손으로 통짜
  입력해 글 생성 시 `<workspace>/.agent-cli/DIRECTIVE.md` 로 기록하던 경로를 걷어냈다.
  이 방식은 사실상 쓰이지 않았고, agent-cli 세션 내 **Directives 드로어**(성격·업무·지침
  3축 + 템플릿·프리셋·학습)가 같은 파일을 훨씬 나은 UX 로 라이브 편집하므로 **중복이자
  열등**했다. 프론트(textarea·JS·CSS), 백엔드(`NewPost.directive`, create_post 의
  DIRECTIVE.md 기록), 데이터 모델(`Post.directive`), 스토어(스키마·`_COLS`·INSERT)에서
  전부 제거.
  - **마이그레이션 불필요·resume 안전**: `posts` 테이블의 기존 `directive` 컬럼은 그대로
    두되 더 이상 SELECT/INSERT 하지 않는다 → 옛 DB 도 그대로 열린다. 기존 워크스페이스에
    이미 기록된 `DIRECTIVE.md` 파일도 삭제하지 않으므로 그 방들은 계속 적용된다.
  - **세션별 지시를 넣는 법**: agent-cli 세션의 Directives 드로어, 또는 전역
    `~/.agent-cli/DIRECTIVE.md`.

### Fixed

- **버전 정합성** — `__init__.__version__` 이 1.5.1 로 뒤처져 있던 것을 pyproject 와
  맞춰 정정(이번 릴리스에서 1.6.0 로 동기).

## [1.5.2] - 2026-07-04

### Fixed

- **🔄 재실행에 진행/완료 피드백 추가** — 재실행 버튼을 눌러도 아무 표시가 없어 눌렸는지조차
  알 수 없었다(빠른 respawn 이면 상태가 이미 "running" 이라 변화도 안 보임). 이제 누르는
  즉시 버튼이 **링 스피너**로 바뀌어 재시작 진행을 보여주고(백엔드가 stop+respawn 을 await
  하므로 스피너가 실제 작업 시간을 덮음), 완료되면 하단에 **토스트**(`🔄 재실행되었습니다 —
  <주제>`)로 확정 표시한다. 실패 시 `alert` 대신 에러 토스트. 스피너는 `visibility` 트릭으로
  🔄 이모지를 감추고 그 자리에 얇은 링만 돌려(버튼 박스 크기 유지 → 레이아웃 안 튐), 이모지
  통짜 회전 대신 깔끔한 로딩 스피너로 보인다. 프론트(app.js/style.css)만 변경.

## [1.5.1] - 2026-07-03

### Fixed

- **강제 재시작 시 프록시 ASGI 오류(`RemoteProtocolError`) 제거** — 방을 🔄 재실행하면
  인스턴스가 SSE 스트림(`/api/stream`)이 열린 채 죽는다. 상류가 깨끗한 chunked EOF 없이
  소켓을 닫아 board 프록시의 httpx 읽기가 `RemoteProtocolError`("peer closed connection
  without sending complete message body")를 던지고, 그게 `StreamingResponse` 밖으로
  전파돼 board 로그에 ASGI 500 트레이스백이 찍혔다. `BoardProxyRouter` 가 상류 본문을
  `_relay_body` 제너레이터로 중계하며 `httpx.TransportError`(=RemoteProtocolError 상위)를
  삼켜 **스트림을 깨끗이 종료**한다 → 브라우저 EventSource 가 재연결해 재시작된 인스턴스에
  안착. 재시작뿐 아니라 idle-reap·모델 변경 등 모든 상류 중도 종료에 적용.

## [1.5.0] - 2026-07-03

### Added

- **🔄 방별 재실행 버튼** — 게시글 카드의 🔄 로 그 방의 agent-cli 인스턴스를 **강제
  재시작**(stop → respawn)한다. 새로 설치한 agent-cli 를 반영할 때 쓴다. **게이트 없이
  언제든** 동작(응답 중·접속자 있어도 — `change_model` 과 달리 막지 않음). 죽이기 전
  web.json 의 **토큰을 재사용**해 재spawn 하므로 이미 열려 있던 뷰어는 URL(`?token=`)이
  그대로 유효해 자동 재연결되고, `--resume` 로 **같은 세션**을 이어간다. 버튼은 인스턴스가
  떠 있을 때만 노출(꺼진 글은 "열기"가 이미 새로 spawn). `POST /api/posts/{id}/restart`,
  `Orchestrator.restart`(per-post lock, `_ensure_up(reuse_token=…)` 신설).

## [1.4.0] - 2026-06-30

### Added

- **게시물별 모델 변경 (드롭다운)** — 게시글 행의 모델 드롭다운으로 언제든 모델을 바꾼다.
  여러 명이 쓰는 환경이라 **아무도 보고 있지 않을 때만** 허용: 인스턴스가 꺼져 있거나(idle),
  떠 있어도 접속자 0 + 응답 중 아님(running). 응답 중(busy)이거나 접속자가 있으면 드롭다운이
  **비활성**(`POST /api/posts/{id}/model`, 거부 시 409 `busy`/`viewers`). 변경 시 꺼진 글은
  다음 열기에 새 모델로, 떠 있는 글은 멈춰(kill→DEAD) 다음 열기에 적용 — **force-active 글은
  즉시 새 모델로 재시작**(유지 약속 보존). 세션은 `--resume` 으로 이어져 맥락 유지 + 모델만 교체.
- **실시간 접속자 수 표시** — 목록 카드에 👁 N (라이브 SSE 구독자, 5초 폴링). force-active 의
  보드 keepalive 1명은 제외한 실제 사람 수. agent-cli ≥ 4.17.11(`/api/health.viewers`) 필요.

### Changed

- `GET /api/posts` 각 글에 `viewers`·`model_changeable` 추가. `Store.set_model`,
  `orchestrator.change_model`(per-post lock + apply 직전 게이트 재확인) 신설.

## [1.3.1] - 2026-06-29

### Changed

- **spawn 된 agent-cli 인스턴스 출력을 콘솔 대신 파일로** — 인스턴스의 startup 배너
  (UI/Token/Session)가 보드 콘솔로 inherit 돼 시끄럽던 것을 `<workspace>/.agent-cli/
  instance.log` 로 리다이렉트(stderr 병합). 디버깅용으로 파일엔 남김.

## [1.3.0] - 2026-06-29

### Added

- **멈춘 인스턴스 자동 revive** — idle-reap 으로 종료된 글의 옛 `/s/<id>` URL 로 다시
  접속하면, 보드 프록시가 인스턴스를 **재spawn(resume) 후 프록시**한다. 라우트가 없으면
  접속 시 revive, 죽은 포트면(ConnectError) 한 번 revive+재시도(GET/HEAD). "접속하면
  resume" 설계가 보드 목록뿐 아니라 **직접 URL 접속**에도 적용됨. (caddy 모드는 Caddy 가
  502 반환.)

### Fixed

- **멈춘 인스턴스 옛 URL 접속 시 unhandled exception(500)** — board-proxy 가 죽은
  포트로 프록시하다 `ConnectError` 가 안 잡혀 ASGI 예외가 났음. 이제 revive 또는 깨끗한
  502/503(예외 아님).

## [1.2.3] - 2026-06-29

### Fixed

- **열기 500 — 사내 HTTP 프록시가 loopback 호출을 가로채던 문제** — `HTTP_PROXY` 가
  설정된 사내 환경에서 보드의 내부 httpx 호출(health 체크·프록시·keepalive·Caddy admin)이
  `127.0.0.1` 요청까지 프록시로 보내, 프록시가 "Access Denied" 회신 → health 실패 →
  `await_ready` 타임아웃 → `/open` 500. 모든 내부 httpx 클라이언트에 `trust_env=False`
  추가 → loopback 은 프록시를 우회. (임시 회피: `export NO_PROXY=127.0.0.1,localhost`)

## [1.2.2] - 2026-06-29

### Fixed

- **열기 500 — spawn 된 agent-cli 가 "Resume? [y/N]" 프롬프트로 멈춤** — 인스턴스를
  spawn 할 때 stdin 을 안 끊어, 자식이 보드 터미널 stdin 을 물려받아 TTY 로 인식 →
  워크스페이스에 기존 세션이 있으면 agent-cli 가 resume 여부를 대화형으로 물으며 블록 →
  서버 미기동 → web.json 미생성 → `await_ready` 타임아웃 → `/open` 500. spawn 에
  `stdin=DEVNULL` 추가(비대화형) → agent-cli 가 프롬프트 없이 결정적으로 기동.

## [1.2.1] - 2026-06-29

### Fixed

- **sqlite3 없는 Python 에서 `No module named '_sqlite3'` 로 기동 실패** — `store.py`
  가 `import sqlite3` 를 모듈 최상단에 둬, stdlib sqlite3 확장이 없는 Python(잠금
  서버·최소 빌드)에서 보드가 안 떴음. `agent_board._sqlite` shim(stdlib sqlite3 →
  `pysqlite3-binary` 폴백)을 거치도록 변경 + `pysqlite3-binary` 의존성 추가(x86_64
  Linux). agent-cli 와 동일한 해법.

## [1.2.0] - 2026-06-28

### Added

- **포트 충돌 시 다이나믹 fallback** — `AGENT_BOARD_PORT` 미지정 시 기본 포트가 사용
  중이면 OS 할당 free 포트로 자동 전환(`pick_board_port`) → 두 번째 보드/잔류 프로세스가
  "address already in use" 로 죽지 않음. `AGENT_BOARD_PORT` 명시 시엔 정확히 바인드(충돌
  시 에러).

### Changed

- **기본 포트 0xC0DE → `0xCAFE` (51966)** — agent-cli web 기본(0xC0DE=49374)과 안
  겹치게. (agent-cli 와 짝: cli=0xC0DE, board=0xCAFE.)

## [1.1.1] - 2026-06-28

### Changed

- **기본 포트 8001 → 49374 (`0xC0DE` = "CODE" 🙂)** — 인스턴스 포트 범위(50000~60000)
  보다 아래이고 omlx-server 의 8000 도 피함. `AGENT_BOARD_PORT` 로 여전히 오버라이드 가능.

## [1.1.0] - 2026-06-28

### Added

- **열기 = 새 탭 기본** — 글 "열기" 가 새 탭에서 열려 보드 목록은 그대로 유지됨.
  헤더의 **"현재 페이지에서 열기"** 체크박스를 켜면 기존처럼 현재 탭에서 열림(선택은
  localStorage 로 기억).

### Fixed

- **모바일 반응형** — 좁은 화면에서 새 글 폼·카드가 뭉개지던 것을 `@media` 로 세로
  스택/줄바꿈 처리.

### Changed

- 헤더 "글 하나 = agent-cli 세션" 문구 제거, 주제 placeholder "주제 - 예: 라이브러리 만들기".

## [1.0.0] - 2026-06-28

첫 정식 릴리스. 게시판형 웹 서비스 — **글 하나 = agent-cli 세션 + 워크스페이스 + 주제**.
agent-cli 를 외부 CLI 로만 호출(무수정). 실제 Caddy e2e 로 게이트웨이 경로 검증 완료.

### 글 라이프사이클
- 새 글: 주제 + (선택) DIRECTIVE.md + (선택) 모델 → 워크스페이스 자동 생성(글당, 경로
  입력 없음 → traversal/공유충돌 0).
- 열기: spawn-or-attach(per-post lock, 첫 open=새 세션·이후 `--resume`), `/s/<id>/?token=`.
- idle 자가종료(agent-cli `--idle-timeout`) + 보드 재시작 시 살아있는 인스턴스 재attach.
- force-active("유지"): 접속자 0 이어도 인스턴스 유지(keepalive SSE).
- 삭제: 인스턴스 종료 + 게이트웨이 라우트 해제 + 워크스페이스 삭제.

### 게시글 상태 표시
- 3단계 상태: 🔵 응답 중 / 🟢 대기 / ⚪ 꺼짐 (`/api/health` busy 기반).
- ❗ 응답 필요: ask/confirm 대기(awaiting_input) 강조.
- 주제 · 마지막 쿼리 · 생성일 · 마지막 쿼리 일시 · 모델 태그.

### 라우팅 (게이트웨이)
- `board-proxy`(기본): 보드가 직접 SSE 무버퍼 프록시. 무의존.
- `caddy`(프로덕션): Caddy admin API 동적 라우트, 보드는 데이터 경로 밖(TLS·단일포트).
  각 동적 라우트에 basic_auth 임베드 → **인증 우회 불가**(실제 Caddy e2e 검증).

### 모델 선택
- 글별 모델: `~/.agent-cli/models.json` 레지스트리에서 목록 → `--model` 전달
  (정의/키는 agent-cli 가 해석, 보드에 안 흩어짐).

### 운영
- SQLite 레지스트리(WAL, nullable 마이그레이션). access 로그는 `<DATA_DIR>/board.log`
  (회전 5MB×3), 콘솔엔 startup·에러만.
- 배포물: `deploy/Caddyfile`, `deploy/agent-board.service`(systemd, 리눅스).

### 의존하는 agent-cli (>= 4.17.5 권장)
`--idle-timeout`·web.json·`--trust-local`·`--base-path` (4.13~4.16),
pagehide SSE 해제(4.17.1), `/api/health` busy(4.17.2)·awaiting_input(4.17.5),
auto-review 인터럽트 정지(4.17.3), ask/confirm 프롬프트 sticky(4.17.4).

[1.0.0]: https://github.com/dujeonglee/agent-board/releases/tag/v1.0.0
