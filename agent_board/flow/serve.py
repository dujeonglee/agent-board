"""serve — 흐름 인스턴스. 흐름 하나 = 프로세스 하나:
`python -m agent_board.flow serve <이름> --port 0 --board URL --base-path /f/<이름>` — 보드가 띄운다.

한 프로세스가 둘을 함께 돈다.
- 배차 바퀴(5 초마다, Start·새 일·사람의 결정 때는 곧바로): Accept 한 건의 파일이 든 방을 보통 글로 바꾸고, 닫힌 건의 방을 지우고, 진행 중인 건·단계(없으면 모델
  단계의 차례인 가장 오래된 건 — `flow todo` 의 첫 줄)의 참가자 가운데 지금 낼 것(결과, 또는 표)이 남은 것을
  서버마다 정의의 `at_once`(없으면 하나)까지 (방이 없으면 만들어) 깨운다. 한 번에 건 하나가 진행한다. 모델이 하나인 단계는 참가자가 하나라
  한 번에 방 하나가 일한다. 건이 닫혔으면 wiki 커밋과 정리(`tidy`)도, 사람의 결정이 생겼으면 감사(`audit`)도 여기서 시작한다. 바퀴마다 무엇을 했고 왜 멈춰 있는지 한 문장을 남긴다(메모리 안).
- HTTP(`--port`, 127.0.0.1): 흐름 화면 `/`, 건 화면 `/case/<n>`, 방의 바뀐 파일 `/case/<n>/diff/<글 id>[?file=…]`, `GET /api/state`, 새 일 `POST /task`,
  사람의 결정 `POST /case/<n>/send|accept|drop|note|pick`, `POST /start`·`/stop`. 상태를 바꾸는 것은 POST 뿐이다.
  방 안의 `flow diff` 는 `GET /api/case/<n>/folders` 로 폴더의 경로를 묻는다.
  바깥의 검토자는 JSON 으로: `GET /api/case/<n>`, `POST /api/case/<n>/send|note` — 판정은 폼과 같은 `decide` 하나,
  승인·버림은 `/api/` 에 없다(사람의 버튼으로만).
  보드가 `/f/<이름>/…` 를 이리로 넘긴다(앞을 떼고) — 화면의 링크·폼 주소는 `--base-path` 를 단다.
- 뜨면 흐름 폴더에 `serve.json` `{pid, port}` 을 쓰고, 정상 종료(끝내라는 요청 — POSIX SIGTERM, Windows Ctrl+Break — 포함) 때 지운다. 바퀴마다 자기
  `flow.json` 을 보고, 없으면(지워졌거나 .trash 로 옮겨졌다) 스스로 끝난다.

`state/started` 가 "배차를 도는가" 의 스위치다. 없으면(Stopped) 방을 깨우지 않는다 — 화면과 사람의 명령은 된다.
Stop 은 지금 하는 일도 멈춘다: 일하는 방의 턴을 멈추고(방 화면의 ■ 와 같은 `POST /api/stop`, 방의 포트로 직접), 도는
감사는 다음 바퀴가 끝낸다.

화면의 값은 모두 엔진의 `flow view`·`flow view-case`(JSON)에서 오고, 사람의 명령은 `flow` 를 그대로 부른다
(`FLOW_STEP=human`) — 이 파일에는 판정 규칙이 없다. 그림은 `definition.picture` 하나(초안 화면과 같은 것).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import tempfile
import threading
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent_board import osdep, repo
from agent_board.flow import bundle
from agent_board.flow.audit import AUDITING, Audit
from agent_board.flow.compare import Change, against, capped, changes, find, n_files
from agent_board.flow.definition import (
    FLOW_FILE,
    HUMAN,
    at_once,
    closes,
    entrants,
    from_party,
    party,
    picture,
    room_title,
)
from agent_board.flow.dispatch import (
    WAKE,
    WAKE_AGAIN,
    Refused,
    RoomError,
    board,
    command,
    flow_dir,
    make_room,
    prepare_room,
    room,
    rooms,
    rooms_among,
)
from agent_board.flow.goal import Goal
from agent_board.flow.ledger import Ledger, kind
from agent_board.flow.look import page
from agent_board.flow.record import Record
from agent_board.flow.rounds import BALLOT, NOTE, PART, voted_for
from agent_board.flow.tidy import TIDYING, Tidy
from agent_board.flow_env import PRESETS_DIR, SHARE
from agent_board.request_origin import (
    ALLOWED_HOSTS_ENV,
    allowed_hosts,
    names_from_env,
    refusal,
)

LAP_SECONDS = 5  # 방은 10~20 초에 끝난다 — 다음 단계가 곧 깨어나게(v1.58.0, 60 → 5)
REFRESH_SECONDS = 5
# 깨운 방을 일하는 중으로 보는 유예 — 깨우기 요청(POST /api/input 이 돌아온 때)이 방의 status 에 working 으로
# 보이기까지. 방은 받은 말을 줄에 넣었다가 곧 꺼내 돌지만, 바퀴가 곧바로 다시 돌면(Start·새 일·결정이 바퀴 도중에 왔다)
# 그 틈에 방을 본다. 새 방의 open·health 는 깨우기 전에 끝나므로 유예에 들지 않는다.
WAKE_GRACE_SECONDS = 10


Key = tuple[int, str, str]  # (건, 단계, 참가자) — 흐름의 방 하나


class EngineError(Exception):
    """엔진이 거절했거나 실패했다 — 글은 엔진의 문장."""


def key_of(room_: dict) -> Key:
    return room_["case"], room_["step"], room_["entrant"]


def is_at(room_: dict, files: dict) -> bool:
    """그 방이 건의 지금의 폴더인가."""
    at = files["at"]
    return at is not None and all(room_[k] == at[k] for k in at)


def is_fresh(room_: dict, files: dict | None) -> bool:
    """건이 지금 그 단계에서 쓰는 방인가 — 글에서 시작한 건과 저장소를 함께 쓰는 건은 앞으로 들어올 때마다 새 방이다
    (`rounds.since`)."""
    return files is None or room_["since"] == files["since"].get(room_["step"])


def handed_on(view: dict) -> dict[int, dict | None]:
    """열린 건마다 방에서 방으로 넘어가는 것 — 글에서 시작했으면 파일, 저장소를 함께 쓰면 브랜치, 빈 방에서 시작했으면 None."""
    cases = (c for col in view["steps"] for c in col["cases"])
    return {c["n"]: c.get("files") or c.get("repo") for c in cases}


def files_now(view: dict, n: int) -> dict | None:
    """엔진의 view 에서 건 ``n`` 의 파일 — 닫혔거나 빈 방에서 시작했으면 None."""
    cases = (c for col in view["steps"] for c in col["cases"])
    return next((c.get("files") for c in cases if c["n"] == n), None)


def rooms_to_compare(posts: list[dict], name: str, n: int, files: dict) -> list[dict]:
    """건 ``n`` 의, 시작한 글과 비교할 방들 — 지금 쓰는 방과 지금의 폴더인 방. 복사 중인 방은 아직 아니다."""
    return [
        r
        for r in rooms_among(posts, name)
        if r["case"] == n
        and not r.get("cloning")
        and (is_fresh(r, files) or is_at(r, files))
    ]


def label(key: Key, models: dict[str, dict]) -> str:
    """바퀴의 문장과 방의 제목에 쓰는 이름(:func:`definition.room_title`)."""
    n, step, entrant = key
    who = {"case": n, "step": step, "entrant": entrant}
    return room_title(who, {"models": models[step]})


class Instance:
    def __init__(self, name: str, board_url: str, base: str) -> None:
        self.name, self.dir = name, flow_dir(name)
        self.board = board_url
        # 화면의 링크·폼 주소 앞에 붙는다("" 이면 `/` 기준)
        self.base = base.rstrip("/")
        self.sentence = "Starting"
        self.stop_note = ""  # Stop 이 지금 하던 일을 멈추지 못한 것 — 다음 Start 까지 한 문장에 남는다
        self.wiki_note = ""  # Start 가 wiki 의 폴더를 만들지 못한 것 — 다음 Start 까지 한 줄로 남는다
        self.wake = threading.Event()
        # 이 인스턴스가 깨운 방 → (깨운 때(monotonic), 그때의 할 일(`flow next` 의 말), 다시 깨운 것인가). 메모리에만 —
        # 인스턴스가 다시 뜨면 처음부터다. 그 일을 마쳤거나 건이 그 단계를 떠나면 지우고, Start 는 모두 지운다(명세 7-4).
        # 투표에서는 마지막 결과를 낸 방에 곧바로 다음 일(표)이 생긴다: 말이 다르면 다른 일이다
        self.woke: dict[Key, tuple[float, str, bool]] = {}
        self.woke_lock = (
            threading.Lock()
        )  # 바퀴(지움·더함)와 Start(모두 지움)가 함께 고친다
        # 복사해 만들고 있는 방(건·단계·참가자·since) → 그 글. 복사가 실패하면 보드가 그 글을 지우므로, 까닭은 이
        # id 로 묻는다. 메모리에만 — Start 가 지운다(다시 해 본다)
        self.copying: dict[tuple, str] = {}
        self.tidy = Tidy(self.dir, self.wake.set)
        self.dropped = Record(self.dir / "state" / "branches.json")
        self.audit = Audit(name, self.dir, self.wake.set)
        self.goal = Goal(self.dir, board_url, self.tidy, self.human, self.wake.set)
        # 사람의 결정 뒤에 하는 일, 먼저 볼 것부터 — 정리한 문서는 다음 일을 쓰는 모델과 방이 읽고, 감사의 프리셋은 사람이 읽는다
        self.jobs = (self.tidy, self.audit, self.goal)
        # 요청 출처 규칙 — 보드와 같은 판정, 같은 설정(`AGENT_BOARD_ALLOWED_HOSTS`)
        self.allowed = allowed_hosts(
            names_from_env(os.environ.get(ALLOWED_HOSTS_ENV, ""))
        )

    # ── 엔진 ──
    def engine(self, *args: str, case: int | None = None) -> dict:
        out = command(self.name, *args, case=case)
        if out.returncode != 0:
            raise EngineError(out.stderr.strip().removeprefix("flow: "))
        return json.loads(out.stdout)

    def look(self, here: list[dict], view: dict) -> dict:
        """열린 건의 방들이 사람에게 어떻게 보이는가 — ``waiting``(답을 기다리는 방)·``ended``(보내지 않고 끝난 방)는 건 번호
        (문자열) → 그 방의 글 id(여럿이면 첫 참가자의 것), ``entrants`` 는 모델이 여럿인 단계의 건 번호 → 참가자마다 지금
        무엇을 하는가의 한 줄.

        답을 기다리는 방(7-2)이 먼저다. 끝난 방(7-4)은 이 인스턴스가 지금 할 일로 다시 깨웠고, 유예가 지났고, working 이 아니고,
        아직 내지 않은 방이다."""
        now = time.monotonic()
        with self.woke_lock:
            woke = dict(self.woke)
        passed = handed_on(view)
        room_at = {key_of(r): r for r in here if is_fresh(r, passed.get(r["case"]))}
        waiting, ended, said = {}, {}, {}
        for col in view["steps"]:
            models = entrants(col)
            for c in col["cases"]:
                n, doing = c["n"], {}
                if c.get("pick"):  # 방이 할 일은 없다 — 사람을 기다린다(칩)
                    continue
                for e in models:
                    key = (n, col["name"], e)
                    r = room_at.get(key)
                    at, job, again = woke.get(key, (None, "", False))
                    if c.get("next", job) != job:
                        at = (
                            None  # 앞의 일로 깨웠다 — 지금 할 일로는 아직 깨우지 않았다
                        )
                    if e in c.get("sent", []):
                        doing[e] = "voted" if c.get("voting") else "sent"
                    elif r and r.get("awaiting_input"):
                        doing[e] = WAITING
                        waiting.setdefault(str(n), r["post_id"])
                    elif (r and r["status"] == "working") or (
                        at is not None and now - at < WAKE_GRACE_SECONDS
                    ):
                        doing[e] = "working"
                    elif r and at is not None and again:
                        doing[e] = ENDED
                        ended.setdefault(str(n), r["post_id"])
                if len(models) < 2:
                    continue
                busy = Counter(
                    models[e]["endpoint"] for e in doing if doing[e] == "working"
                )
                busy.update(job.server for job in self.jobs)
                for e, m in models.items():
                    server = m["endpoint"]
                    full = busy[server] >= at_once(view, server)
                    doing.setdefault(e, f"waiting for {server}" if full else "waiting")
                line = [f"{e} {doing[e]}" for e in models]
                if "round" in c:
                    line = [
                        f"round {c['round']} of {c['rounds']}",
                        *(["voting"] if c["voting"] else []),
                        *line,
                    ]
                said[str(n)] = " · ".join(line)
        return {"waiting": waiting, "ended": ended, "entrants": said}

    def state(self) -> dict:
        """화면과 `/api/state` 가 함께 쓰는 값 — 엔진의 view 에 배차의 한 문장과, 방들의 모습(:meth:`look`)을 더한다. 방 목록을 먼저 읽고 view 를 뒤에 읽는다 — 방이 보내고 끝난 순간에 옛 단계로
        보지 않게.

        답을 기다리거나 보내지 않고 끝난 방의 건은 `need_you` 에 센다(모델 단계의 건이라 사람 단계의 건과 겹치지 않는다)."""
        try:
            here = rooms(self.board, self.name)
        except OSError:
            here = []
        view = self.engine("view")
        seen = self.look(here, view)
        audit = self.audit.line() if self.audit.auditor() else ""
        branches = self.dropped.line()
        commit, tidy = self.tidy.committed(), self.tidy.line()
        goal, aim = self.goal.line(view), self.goal.aim()
        return {
            **view,
            **seen,
            **({"wiki": self.wiki_note} if self.wiki_note else {}),
            **({"branches": branches} if branches else {}),
            **({"commit": commit} if commit else {}),
            **({"tidy": tidy} if tidy else {}),
            **({"audit": audit} if audit else {}),
            **({"goal": goal} if goal else {}),
            **({"goal_text": aim["text"]} if aim else {}),
            "need_you": view["need_you"] + len({*seen["waiting"], *seen["ended"]}),
            "sentence": self.sentence,
        }

    def human(self, *args: str, note: str = "", case: int | None = None) -> str | None:
        """사람의 명령 하나 — `FLOW_STEP=human flow <args…> [FILE]`. 글이 있으면 FILE 로 넘긴다. 거절이면 그 문장."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = []
            if note.strip():
                (Path(tmp) / "note.md").write_text(
                    note, encoding=osdep.TEXT_ENCODING, newline="\n"
                )
                extra.append(str(Path(tmp) / "note.md"))
            out = command(self.name, *args, *extra, step=HUMAN, case=case)
        self.wake.set()  # 건이 움직였다 — 바퀴가 곧바로 본다
        return (
            None if out.returncode == 0 else out.stderr.strip().removeprefix("flow: ")
        )

    def posts(self) -> list[dict] | None:
        """보드의 글들 — 닿지 못하면 None."""
        try:
            return board(self.board, "GET", "/api/posts")
        except OSError:
            return None

    def sides(self, n: int) -> tuple[dict, dict | None, list[dict]]:
        """건 ``n`` 에서 비교할 두 쪽 — (엔진의 view, 시작한 글(지워졌으면 None), 방들)."""
        view = self.engine("view")
        files = files_now(view, n)
        if files is None:
            raise EngineError(f"case #{n} is closed or did not start from a post")
        posts = self.posts()
        if posts is None:
            raise EngineError("the board is not reachable")
        source = next((p for p in posts if p["post_id"] == files["source"]), None)
        return view, source, rooms_to_compare(posts, self.name, n, files)

    def folders(self, n: int) -> dict:
        """건 ``n`` 의 폴더들 — 시작한 글과, 지금 쓰는 방마다. 방 안의 `flow diff` 가 묻는다."""
        view, source, here = self.sides(n)
        return {
            "source": source
            and {"title": source["topic"], "workspace": source["workspace"]},
            "rooms": [
                {k: r[k] for k in ("step", "entrant", "workspace")}
                for r in here
                if is_fresh(r, files_now(view, n))
            ],
        }

    def compared(self, n: int, post_id: str) -> tuple[str, str, list[Change]]:
        """방 하나의 (이름, 시작한 글의 제목, 바뀐 것들) — 이 건의 방이 아니면 거절한다."""
        view, source, here = self.sides(n)
        r = next((r for r in here if r["post_id"] == post_id), None)
        if r is None:
            raise EngineError(f"case #{n} has no such room now")
        if source is None:
            raise EngineError("The starting post is gone — no comparison.")
        step = next(s for s in view["steps"] if s["name"] == r["step"])
        found = changes(Path(source["workspace"]), Path(r["workspace"]))
        return party(step, r["entrant"]), source["topic"], found

    def new_task(self, text: str, source: str, folder: str = "") -> str | None:
        """새 일 — ``source`` 는 고른 글의 id(없으면 빈 방에서), ``folder`` 는 그 글이 방금 복사한 폴더. 거절이면 그 문장."""
        folder = folder.strip()
        if source:
            posts = self.posts()
            if posts is None:
                return "The board is not reachable to look up that post."
            if source not in [p["post_id"] for p in startable(posts)]:
                return "That post is gone or is still being cloned. Choose another."
            start = ["copy", source, folder] if folder else [source]
            return self.human("new", *start, note=text)
        return self.human("new", note=text)

    def share_task(self, text: str, path: str) -> str | None:
        """방들이 저장소를 함께 쓰는 새 일 — ``path`` 는 사람이 적은 폴더. 쓸 수 있는 폴더인가는 복사할 때와 같은 보드의 판정이다.
        거절이면 그 문장."""
        ask = "/api/folder?" + urllib.parse.urlencode({"path": path})
        try:
            found = board(self.board, "GET", ask)
        except Refused as e:
            return str(e)
        except OSError:
            return "The board is not reachable to look at that folder."
        if found["repo"] is None:
            return "That folder is not a git repository."
        return self.human("new", "repo", found["path"], note=text)

    def decide(self, n: int, verb: str, note: str = "", to: str = "") -> str | None:
        """사람의 결정 하나(send·accept·drop·note·pick) — 화면의 폼과 `/api/` 가 함께 쓰는 판정. 거절이면 그 문장.

        Accept 와 Pick(``to`` 는 고른 참가자)은 글을 받지 않고, 그 밖의 결정은 사유가 글이 된다(비면 거절). Drop 과 Pick 은
        모델 단계의 건도 옮긴다 — 건이 떠난 단계의 일하던 방을 멈춘다(Stop 과 같은 요청). 의견(note)은 건을 움직이지 않는다 —
        뒤처리가 없다."""
        args = [verb, *([to] if verb in ("send", "pick") and to else [])]
        bare = verb in ("accept", "pick")
        if not bare and not note.strip():
            return "Write a reason first."
        refused = self.human(*args, note="" if bare else note, case=n)
        if refused is None and verb in ("drop", "pick"):
            self.stop_rooms(n, self.engine("view-case", case=n)["state"])
        return refused

    def switch(self, on: bool) -> None:
        started = self.dir / "state" / "started"
        if on:
            self.wiki_note = self.tidy.make()  # 첫 바퀴가 방을 깨우기 전에
            self.goal.begin()
            started.parent.mkdir(parents=True, exist_ok=True)
            started.touch()
            self.stop_note = ""
            with self.woke_lock:
                self.woke = {}  # Start 는 다시 깨우는 길이다
                self.copying = {}
        else:
            started.unlink(missing_ok=True)
        self.wake.set()

    def stop_rooms(self, case: int | None = None, now_at: str = "") -> list[str]:
        """일하는 방의 턴을 멈춘다(방 화면의 ■ 와 같은 요청) — ``case`` 를 주면 그 건의 방 가운데 건이 지금 있는 ``now_at`` 이
        아닌 단계의 것만(바퀴가 벌써 그 방을 깨웠을 수 있다). 못 한 것의 문장들."""
        failed = []
        try:
            working = [
                r
                for r in rooms(self.board, self.name)
                if r["status"] == "working"
                and case in (None, r["case"])
                and r["step"] != now_at
            ]
        except OSError:
            return ["the board was not reachable to stop the rooms"]
        for r in working:
            try:
                room(r["port"], "POST", "/api/stop", {"scope": "main"})
            except OSError as e:
                failed.append(f"could not stop the room #{r['case']} {r['step']}: {e}")
        return failed

    def stop(self) -> None:
        """배차를 끄고 지금 하던 일도 멈춘다 — 일하는 방의 턴을 멈춘다. 방·장부는 남는다."""
        self.switch(False)
        self.stop_note = "; ".join(self.stop_rooms())

    def end_jobs(self) -> None:
        """도는 정리·감사·목표를 끝낸다 — 모두에 먼저 알리고 기다린다(하나씩 하면 기다리는 때가 더해진다)."""
        for job in self.jobs:
            job.halt.set()
        for job in self.jobs:
            job.stop()

    # ── 배차 바퀴 ──
    def lap(self) -> str:
        """한 바퀴 → 그 문장: 지금 도는 것과 사람을 기다리는 것을 함께(` · `)."""
        self.tidy.look()
        view = self.engine("view")
        if not view["running"]:
            self.end_jobs()
        self.keep_results(view)
        self.goal.look(view)
        if not view["running"]:
            return f"Stopped — {self.stop_note}" if self.stop_note else "Stopped"
        cases = [c for col in view["steps"] for c in col["cases"]]
        picks = [f"#{c['n']} {c['state']}" for c in cases if c.get("pick")]
        yours = view["need_you"] - len(picks)
        done = self.dispatch(view)
        # 목표가 끝났으면 흐름도 멈춘다 — 밀린 정리와 감사가 끝난 뒤에
        if self.goal.over() and not any(j.server or j.wants() for j in self.jobs):
            self.switch(False)
            return "Stopped"
        said = [
            *done,
            *([TIDYING] if self.tidy.server else []),
            *([AUDITING] if self.audit.server else []),
            *([self.goal.doing] if self.goal.server else []),
            *([f"Waiting for your pick: {', '.join(picks)}"] if picks else []),
            *([f"Waiting for you: {yours} task(s)"] if yours else []),
        ]
        return " · ".join(said) or "Nothing to do — add a task"

    def keep_results(self, view: dict) -> None:
        """Accept 한 건의, 지금의 폴더인 방을 보통 글로 바꾼다(제목 = 일의 제목). 멈춰 있어도 한다.

        방을 지우는 :meth:`dispatch` 와 같은 스레드에서 같은 ``view`` 로, 그 앞에서 한다 — 못 하면 이번 바퀴는 여기서
        끝나므로 그 방이 지워지지 않는다."""
        for case in view.get("accepted", []):
            here = [r for r in rooms(self.board, self.name) if r["case"] == case["n"]]
            kept = [r["post_id"] for r in here if is_at(r, case["files"])]
            for post_id in kept:
                path = f"/api/posts/{post_id}/release"
                board(self.board, "POST", path, {"topic": case["title"]})
            refused = self.human("result", *kept, case=case["n"])
            if refused:
                raise EngineError(refused)

    def drop_empty(self) -> None:
        """그 사이 닫힌, 저장소를 함께 쓰는 건마다 커밋이 없는 브랜치를 지운다. 못 한 것만 화면에 말하고, 다시 하지 않는다."""
        with Ledger.reading(self.dir) as ledger:
            closed = ledger.shared_closed(self.dropped.tried(), self.tidy.closing)
        failed = []
        for n in closed:
            shared = self.engine("view-case", case=n)["repo"]
            names = [b["branch"] for b in shared["branches"]]
            try:
                repo.drop_empty(Path(shared["path"]), names, shared["start"])
            except OSError as e:
                where = f"#{n} in {shared['path']}"
                failed.append(f"Could not remove the empty branches of {where}: {e}")
        if closed:
            self.dropped.write(self.tidy.closing, "; ".join(failed))

    def dispatch(self, view: dict) -> list[str]:
        """방을 지우고 깨운다 → 문장들: 한 일이나 도는 것, 내지 않고 끝난 방(없으면 빈 목록)."""
        # 단계 → 그 참가자들(사람 단계는 없음)
        models = {col["name"]: entrants(col) for col in view["steps"]}
        passed = handed_on(view)
        here = {}
        # 글에서 시작한 건 → 새 방이 복사할 글: 지금의 폴더인 방, 없으면 고른 글
        source = {
            n: f["source"]
            for n, f in passed.items()
            if f and "source" in f and not f["at"]
        }
        for r in rooms(self.board, self.name):
            # 방은 열린 건의, 지금 정의에 있는 참가자에게만 있다 — 고치기로 모델 줄이 빠졌으면 그 방도 지운다. 옛
            # 방(`is_fresh` 가 아닌 것)도 지우되, 지금의 폴더인 동안은 남긴다
            of = passed.get(r["case"])
            now = of is not None and is_at(r, of)
            if now:
                source[r["case"]] = r["post_id"]
            if (
                r["case"] in passed
                and r["entrant"] in models.get(r["step"], {})
                and is_fresh(r, of)
            ):
                here[key_of(r)] = r
            elif not now:
                board(self.board, "DELETE", f"/api/posts/{r['post_id']}")
        # 방을 지운 뒤에 — 닫힌 건이 저장소에 남긴 빈 브랜치를 지우고, wiki 에 쓴 문서를 커밋하고, 그 메모를 사람의 결정과 함께 다음 정리로 넘긴다. 못 써도 흐름은 간다(다음 바퀴에 다시)
        self.drop_empty()
        self.tidy.commit()
        try:
            bundle.close(self.dir, rooms_of=set(passed))
            wiki = []
        except OSError as e:
            wiki = [f"Could not write a closed task's decisions to the wiki: {e}"]
        # 답을 기다리는 방은 깨우지 않고, 그동안 아무 방도 새로 깨우지 않는다 — 그 방의 status 가 무엇이든
        asking = [k for k, r in here.items() if r.get("awaiting_input")]
        if asking:
            return [f"Waiting for your answer: {label(asking[0], models)}", *wiki]
        # 모델 단계의 차례인 건의, 지금 낼 것이 남은 참가자 → 할 일 — 방 목록 뒤에 읽는다(방이 보내고 끝난 순간을 옛
        # 단계로 보지 않게). 오래된 건부터. 그 사이 다른 단계로 간 건은 다음 바퀴에 — 지금의 폴더도 바뀌었다
        now_in = {c["n"]: col["name"] for col in view["steps"] for c in col["cases"]}
        due: dict[Key, str] = {}
        for row in command(self.name, "todo").stdout.splitlines():
            n, who, job = row.split(" ", 2)
            step, entrant = from_party(who)
            if now_in.get(int(n)) == step:
                due[(int(n), step, entrant)] = job
        now = time.monotonic()
        with self.woke_lock:
            # 그 일을 마쳤거나 건이 그 단계를 떠났으면 기억을 지운다
            self.woke = {k: w for k, w in self.woke.items() if due.get(k) == w[1]}
            woke = {k: (at, again) for k, (at, _job, again) in self.woke.items()}
        # 일하는 방 — 유예 안의 깨운 방은 working 이 아니어도 일하는 중이다
        busy = [k for k, r in here.items() if r["status"] == "working"]
        busy += [
            k
            for k, (at, _again) in woke.items()
            if now - at < WAKE_GRACE_SECONDS and k not in busy
        ]
        # 유예가 지난 깨운 방은 보내지 않고 끝났다 — 한 번만 다시 깨운다. 그래도 내지 않으면 사람을 기다린다(말을 걸거나
        # Stop → Start). 나머지는 간다
        ended = [k for k, (_at, again) in woke.items() if again and k not in busy]
        ready = [k for k in due if k not in busy and k not in ended]
        # 한 번에 건 하나 — 일하는 방의 건·단계, 없으면 이미 시작한 건·단계(깨운 방이 있거나, 참가자 일부만 남았거나,
        # 바퀴가 도는 중이다), 없으면 가장 오래된 건
        cases = [c for col in view["steps"] for c in col["cases"]]
        going = {c["n"] for c in cases if c.get("voting") or c.get("round", 1) > 1}
        begun = [
            k
            for k in ready
            if k in woke
            or k[0] in going
            or sum(r[:2] == k[:2] for r in ready) < len(models[k[1]])
        ]
        now_at = (busy or begun or ready)[:1]
        current = now_at[0][:2] if now_at else None
        # 서버마다 `at_once` 까지 — 정리와 감사와 목표도 저마다 하나다. 방보다 먼저 본다: 뒤에 보면 일이 이어지는 동안 방이 늘 그 서버를 먼저 잡는다
        servers = Counter(models[s][e]["endpoint"] for _n, s, e in busy)
        servers.update(job.server for job in self.jobs if job.server)
        for job in self.jobs:
            server = "" if job.server else job.wants()
            if server and servers[server] < at_once(view, server):
                servers[server] += 1
                job.start()
        said = []
        for key in ready:
            server = models[key[1]][key[2]]["endpoint"]
            if key[:2] == current and servers[server] < at_once(view, server):
                servers[server] += 1
                title = label(key, models)
                of, copy = passed[key[0]], source.get(key[0])
                said.append(
                    self.wake_room(key, here.get(key), title, due[key], of, copy)
                )
        if busy and not said:
            said = [f"A room is working: {label(busy[0], models)}"]
        return [
            *(["; ".join(said)] if said else []),
            *([f"Ended without sending: {label(min(ended), models)}"] if ended else []),
            *wiki,
        ]

    def copied_room(
        self, key: Key, found: dict | None, title: str, source: str | None, since: int
    ) -> dict | None:
        """글에서 시작한 건의 방 — 복사가 끝났으면 그 글, 아직이면 None(없으면 만들기 시작한다). 못 하면 `RoomError`."""
        case, step, entrant = key
        made = (*key, since)
        post_id = found["post_id"] if found else self.copying.get(made)
        try:
            job = post_id and board(self.board, "GET", f"/api/posts/{post_id}/clone")
        except Refused:
            job = None  # 보드가 그 작업을 모른다(다시 떴거나 오래됐다) — 다 복사됐는지 알 수 없다
        if job and job["state"] == "failed":
            raise RoomError(job["error"])
        if job and job["state"] == "running":
            return None
        if job and found:
            return found
        if found:
            board(self.board, "DELETE", f"/api/posts/{post_id}")
        if source is None:
            raise RoomError("the room that held the task's files is gone")
        post = make_room(
            self.board, self.name, step, entrant, case, title, source, since
        )
        self.copying[made] = post["post_id"]
        return None

    def wake_room(
        self,
        key: Key,
        found: dict | None,
        title: str,
        job: str,
        of: dict | None,
        source: str | None,
    ) -> str:
        """방 하나를 (없으면 만들고, 내려가 있으면 띄우고) 깨운다 → 한 일의 한 문장. 거절하면 그 까닭을 그대로 —
        "닿지 않는다" 는 정말 닿지 못했을 때만(loop). ``of`` 는 그 건의 :func:`handed_on`, ``source`` 는 글에서 시작한 건의
        새 방이 복사할 글."""
        case, step, entrant = key
        since = of and of["since"][step]
        copies = of and "source" in of
        # 대화의 폴더가 없으면 한 번도 띄우지 않은 방이다(대화는 복사하지 않는다)
        new = found is None or (
            copies and not (Path(found["workspace"]) / ".agent-cli").is_dir()
        )
        if new:
            try:
                if copies:
                    post = self.copied_room(key, found, title, source, since)
                    if post is None:
                        return f"Copying files for {title}"
                else:
                    post = make_room(
                        self.board, self.name, step, entrant, case, title, since=since
                    )
                port = prepare_room(self.board, self.name, post, step, entrant, case)
            except (RoomError, Refused) as e:
                return f"Could not create the room for {title}: {e}"
        elif found["status"] != "running":  # 내려가 있다 — 띄우고 다음 바퀴에 깨운다
            try:
                board(self.board, "POST", f"/api/posts/{found['post_id']}/open")
            except Refused as e:
                return f"Could not open the room for {title}: {e}"
            return f"Opening the room for {title}"
        else:
            port = found["port"]  # running 이면 보드가 그 포트를 싣는다(web.json)
        again = not new and key in self.woke  # 새 방에는 앞의 런이 없다
        said = WAKE_AGAIN if again else WAKE
        try:
            room(port, "POST", "/api/input", {"kind": "chat", "content": said})
        except Refused as e:
            return f"Could not wake {title}: {e}"
        except OSError:
            # 방이 그 사이 내려갔다 — 다음 바퀴가 보드의 status 로 보고 다시 띄운다
            return f"Could not wake {title}: the room did not answer"
        with self.woke_lock:
            # 깨운 때 = 깨우기 요청이 돌아온 때
            self.woke[key] = (time.monotonic(), job, again)
        return f"Woke {title} again" if again else f"Woke {title}"

    def loop(self, end: Callable[[], None]) -> None:
        """배차 바퀴 — 데몬 스레드에서 돈다. ``end`` 는 메인 스레드의 서버를 멈추는 함수(``server.shutdown``)."""
        while True:
            if not (self.dir / FLOW_FILE).is_file():
                # 흐름이 지워졌다(Delete flow 가 .trash 로 옮겼거나 손으로 지웠다) — 인스턴스도 끝난다.
                # 서버를 멈추면 main 의 serve_forever 가 돌아오고 finally 가 serve.json 을 치운다(종료 코드 0)
                print(
                    f"{time.strftime('%m-%d %H:%M:%S')} {FLOW_FILE} is gone; ending",
                    flush=True,
                )
                end()
                return
            try:
                said = self.lap()
            except Refused as e:  # 방 목록·지우기 등 그 밖의 요청이 거절됐다
                said = f"The board refused: {e}"
            except OSError:
                said = "Board is not reachable"
            except EngineError as e:
                said = f"Engine error: {e}"
            if said != self.sentence:
                print(f"{time.strftime('%m-%d %H:%M:%S')} {said}", flush=True)
            self.sentence = said
            self.wake.wait(LAP_SECONDS)
            self.wake.clear()


# ── 화면 ────────────────────────────────────────────────────────────────

# 몇 초마다 다시 그린다 — 사유를 쓰는 중이거나, 그려진 값에서 바꾼 칸이 있거나, 열어 본 기록이 있거나, 글자를 고르는 중이면(명령을 옮겨 적는다)
# 건너뛴다
REFRESH = """<script>
setInterval(function () {
  var typing = Array.prototype.some.call(document.querySelectorAll('textarea, select, input'), function (t) {
    if (t === document.activeElement) return true;
    if (t.tagName === 'TEXTAREA') return t.value; // 거절된 화면은 쓰던 사유를 채워 그린다
    if (t.tagName === 'SELECT') return t.value !== (t.querySelector('[selected]') || t.options[0]).value;
    return t.value !== t.defaultValue || t.checked !== t.defaultChecked; });
  if (!typing && !document.querySelector('details[open]') && getSelection().isCollapsed) location.reload();
}, REFRESH_MS);
</script>""".replace("REFRESH_MS", str(REFRESH_SECONDS * 1000))


# 새 일 폼의 `Files from` — 고른 것의 한 줄과 폴더에서 시작하기. 보드가 내준다
TASK = (
    "<script src='/static/flow-pick.js'></script>"
    "<script src='/static/flow-task.js'></script>"
)
# 아무것도 고르지 않았을 때의 줄
NOTHING = (
    "Rooms start with <code>STEP.md</code> only. Use this when the task is text, "
    "or when the steps fetch the files themselves."
)


def crumbs(name: str, base: str, case: int | None = None, at: str = "") -> str:
    """`Board › <흐름> › Task <n> › <at>` — Board 는 보드의 목록(base path 밖의 `/`)."""
    out = f"<a href='/'>Board</a> › <a href='{base}/'>{escape(name)}</a>"
    if at:
        return f"{out} › <a href='{base}/case/{case}'>Task {case}</a> › {escape(at)}"
    if case is not None:
        out += f" › Task {case}"
    return out


def first(text: str, n: int) -> str:
    line = text.splitlines()[0] if text else ""
    return line[:n] + "…" if len(line) > n else line


WAITING, ENDED = (
    "waiting for your answer",
    "ended without sending",
)  # 사람이 볼 방의 두 표시(7-2·7-4)


def your_turn_chip(case: dict, step: dict) -> str:
    """사람을 기다리는 건의 칩 — 사람 단계에 있거나, 결과를 골라야 한다."""
    if case.get("pick"):
        return " <span class='chip you'>waiting for your pick</span>"
    if step.get("by") == HUMAN:
        return " <span class='chip you'>waiting for you</span>"
    return ""


def ai_chip(case: dict) -> str:
    """목표의 모델이 만든 건의 작은 칩 — 흐름 화면의 건 옆."""
    return " <span class='chip'>AI</span>" if case.get("ai") else ""


def noted_chip(case: dict) -> str:
    """의견이 달린 건(마지막 사건이 의견)의 작은 칩 — 흐름 화면의 건 옆과 건 화면 머리."""
    return " <span class='chip'>note</span>" if case.get("noted") else ""


def room_link(post_id: str | None, text: str) -> str:
    """사람이 볼 방으로 가는 링크 — 흐름 화면의 건 옆과 건 화면. 방은 보드의 `/s/<글 id>/`."""
    if not post_id:
        return ""
    return f" <a class='chip you' href='/s/{escape(post_id)}/'>{text}</a>"


def entrants_line(text: str | None) -> str:
    """모델이 여럿인 단계의 건 — 참가자마다 지금 무엇을 하는가의 한 줄(`A sent · B working · C waiting for omlx`)."""
    if not text:
        return ""
    return f"<div class='mute' style='font-size:12px'>{escape(text)}</div>"


def done_by(step: dict) -> str:
    """`Steps and prompts` 의 단계 옆 — 누가 하는가. 모델이 하나면 서버·모델, 여럿이면 수와 끝내는 법."""
    if step["by"] == HUMAN:
        return "you"
    if len(step["models"]) > 1:
        return f"{len(step['models'])} models · {step['ends']}"
    (m,) = step["models"]
    return f"{m['endpoint']} · {m['model']}"


def leads_to(steps: list[dict], i: int) -> str:
    """단계 i 의 뒤 — 갈 곳, 건을 닫는 단계면 그것도(고치기 화면의 같은 말은 flow-modify.js)."""
    to = ", ".join(steps[i]["to"])
    if closes(steps, i):
        return f"sends to {to}, or closes the task" if to else "closes the task"
    return f"sends to {to or 'the end'}"


def models_list(step: dict) -> str:
    """모델이 여럿인 단계의 참가자 줄들 — 이름, 서버·모델, 관점."""
    if len(step["models"]) < 2:
        return ""
    return "".join(
        f"<div style='font-size:13px'><b>{e}</b> <span class='mute'>{escape(m['endpoint'])} · "
        f"{escape(m['model'])}</span>{escape(' — ' + m['angle']) if m.get('angle') else ''}</div>"
        for e, m in entrants(step).items()
    )


def goal_text(s: dict) -> str:
    """목표의 글 — 처음 세 줄만 보이고, 누르면 전부다(접는 것은 `look` 의 CSS)."""
    text = s.get("goal_text")
    if not text:
        return ""
    return (
        f"<details class='goal'><summary><span class='clip'>{escape(text)}</span>"
        "<span class='more'><span>Show all</span><span>Show less</span></span></summary></details>"
    )


def flow_page(
    s: dict,
    base: str,
    asking: bool = False,
    error: str = "",
    preset: bool = False,
    saved: int | None = None,
    posts: list[dict] | None = None,
) -> str:
    """흐름 화면(시안의 flowscreen) — 머리줄(Start·Stop, Modify), 새 일, 단계마다 열과 done 열, 단계와 프롬프트(읽기만)와
    Save as preset, Delete flow.

    ``asking`` 이면 Delete 의 확인 칸(이름을 적는다) — 쓰는 동안 다시 그리지 않는다. ``preset`` 이면 같은 이름의 내
    프리셋이 있어 버튼 글이 ``Replace preset <이름>``. ``saved`` 는 고치기(`/modify`, 보드가 받는다)를 저장하고 돌아온
    것 — 다시 뜰 방의 수, 멈춰 있는 동안 한 문장으로 보인다. ``posts`` 는 새 일이 시작할 수 있는 글들."""

    def line(key: str) -> str:
        """한 줄 — 도는 정리와 감사와 목표는 바퀴의 문장이 말한다."""
        said = s.get(key)
        if not said or said in s["sentence"]:
            return ""
        return f"<p class='sentence mute'>{escape(said)}</p>"

    run = "Running" if s["running"] else "Stopped"
    switch = "stop" if s["running"] else "start"
    counts = f"{s['open']} open" + (
        f" · {s['need_you']} need you" if s["need_you"] else ""
    )
    # Modify — 멈춰 있을 때만(화면은 보드가 그린다 `GET /f/<이름>/modify`). 지키는 것은 저장이다
    modify = (
        "<button disabled>Modify</button><span class='mute' style='font-size:13px'>Stop the flow to modify it.</span>"
        if s["running"]
        else f"<form method='get' action='{base}/modify'><button>Modify</button></form>"
    )
    head = (
        f"<div class='bar'><h1>{escape(s['name'])}</h1>"
        f"<span class='chip {'run' if s['running'] else 'stop'}'>{run}</span>"
        f"<form method='post' action='{base}/{switch}'><button>{switch.title()}</button></form>"
        f"{modify}<span class='spacer'></span><span class='mute'>{counts}</span></div>"
        # 바퀴의 한 문장 — 멈춰 있으면 칩과 같은 말이라 감춘다(멈춤 메모가 붙은 문장은 보인다)
        + (
            ""
            if s["sentence"] == "Stopped"
            else f"<p class='sentence mute'>{escape(s['sentence'])}</p>"
        )
        + (
            f"<p class='sentence'>{saved_sentence(saved)}</p>"
            if saved is not None and not s["running"]
            else ""
        )
        + line("goal")
        + goal_text(s)
        + "".join(line(k) for k in ("wiki", "branches", "commit", "tidy", "audit"))
    )
    stopped = (
        ""
        if s["running"]
        else "<span class='mute' style='font-size:13px'>The flow is stopped. Tasks wait until you press Start.</span>"
    )
    options = "".join(
        f"<option value='{escape(p['post_id'])}'>{escape(first(p['topic'], 60))}</option>"
        for p in posts or []
    )
    # 폼의 시작값은 가장 최근 건이 쓴 값이다. 두 고르는 칸은 저장소인 줄 아는 함께 쓰기에만 보인 채로 그린다
    last = s.get("last_folder")
    shared = bool(last and last["shared"])
    folder = f"value='{escape(last['path'])}'" if last else "hidden"
    task = (
        f"<section><h2>New task</h2><form method='post' action='{base}/task'>"
        "<textarea name='task' placeholder='What should this flow do? The first step gets this text.'></textarea>"
        "<div class='btns' style='margin-top:6px'><label>Files from <select name='from' style='max-width:100%'>"
        f"<option value=''>Nothing — rooms start empty</option>{options}"
        f"<option value='folder'{' selected' if last else ''}>A folder on this computer…</option></select></label>"
        "<input type='text' id='from-path' name='path' aria-label='Folder path' placeholder='/Users/you/project' "
        f"style='flex:1 1 240px;min-width:0' {folder}></div>"
        # git 저장소를 적었을 때만 보인다
        f"<div id='from-how' data-flow='{escape(s['name'])}' style='margin-top:6px'{'' if shared else ' hidden'}>"
        f"<label><input type='radio' name='how' value='copy'{'' if shared else ' checked'}> Copy it for every room</label> "
        f"<label><input type='radio' name='how' value='{SHARE}'{' checked' if shared else ''}> Rooms share it — each on its own branch</label></div>"
        f"<div style='margin-top:6px'><span id='from-size' class='mute' style='font-size:13px'>{NOTHING}</span></div>"
        "<div class='btns' style='margin-top:6px'><button class='primary'>Add task</button>"
        f"{stopped}</div></form></section>"
    )

    def items(cases: list[dict], step: dict) -> str:
        return (
            "".join(
                f"<li><a href='{base}/case/{c['n']}'>#{c['n']} {escape(first(c['title'], 34))}</a>"
                + ai_chip(c)
                + noted_chip(c)
                + your_turn_chip(c, step)
                + room_link(s["waiting"].get(str(c["n"])), WAITING)
                + room_link(s["ended"].get(str(c["n"])), ENDED)
                + entrants_line(s["entrants"].get(str(c["n"])))
                + "</li>"
                for c in cases
            )
            or "<li class='mute'>—</li>"
        )

    cols = ""
    for st in s["steps"]:
        you = st["by"] == HUMAN
        mark = " <span class='chip you'>you</span>" if you else ""
        cols += (
            f"<div class='col{' you' if you else ''}'><h2>{escape(st['name'])}{mark}</h2>"
            f"<ul>{items(st['cases'], st)}</ul></div>"
        )
    cols += f"<div class='col'><h2>done</h2><ul>{items(s['done'], {})}</ul></div>"
    notes = "".join(
        f"<div class='note'><b>{i}. {escape(st['name'])}</b> <span class='mute'>"
        f"{escape(done_by(st))} · {escape(leads_to(s['steps'], i - 1))}</span>"
        + models_list(st)
        + (f"<pre>{escape(st['prompt'])}</pre>" if st["prompt"] else "")
        + "</div>"
        for i, st in enumerate(s["steps"], 1)
    )
    steps = (
        "<section><details><summary>Steps and prompts</summary>"
        f"<p class='mute' style='font-size:13px;margin:4px 0'>Shared folder: {escape(s['shared'])}</p>"
        f"{picture(s['steps'])}{notes}"
        # Save as preset — 보드가 받는다(`POST /f/<이름>/save-preset`, 사람만). 같은 이름의 내 프리셋이 있으면 덮어쓴다
        f"<form method='post' action='{base}/save-preset' style='margin:8px 0 0'><button>"
        f"{'Replace preset ' + escape(s['name']) if preset else 'Save as preset'}</button></form>"
        "</details></section>"
    )
    # Delete flow — 보드가 받는다(`POST /f/<이름>/delete`, 사람만): 멈추고·인스턴스를 끝내고·그 흐름의 방을 지우고·
    # 폴더를 flows/.trash/ 로. 시안처럼 화면 안에서 이름을 다시 적어 확인한다(브라우저 대화상자 없음)
    delete = (
        "<div class='decide'><span>Deleting stops the flow, removes its rooms and moves its folder to "
        "flows/.trash/. Type the flow's name to confirm.</span>"
        f"<form class='btns' method='post' action='{base}/delete'>"
        f"<input type='text' name='name' style='flex:1 1 160px' placeholder='{escape(s['name'])}'>"
        f"<button>Delete</button><button formmethod='get' formaction='{base}/'>Cancel</button></form>"
        f"<span class='err'>{escape(error)}</span></div>"
        if asking
        else f"<form method='get' action='{base}/'><input type='hidden' name='delete' value='1'>"
        "<button>Delete flow…</button></form>"
    )
    body = (
        head
        + task
        + f"<div class='cols'>{cols}</div>"
        + steps
        + f"<section style='border-top:1px solid var(--line);padding-top:10px'>{delete}</section>"
    )
    script = TASK + ("" if asking else REFRESH)
    return page(s["name"], crumbs(s["name"], base), body, script)


def saved_sentence(n: int) -> str:
    """고치기를 저장한 뒤의 한 문장 — 다시 뜰 방의 수와, Start 는 사람이 누른다는 것."""
    if n <= 0:
        return "Saved. Press Start to go on."
    rooms_ = "1 room" if n == 1 else f"{n} rooms"
    return f"Saved. {rooms_} will restart with the new settings. Press Start to go on."


def case_page(
    c: dict,
    base: str,
    name: str,
    error: str = "",
    reason: str = "",
    *,
    seen: dict,
    posts: list[dict] | None = None,
) -> str:
    """건 화면(시안의 casescreen) — 일(본문), 사람의 결정(차례일 때), 지금까지 쓴 것(새것이 위).

    ``seen`` 은 흐름의 값(:meth:`Instance.state`) — 사람이 볼 방의 링크, 참가자들의 한 줄과 관점. ``posts`` 는 보드의 글들
    (글에서 시작한 건의 세 줄에만 쓴다).
    `Add a note`·`Drop the task` 는 닫히지 않은 건이면 언제나 있다 — `flow note`·`flow drop` 은 어느 상태에서든 된다."""
    n, state = c["n"], c["state"]
    mark = room_link(seen["waiting"].get(str(n)), WAITING) + room_link(
        seen["ended"].get(str(n)), ENDED
    )
    angles = {
        party(s, e): m.get("angle", "")
        for s in seen["steps"]
        for e, m in entrants(s).items()
    }
    chip = "done" if c["closed"] else state
    votes = c.get("votes", [])
    asking = [v for v in votes if v["now"] and v["now"]["stuck"]]
    picks = asking[0]["results"] if asking else []
    head = (
        f"<div class='bar'><h1>Task {n}</h1><span class='chip{' you' if c['human'] or picks else ''}'>"
        f"{escape(chip)}</span>{noted_chip(c)}{mark}</div>"
        f"{outcome_line(c, votes)}"
        f"{entrants_line(seen['entrants'].get(str(n)))}"
        f"{files_lines(c, name, seen['steps'], posts)}"
        f"{changes_lines(n, name, base, seen, posts)}"
        f"{repo_lines(c)}"
        f"{by_goal(c)}"
        f"<section><h2>Task</h2><pre>{escape(c['body'])}</pre></section>"
    )
    if c["closed"]:
        decision = "<section><p class='mute'>This task is done.</p></section>"
    else:
        buttons = "".join(
            f"<button formaction='{base}/case/{n}/pick' name='to' value='{who}'>Pick {who}</button>"
            for who in picks
        )
        if c["accept"]:
            buttons += f"<button class='primary' formaction='{base}/case/{n}/accept'>Accept</button>"
        buttons += "".join(
            f"<button formaction='{base}/case/{n}/send' name='to' value='{escape(to)}'>Send to {escape(to)}</button>"
            for to in c["sends"]
        )
        # 의견은 건을 움직이지 않는다 — 닫히지 않은 건이면 사람 차례가 아니어도 있다(Drop 과 같다)
        buttons += f"<button formaction='{base}/case/{n}/note'>Add a note</button>"
        buttons += f"<button formaction='{base}/case/{n}/drop'>Drop the task</button>"
        why = (
            "Reason (needed for every button but Accept)"
            if c["human"]
            else "Reason (needed for every button)"
        )
        turn = (
            ""
            if c["human"]
            else f"<p class='mute' style='margin:0'>Not your turn — this task is at <b>{escape(state)}</b>.</p>"
        )
        if picks:
            why = "Reason (needed for every button but Pick)"
            turn = (
                "<p style='margin:0'>No unanimous vote after "
                f"{plural(asking[0]['now']['round'])} — pick the result that goes on.</p>"
            )
        decision = (
            f"<section><h2>Your decision</h2>{turn}<form class='decide' method='post'>"
            f"<textarea name='note' placeholder='{why}'>{escape(reason)}</textarea>"
            f"<div class='btns'>{buttons}</div><span class='err'>{escape(error)}</span></form></section>"
        )
    written = (
        "".join(
            f"<div class='note'>{written_head(e, angles)}<pre>{escape(e['note'])}</pre></div>"
            for e in reversed(c["events"])
        )
        or "<p class='mute'>Nothing yet.</p>"
    )
    tables = "".join(votes_section(v) for v in votes if v["results"])
    body = (
        head
        + decision
        + tables
        + f"<section><h2>Written so far</h2>{written}</section>"
    )
    return page(f"Task {n}", crumbs(name, base, n), body, REFRESH)


def by_goal(c: dict) -> str:
    """목표의 모델이 만든 건 — 누가 썼고 왜 이 일인가."""
    if "goal" not in c:
        return ""
    return f"<p class='sentence'>Written by AI. {escape(c['goal'])}</p>"


def startable(posts: list[dict]) -> list[dict]:
    """새 일이 시작할 수 있는 글 — 흐름의 방과 복제하는 중인 글은 아니다."""
    return [p for p in posts if not p.get("flow") and not p.get("cloning")]


def files_lines(c: dict, name: str, steps: list[dict], posts: list[dict] | None) -> str:
    """글에서 시작한 건 — 어느 글에서 시작했고, 지금의 폴더가 어느 방이고, Accept 뒤 어느 글이 되었는가. ``posts`` 가 None 이면
    보드에 닿지 못했다."""
    files = c.get("files")
    if not files:
        return ""

    def link(post: dict, text: str) -> str:
        return f"<a href='/s/{escape(post['post_id'])}/'>{escape(text)}</a>"

    by_id = {p["post_id"]: p for p in posts or []}
    source, result = by_id.get(files["source"]), by_id.get(files["result"])
    gone = files["source"] if posts is None else "a deleted post"
    lines = [f"Started from: {escape(source['topic'] if source else gone)}"]
    at = files["at"]
    if at and not c["closed"]:
        who = {"name": name, "case": c["n"], **at}
        room_ = next((p for p in by_id.values() if p.get("flow") == who), None)
        step = next(s for s in steps if s["name"] == at["step"])
        text = party(step, at["entrant"])
        lines.append(f"Files now: {link(room_, text) if room_ else escape(text)}")
    if result:
        lines.append(f"Result: {link(result, result['topic'])}")
    return "".join(f"<div>{line}</div>" for line in lines)


def repo_lines(c: dict) -> str:
    """저장소를 함께 쓰는 건 — 저장소(폴더의 사본이면 그 폴더도)와 시작한 곳, 방마다의 브랜치, 닫힌 뒤에는 결과의 브랜치와 사람이 할 명령.

    닫힌 뒤의 결과와 명령은 커밋이 있는 브랜치의 것만이다 — 시작한 커밋 그대로인 것은 바퀴가 지운다. 저장소가 없어졌으면 알 수
    없으므로 모두 보인다."""
    shared = c.get("repo")
    if not shared:
        return ""
    where, now, start = shared["path"], shared["now"], shared["start"][:7]
    start = f"{shared['branch']} ({start})" if shared["branch"] else f"commit {start}"
    there = (Path(where) / ".git").is_dir()
    source = shared.get("folder")
    started = f"started from {start}"
    lines = [
        f"Repository: {where} · "
        + (
            f"the flow's copy of {source} · {started}"
            if source
            else f"{started} · nothing is copied"
        )
        + ("" if there else " · it is not there now")
    ]

    def commit(branch: str) -> str | None:
        return repo.commit_of(Path(where), branch)

    def note(branch: str) -> str:
        if not c["closed"]:
            return " · branch now" if branch == now else ""
        return " · not there now" if there and commit(branch) is None else ""

    lines += [
        f"{b['who']} — branch {b['branch']}{note(b['branch'])}"
        for b in shared["branches"]
    ]
    commands = ""
    if c["closed"]:
        empty = (None, shared["start"]) if there else ()
        kept = [b for b in shared["branches"] if commit(b["branch"]) not in empty]
        result = now if kind(c["events"][-1]) == "accept" else None
        if result and commit(result) in empty:
            lines.append("Result: no commits to merge")
            result = None
        elif result:
            lines.append(f"Result: branch {result} in {where}")
        if source:
            commands = copy_commands(source, where, result) if result else ""
        elif kept or result:
            commands = repo_commands(where, kept, result)
    return "".join(f"<div>{escape(line)}</div>" for line in lines) + commands


def repo_commands(where: str, branches: list[dict], result: str | None) -> str:
    """닫힌 건의 저장소에 사람이 할 일 — 결과를 합치고, 나머지를 치운다. 방의 폴더가 없어진 뒤 `prune` 을 해야 git 이 그 브랜치를
    놓아준다."""
    git = repo.git(where)
    rest = [b["branch"] for b in branches if b["branch"] != result]
    clear = [
        "# clear the rest — after the board has removed this task's rooms (the flow must be running)",
        f"{git} worktree prune",
        *([f"{git} branch -D {' '.join(rest)}"] if rest else []),
    ]
    take = ["# take the result into the branch you are on", f"{git} merge {result}"]
    blocks = [*([take] if result else []), clear]
    texts = ["\n".join(b) for b in blocks]
    return "".join(f"<pre>{escape(text)}</pre>" for text in texts)


def copy_commands(source: str, copy: str, result: str) -> str:
    """닫힌 건의 결과를 사본에서 꺼내는 명령 — 원본이 git 저장소면 거기로 합치고, 아니면 새 폴더에 푼다. 사본은 흐름의 것이라 사람이
    치울 것이 없다."""
    at = shlex.quote(Path(copy).as_posix())
    if (Path(source) / ".git").is_dir():
        git = repo.git(source)
        text = (
            f"# take the result into the branch you are on in {source}\n"
            f"{git} fetch {at} {result}\n{git} merge FETCH_HEAD"
        )
    else:
        text = (
            "# get the files of the result in a new folder named result\n"
            f"git clone -b {result} {at} result"
        )
    return f"<pre>{escape(text)}</pre>"


def changes_lines(
    n: int, name: str, base: str, seen: dict, posts: list[dict] | None
) -> str:
    """글에서 시작한 열린 건 — 방마다 바뀐 파일의 목록으로 가는 줄. 여기서는 비교하지 않는다(몇 초마다 다시 그린다)."""
    files = files_now(seen, n)
    here = rooms_to_compare(posts or [], name, n, files) if files else []
    if not here:
        return ""
    if files["source"] not in [p["post_id"] for p in posts]:
        return "<div>The starting post is gone — no comparison.</div>"
    names = {(s["name"], e): party(s, e) for s in seen["steps"] for e in entrants(s)}
    order = list(names)
    here = [r for r in here if (r["step"], r["entrant"]) in names]
    here.sort(key=lambda r: order.index((r["step"], r["entrant"])))
    return "".join(
        f"<div>{escape(names[r['step'], r['entrant']])} — "
        f"<a href='{base}/case/{n}/diff/{escape(r['post_id'])}'>changed files</a>"
        f"{' · files now' if is_at(r, files) else ''}</div>"
        for r in here
    )


def changes_page(who: str, title: str, found: list[Change], here: str) -> str:
    """방 하나의 바뀐 파일들 — 무엇과 비교했는가, 파일마다 종류와 줄 수. ``here`` 는 이 화면의 주소."""
    count = sum(not c.files for c in found)
    shown, left = capped(found)

    def named(c: Change) -> str:
        if c.files:  # 접힌 폴더는 열지 않는다
            return escape(c.path)
        where = f"{here}?file={urllib.parse.quote(c.path, safe='/')}"
        return f"<a href='{where}'>{escape(c.path)}</a>"

    rows = "".join(
        f"<tr><td class='mute'>{c.kind}</td><td>{named(c)}</td><td>{c.size()}</td></tr>"
        for c in shown
    )
    return (
        f"<div class='bar'><h1>{escape(who)} — "
        f"{f'{n_files(count)} changed' if count else 'no files changed'}</h1></div>"
        f"<p class='sentence mute'>{escape(against(title))}</p>"
        f"<table class='changes'><tbody>{rows}</tbody></table>"
        f"<div class='mute'>{left}</div>"
    )


def diff_page(who: str, title: str, change: Change, here: str) -> str:
    """파일 하나의 차이 — 더한 줄과 뺀 줄은 줄머리의 `+`·`-` 와 바탕색으로."""
    shown, left = capped(change.diff())
    marks = {"+": " class='add'", "-": " class='del'"}
    rows = "".join(f"<span{marks.get(x[0], '')}>{escape(x)}</span>" for x in shown)
    return (
        f"<div class='bar'><h1>{escape(change.path)}</h1>"
        f"<span class='mute'>{change.kind} {change.size()}</span></div>"
        f"<p class='sentence mute'>{escape(against(title))}</p>"
        f"<p class='sentence'><a href='{here}'>All changed files of {escape(who)}</a></p>"
        f"<pre class='diff'>{rows}</pre><div class='mute'>{left}</div>"
    )


def plural(rounds_: int) -> str:
    return f"{rounds_} round{'' if rounds_ == 1 else 's'}"


def outcome(v: dict) -> str | None:
    """투표 단계 하나가 어떻게 되었는가(또는 지금 어떤가)의 한 문장 — 표를 다 하기 전에 버린 건은 할 말이 없다."""
    now, n = v["now"], len(v["rounds"])
    if v["recommended"]:
        total = len(v["results"])
        return (
            f"Vote finished in round {n} — Recommended: {v['recommended']} "
            f"({total} of {total})."
        )
    if v["picked"]:
        full = len(v["rounds"][-1]) == len(v["results"])
        ended = "ended without agreement after" if full else "was ended in"
        return f"Vote {ended} round {n} — you picked {v['picked']}."
    if now is None:
        return None
    if now["stuck"]:
        return f"No agreement after {plural(now['round'])} — waiting for your pick."
    doing = "voting" if now["voting"] else "revising" if now["round"] > 1 else "working"
    return f"Round {now['round']} of {now['rounds']} — {doing}."


def outcome_line(c: dict, votes: list[dict]) -> str:
    """건 화면 맨 위 — 투표가 어떻게 되었고 건이 사람을 기다리는가. 투표 단계가 여럿이면 문장 앞에 그 단계."""
    said = [(v["step"], outcome(v)) for v in votes]
    lines = [f"{s}: {o}" if len(votes) > 1 else o for s, o in said if o]
    if lines and c["human"]:
        lines.append(f"Waiting for you at {c['state']}.")
    return f"<p class='sentence'>{escape(' '.join(lines))}</p>" if lines else ""


def round_results(v: dict) -> list[str]:
    """표를 다 낸 바퀴마다 결과 한 줄 — 갈렸으면 표가 어떻게 나뉘었고 그다음이 무엇이었나."""
    out = []
    for i, votes in enumerate(v["rounds"], 1):
        if len(votes) < len(v["results"]):
            continue
        got = sorted(Counter(votes.values()).values(), reverse=True)
        if len(got) == 1:
            out.append(
                f"Round {i}: {got[0]} of {got[0]} for {next(iter(votes.values()))}"
            )
            continue
        then = ""
        if i < len(v["rounds"]) or (v["now"] and not v["now"]["stuck"]):
            then = f" → round {i + 1}"
        elif v["picked"] or v["now"]:
            then = " → your pick"
        out.append(f"Round {i}: split {'–'.join(map(str, got))}{then}")
    return out


def votes_section(v: dict) -> str:
    """투표 단계 하나의 표 — 결과마다 마지막 득표(몰표면 `Recommended`), 바퀴마다 누가 누구에게, 그리고 근거: 마지막 표의
    글을 쓴 그대로."""
    names = v["results"]
    if v["tally"]:
        tally = " · ".join(
            f"<b>{who}</b> {got} of {len(names)}"
            + (
                " <span class='chip run'>Recommended</span>"
                if who == v["recommended"]
                else ""
            )
            for who, got in v["tally"].items()
        )
    else:
        tally = "<span class='mute'>No votes yet.</span>"
    heads = "".join(f"<th>Round {i}</th>" for i in range(1, len(v["rounds"]) + 1))
    rows = "".join(
        f"<tr><th>{who}</th>"
        + "".join(f"<td>{r.get(who, '—')}</td>" for r in v["rounds"])
        + "</tr>"
        for who in names
    )
    said = "".join(
        f"<div class='note'><b>{who} said:</b><pre>{escape(text)}</pre></div>"
        for who, text in v["said"].items()
    )
    return (
        f"<section><h2>Votes at {escape(v['step'])}</h2><p style='margin:0'>{tally}</p>"
        "<div style='overflow-x:auto'><table class='votes'><thead><tr><th>Model</th>"
        f"{heads}</tr></thead><tbody>{rows}</tbody></table></div>"
        + "".join(
            f"<div class='mute' style='font-size:13px'>{line}</div>"
            for line in round_results(v)
        )
        + f"{said}</section>"
    )


def written_head(e: dict, angles: dict[str, str]) -> str:
    """`Written so far` 의 사건 머리 — 의견은 그 자리(`note at <state>`), 참가자의 결과는 그 이름과 관점, 표는 누구에게, 그 밖에는 떠난 곳
    → 간 곳."""
    if kind(e) == PART:
        return f"<b>{escape(e['by'])}</b> <span class='mute'>{escape(angles.get(e['by'], ''))}</span>"
    if kind(e) == BALLOT:
        return f"<b>{escape(e['by'])}</b> <span class='mute'>votes for {voted_for(e)}</span>"
    if kind(e) == NOTE:
        return f"<b>note</b> <span class='mute'>at {escape(e['to_state'])}</span>"
    return f"<b>{escape(e['from_state'])}</b> <span class='mute'>→ {escape(e['to_state'])}</span>"


def message_page(
    title: str, text: str, name: str, base: str, script: str = REFRESH
) -> str:
    return page(
        title,
        crumbs(name, base),
        f"<div class='bar'><h1>{escape(title)}</h1></div><pre>{escape(text)}</pre>",
        script,
    )


# ── HTTP ────────────────────────────────────────────────────────────────


def handler_for(inst: Instance) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def send(
            self, code: int, body: str, kind: str = "text/html; charset=utf-8"
        ) -> None:
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def see_other(self, where: str) -> None:
            self.send_response(303)
            self.send_header("Location", where)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def refused(self) -> bool:
            """요청 출처 규칙(:mod:`agent_board.request_origin`) — 어긋나면 403 을 보내고 True."""
            why = refusal(
                self.command,
                self.headers.get("Host"),
                self.headers.get("Origin"),
                inst.allowed,
            )
            if why is not None:
                self.send(403, message_page("Refused", why, inst.name, inst.base))
            return why is not None

        def case(self, view: dict, error: str = "", reason: str = "") -> str:
            """건 화면 — 보드의 글들은 글에서 시작한 건에만 읽는다."""
            posts = inst.posts() if view.get("files") else None
            return case_page(
                view,
                inst.base,
                inst.name,
                error,
                reason,
                seen=inst.state(),
                posts=posts,
            )

        def diff(self, n: int, post_id: str, file: str) -> None:
            """방 하나의 바뀐 파일들, ``file`` 이 있으면 그 파일의 차이 — 다시 그리지 않는다(열 때마다 비교한다)."""
            here = f"{inst.base}/case/{n}/diff/{post_id}"
            try:
                who, title, found = inst.compared(n, post_id)
            except OSError as e:
                raise EngineError(f"Could not compare the folders: {e}") from None
            if not file:
                body = changes_page(who, title, found, here)
            else:
                change = find(found, file)
                if change is None:
                    raise EngineError(f'"{file}" is not a changed file of {who}.')
                body = diff_page(who, title, change, here)
            where = crumbs(inst.name, inst.base, n, f"{who} changes")
            self.send(200, page(f"Task {n} — {who}", where, body, ""))

        def do_GET(self) -> None:
            if self.refused():
                return
            parts = urllib.parse.urlsplit(self.path)
            path, query = parts.path, urllib.parse.parse_qs(parts.query)
            m = re.fullmatch(r"/case/(\d+)", path)
            diff = re.fullmatch(r"/case/(\d+)/diff/([^/]+)", path)
            api = re.fullmatch(r"/api/case/(\d+)(/folders)?", path)
            try:
                if path == "/":
                    asking = "delete" in query
                    state = inst.state()
                    error = query.get("error", [""])[0]
                    raw = query.get("saved", [""])[0]
                    saved = int(raw) if raw.isdigit() else None
                    # 같은 이름의 내 프리셋이 있으면 버튼 글이 "Replace preset <이름>"
                    preset = (
                        inst.dir.parent / PRESETS_DIR / f"{inst.name}.json"
                    ).is_file()
                    posts = startable(inst.posts() or [])
                    self.send(
                        200,
                        flow_page(
                            state, inst.base, asking, error, preset, saved, posts
                        ),
                    )
                elif path == "/api/state":
                    self.send(200, json.dumps(inst.state()), "application/json")
                elif api and api.group(2):
                    self.send_json(200, inst.folders(int(api.group(1))))
                elif api:  # 건 하나 — 엔진의 view-case 그대로
                    view = inst.engine("view-case", case=int(api.group(1)))
                    self.send(200, json.dumps(view), "application/json")
                elif m:
                    view = inst.engine("view-case", case=int(m.group(1)))
                    body = self.case(view)
                    self.send(200, body)
                elif diff:
                    file = query.get("file", [""])[0]
                    self.diff(int(diff.group(1)), diff.group(2), file)
                else:
                    self.send(
                        404, message_page("Not found", path, inst.name, inst.base)
                    )
            except EngineError as e:
                if path == "/api/state":  # 보드가 읽어 목록의 줄에 그 문장을 보인다
                    self.send(500, json.dumps({"error": str(e)}), "application/json")
                elif api:  # 없는 건
                    self.send(404, json.dumps({"error": str(e)}), "application/json")
                else:
                    again = "" if diff else REFRESH  # 비교는 열 때만 한다
                    page_ = message_page("Engine", str(e), inst.name, inst.base, again)
                    self.send(404 if m or diff else 500, page_)

        def do_POST(self) -> None:
            if self.refused():
                return
            path = urllib.parse.urlsplit(self.path).path
            size = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(size).decode()
            form = urllib.parse.parse_qs(raw)
            m = re.fullmatch(r"/case/(\d+)/(send|accept|drop|note|pick)", path)
            api = re.fullmatch(r"/api/case/(\d+)/(send|note)", path)
            if path == "/start":
                inst.switch(True)
                self.see_other(f"{inst.base}/")
            elif path == "/stop":
                inst.stop()
                self.see_other(f"{inst.base}/")
            elif path == "/task":  # 새 일 — 첫 단계의 차례가 된다(`flow new`)
                text, source, how, path = (
                    form.get(k, [""])[0] for k in ("task", "from", "how", "path")
                )
                if source == "folder" and how == SHARE:
                    refused = inst.share_task(text, path)
                else:
                    refused = inst.new_task(text, source, path)
                if refused is None:
                    self.see_other(f"{inst.base}/")
                else:
                    self.send(
                        409, message_page("Not added", refused, inst.name, inst.base)
                    )
            elif api:
                self.api_decide(int(api.group(1)), api.group(2), raw)
            elif m:
                n, verb = int(m.group(1)), m.group(2)
                note = form.get("note", [""])[0]
                # 화면의 칸 하나를 버튼들이 함께 쓴다 — 판정은 `/api/` 와 같은 `decide`
                refused = inst.decide(n, verb, note, form.get("to", [""])[0])
                if refused is None:
                    # 의견은 건을 움직이지 않는다 — 그 건 화면으로. 그 밖의 결정은 흐름 화면으로
                    where = f"/case/{n}" if verb == "note" else "/"
                    self.see_other(f"{inst.base}{where}")
                    return
                # 거절 — 건 화면을 그 문장과 쓰던 사유를 그대로 둔 채 다시 그린다
                try:
                    view = inst.engine("view-case", case=n)
                    body = self.case(view, refused, note)
                except EngineError:
                    body = message_page("Not done", refused, inst.name, inst.base)
                self.send(409, body)
            else:
                self.send(404, message_page("Not found", path, inst.name, inst.base))

        def api_decide(self, n: int, verb: str, raw: str) -> None:
            """`POST /api/case/<n>/send|note` — JSON 본문 ``{"to", "note"}`` 을 화면의 폼과 같은 `decide` 로.
            답은 ``{"state"}``(건의 새 상태), 거절은 409 ``{"error"}`` — 화면과 같은 문장."""
            kind = (self.headers.get("Content-Type") or "").split(";")[0].strip()
            if kind != "application/json":
                return self.send_json(
                    415, {"error": "Send JSON (Content-Type: application/json)."}
                )
            try:
                body = json.loads(raw)
            except ValueError:
                body = None
            if not isinstance(body, dict):
                return self.send_json(400, {"error": "The body is not a JSON object."})
            refused = inst.decide(
                n, verb, str(body.get("note") or ""), str(body.get("to") or "")
            )
            if refused is not None:
                return self.send_json(409, {"error": refused})
            self.send_json(200, {"state": inst.engine("view-case", case=n)["state"]})

        def send_json(self, code: int, value: dict) -> None:
            self.send(code, json.dumps(value), "application/json")

        def log_message(self, fmt: str, *args) -> None:  # 요청마다 찍지 않는다
            return

    return Handler


def main(args: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="python -m agent_board.flow serve")
    parser.add_argument("name")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--board", required=True, help="the board's address")
    parser.add_argument("--base-path", default="", help="e.g. /f/<name>")
    opts = parser.parse_args(args)
    inst = Instance(opts.name, opts.board, opts.base_path)
    server = ThreadingHTTPServer(("127.0.0.1", opts.port), handler_for(inst))
    port = server.server_address[1]
    marker = inst.dir / "serve.json"
    # 끝내라는 요청(POSIX SIGTERM, Windows Ctrl+Break)도 정상 종료로 — serve.json 을 지우고 끝난다. 쓰기 전에 잡아
    # 두고, 쓴 뒤의 모든 것을 try 안에
    osdep.on_terminate(lambda *_: sys.exit(0))
    try:
        marker.write_text(
            json.dumps({"pid": os.getpid(), "port": port}),
            encoding="utf-8",
            newline="\n",
        )
        print(f"{inst.name}: listening on http://127.0.0.1:{port}", flush=True)
        threading.Thread(target=inst.loop, args=(server.shutdown,), daemon=True).start()
        server.serve_forever()
    finally:
        for job in inst.jobs:
            job.close()
        inst.end_jobs()
        marker.unlink(missing_ok=True)
