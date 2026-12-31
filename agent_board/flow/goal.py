"""goal — 흐름의 목표(v1.80.0). 정의의 `goal` 이 있고 열린 일이 없으면, 목표의 모델이 기록을 읽고 다음 일을 쓴다.

- 묻는 법은 옆 실행(`side_run.run`) 하나다. 답은 `{"task", "why"}`(다음 일)이거나 `{"done": true, "why"}`(끝)다.
- 그 일은 목표가 만든 일 가운데 결과를 남기고 닫힌 가장 최근 것의 결과에서 시작하고, 없으면 목표의 폴더에서 시작한다
  (:meth:`Goal.begins`). 모델도 같은 자리를 읽는다. 폴더가 없는 목표면 빈 방이다.
- 멈춤은 `state/goal.json` 하나에 있고 Start 가 새로 쓴다(:meth:`Goal.begin`). `done` 은 끝났다는 까닭, `problem` 은 다음 일을 얻지 못한
  까닭 — 둘 중 하나가 있거나 `tasks` 건을 만들었으면 목표가 끝난 것이고, 흐름이 스스로 멈춘다(:meth:`Goal.over`). `from` 은 Start 때까지 목표가 만든 일의 수다: 이번에 만든 수는 장부에서 센다.
- 도중에 끝낸 것은 아무것도 적지 않는다. 묻는 동안 사람이 일을 넣었으면 그 답은 버리고, 그 일이 닫힌 뒤 새 기록으로 다시 묻는다.
"""

from __future__ import annotations

import json
import os
import tempfile
import urllib.parse
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from string import Template

from agent_board import json_file, osdep, repo, side_run
from agent_board.flow.after import After
from agent_board.flow.audit import case_text, summary
from agent_board.flow.compare import legible, walk
from agent_board.flow.definition import CLOSED, FLOW_FILE, GOAL, HUMAN, goal_tasks
from agent_board.flow.dispatch import Refused, board, command
from agent_board.flow.ledger import Ledger, kind
from agent_board.flow.tidy import Tidy
from agent_board.flow_env import CLI_ENV, SHARE

QUERY = Path(__file__).resolve().parent / "goal.md"
GOAL_S = 600  # 한 번 묻는 시간 상한
GOAL_TURNS = 30
COPY_LOOK_S = 0.5  # 폴더의 복사가 끝났는지 보는 간격
ANSWER = "answer.json"  # 모델이 답을 쓰는 파일 — 질의가 이 이름을 말한다
RECENT = 3  # 전문을 주는 가장 최근 일의 수
CLOSINGS = {"accept": "accepted", "drop": "dropped"}

# 흐름 화면의 Goal 줄 — 한 번에 하나
WRITING = "Goal: writing the next task…"
MADE = Template("Goal: $made of $tasks made since Start.")
REACHED = Template("Goal reached: $why")
LIMIT = Template("Goal: $tasks made. Press Start to go on.")
STUCK = Template("Goal: no next task — $why. Press Start to ask again.")

# 읽을 자리가 있을 때만 질의에 끼우는 줄
RESULT = Template(
    "- `files.txt`: every file of the work so far, with its size in bytes. The files are under `$folder`; "
    "read them there and do not change them.\n"
)
WIKI = Template(
    "- `$folder`: the flow's wiki, what earlier rooms learned. Start with its `index.md` when there is one; "
    "do not change it.\n"
)


class Stuck(Exception):
    """다음 일을 만들 수 없다 — 글은 그 까닭."""


@dataclass(frozen=True)
class Begin:
    """다음 일이 시작하는 자리."""

    args: tuple[str, ...] = ()  # `flow goal` 에 줄 말 — 빈 방이면 없다
    folder: str = ""  # 그 파일이 있는 폴더, 함께 쓰는 저장소면 저장소, 처음 복사하는 폴더면 그 폴더
    commit: str = ""  # 함께 쓰는 저장소의 커밋
    topic: str = ""  # 처음 복사하는 폴더면 그 사본이 될 글의 제목


def judge(text: str) -> tuple[str, str]:
    """답 → (다음 일의 글, 까닭). 목표가 끝났으면 글이 "". 첫 `{` 부터 JSON 객체 하나를 읽는다."""
    try:
        raw, _end = json.JSONDecoder().raw_decode(text[text.index("{") :])
    except ValueError:
        raise Stuck("the answer is not a JSON object") from None
    task, why, done = raw.get("task", ""), raw.get("why"), raw.get("done", False)
    if not isinstance(why, str) or not why.strip():
        raise Stuck('the answer has no "why"')
    if not isinstance(task, str) or not isinstance(done, bool):
        raise Stuck('the answer\'s "task" is not a text or its "done" is not true')
    if done == bool(task.strip()):
        raise Stuck('the answer has to hold either "task" or "done"')
    return task.strip(), " ".join(why.split())


def task_line(case: dict, last: dict) -> str:
    """`tasks.md` 의 한 줄 — 제목과 어떻게 닫혔는가. 사람의 Accept 에는 글이 없다."""
    how = f"- #{case['n']} {case['title']} — {CLOSINGS[kind(last)]}"
    if last["by"] == HUMAN and kind(last) == "accept":
        return how
    return f"{how}: {last['note'].strip().splitlines()[0][:200]}"


def listing(folder: Path) -> str:
    """`files.txt` — 경로와 크기, 한 줄에 하나."""
    rows = sorted((legible(name), item.size) for name, item in walk(folder))
    return "".join(f"{name}  {size}\n" for name, size in rows)


class Goal(After):
    """흐름 하나의 목표. ``add`` 는 엔진에 사람의 자리로 하는 말(`serve.Instance.human`) — 거절이면 그 문장."""

    def __init__(
        self,
        folder: Path,
        board_url: str,
        tidy: Tidy,
        add: Callable[..., str | None],
        done: Callable[[], object],
    ) -> None:
        super().__init__(done)
        self.dir = folder
        self.board = board_url
        self.tidy = tidy
        self.add = add
        self.record = folder / "state" / "goal.json"
        self.idle = False  # 이번 바퀴에 열린 일이 없는가(:meth:`look`)

    def aim(self) -> dict | None:
        """정의의 목표 — 없으면 아무것도 하지 않는다."""
        return (json_file.read(self.dir / FLOW_FILE) or {}).get(GOAL)

    def marks(self) -> dict:
        return json_file.read(self.record) or {"from": 0, "done": "", "problem": ""}

    def made(self) -> int:
        """이번 Start 뒤로 만든 일의 수."""
        with Ledger.reading(self.dir) as ledger:
            return len(ledger.goal_cases()) - self.marks()["from"]

    def begin(self) -> None:
        """Start — 센 것과 멈춘 까닭을 지운다."""
        if self.aim():
            with Ledger.reading(self.dir) as ledger:
                count = len(ledger.goal_cases())
            json_file.write(self.record, {"from": count, "done": "", "problem": ""})

    def look(self, view: dict) -> None:
        self.idle = view["open"] == 0

    def quiet(self) -> bool:
        """열린 일이 없고, 닫힌 일의 뒤처리(결과 글·wiki 커밋)를 이번 바퀴가 했는가. 바퀴의 ``view`` 뒤에 생긴 일이나 닫힌 일이 있으면
        아직이다 — 다음 바퀴가 본다."""
        if not self.idle:
            return False
        with Ledger.reading(self.dir) as ledger:
            return not ledger.cases() and ledger.last_closing() == self.tidy.closing

    def wants(self) -> str:
        """다음 일을 만들 때면 목표의 모델의 서버, 아니면 "". wiki 정리가 돌면 그 뒤에 한다."""
        aim = self.aim()
        if aim is None or self.tidy.server or not self.quiet() or self.ended(aim):
            return ""
        return aim["endpoint"]

    def ended(self, aim: dict) -> bool:
        """이번 Start 의 목표가 끝났는가 — 닿았거나, 다음 일을 얻지 못했거나, 다 만들었다."""
        marks = self.marks()
        return bool(marks["done"] or marks["problem"] or self.made() >= goal_tasks(aim))

    def over(self) -> bool:
        """목표가 끝났고 남은 일이 없는가 — 흐름을 멈출 때다."""
        aim = self.aim()
        return bool(aim) and not self.server and self.quiet() and self.ended(aim)

    def start(self) -> None:
        aim = self.aim()
        self.launch(aim["endpoint"], aim)

    def work(self, aim: dict) -> None:
        """한 번 묻고 일을 만든다 — 자기 스레드에서."""
        try:
            place = Path(tempfile.mkdtemp(prefix="agent-board-goal-"))
            try:
                done = self.next(aim, place)
            finally:
                osdep.remove_tree(place)
        # 답의 글자를 파일이나 명령에 적지 못하면 ValueError 다
        except (Stuck, side_run.NoAnswer, OSError, ValueError) as e:
            stop = {"problem": " ".join(str(e).split()).removesuffix(".")}
        else:
            stop = {"done": done} if done else {}
        if stop and not self.halt.is_set():
            json_file.write(self.record, {**self.marks(), **stop})

    def next(self, aim: dict, place: Path) -> str:
        """다음 일을 만든다 → 목표가 끝났으면 그 까닭, 아니면 "". ``place`` 는 저장소의 커밋을 풀 빈 폴더."""
        begin = self.begins(aim)
        folder = Path(begin.folder) if begin.folder else None
        if begin.commit:
            repo.unpack(folder, begin.commit, place)
            folder = place
        wiki = self.tidy.folder()
        places = [
            *([RESULT.substitute(folder=folder)] if folder else []),
            *([WIKI.substitute(folder=wiki)] if wiki else []),
        ]
        text = side_run.run(
            os.environ[CLI_ENV],
            aim,
            Template(QUERY.read_text(encoding="utf-8")).substitute(
                places="".join(places)
            ),
            turns=GOAL_TURNS,
            seconds=GOAL_S,
            stop=self.halt,
            files=self.inputs(aim, folder),
            tools=("read_file", "write_file", "edit_file"),
            writes=ANSWER,
        )
        task, why = judge(text)
        if self.halt.is_set():
            return ""
        if not task:
            return why
        if not begin.topic:
            self.make(task, why, *begin.args)
            return ""
        path, made = "/api/posts", False
        body = {
            "topic": begin.topic,
            "endpoint": aim["endpoint"],
            "knobs": {"model": aim["model"]},
            "clone_folder": begin.folder,
        }
        post = self.ask_board("POST", path, body)["post_id"]
        try:
            if self.copied(post):
                made = self.make(task, why, "copy", post, begin.folder)
        finally:
            if (
                not made
            ):  # 이 글로 시작할 일이 없다. 복사가 실패한 글은 보드가 벌써 지웠다
                with suppress(Refused):
                    self.ask_board("DELETE", f"{path}/{post}")
        return ""

    def make(self, task: str, why: str, *start: str) -> bool:
        """새 건을 넣는다 → 넣었는가. 사람이 그 사이 넣은 일이 열려 있으면 넣지 않는다."""
        refused = self.add("goal", why, *start, note=task)
        if refused:
            with Ledger.reading(self.dir) as ledger:
                busy = ledger.cases()
            if not busy:
                raise Stuck(refused)
        return not refused

    def copied(self, post: str) -> bool:
        """글의 복사가 끝나기를 기다린다 → 끝났는가(멈추라고 했으면 아니다)."""
        while not self.halt.wait(COPY_LOOK_S):
            job = self.ask_board("GET", f"/api/posts/{post}/clone")
            if job["state"] == "failed":
                raise Stuck(f"could not copy the folder: {job['error']}")
            if job["state"] == "done":
                return True
        return False

    def inputs(self, aim: dict, folder: Path | None) -> dict[str, str]:
        """모델이 읽을 것(이름 → 글)."""
        flow = json_file.read(self.dir / FLOW_FILE)
        with Ledger.reading(self.dir) as ledger:
            events, cases = ledger.all_events(), ledger.cases(closed=True)
        closed = [c for c in cases if c["state"] == CLOSED]
        mine = {c["n"]: [e for e in events if e["case_n"] == c["n"]] for c in closed}
        lines = [task_line(c, mine[c["n"]][-1]) for c in closed]
        return {
            "goal.md": aim["text"],
            "tasks.md": "\n".join(lines or ["No tasks yet."]) + "\n",
            "summary.md": summary(flow, events),
            **{
                f"cases/{c['n']}.md": case_text(c, mine[c["n"]])
                for c in closed[-RECENT:]
            },
            **({"files.txt": listing(folder)} if folder else {}),
        }

    def ask_board(self, method: str, path: str, body: dict | None = None):
        try:
            return board(self.board, method, path, body)
        except Refused:
            raise
        except OSError:
            raise Stuck("the board is not reachable") from None

    def begins(self, aim: dict) -> Begin:
        """다음 일이 시작하는 자리 — 같은 폴더를 같은 법으로 쓴, 목표가 만든 일들의 결과를 새것부터 본다."""
        if not aim.get("folder"):
            return Begin()
        ask = "/api/folder?" + urllib.parse.urlencode({"path": aim["folder"]})
        found = self.ask_board("GET", ask)
        path = found["path"]
        with Ledger.reading(self.dir) as ledger:
            accepted = ledger.goal_accepted()
            shared = [n for n in accepted if (ledger.repo(n) or {}).get("path") == path]
            copied = [ledger.files(n) for n in accepted if ledger.folder(n) == path]
        if aim["how"] == SHARE:
            if found["repo"] is None:
                raise Stuck("that folder is not a git repository")
            for n in shared:
                branch = self.result_branch(n)
                commit = branch and repo.commit_of(Path(path), branch)
                if commit:
                    return Begin(("repo", path, branch, commit), path, commit)
            now = repo.head(Path(path))
            if now is None:
                raise Stuck(f"could not find the current commit of {path}")
            return Begin(("repo", path, *now), path, now[1])
        posts = {p["post_id"]: p for p in self.ask_board("GET", "/api/posts")}
        for files in copied:
            post = posts.get(files["result"])
            if post:
                return Begin(("copy", post["post_id"], path), post["workspace"])
        return Begin(folder=path, topic=found["name"])

    def result_branch(self, n: int) -> str | None:
        """저장소를 함께 쓴 닫힌 건의 결과 브랜치 — 엔진이 사건에서 계산한다."""
        out = command(self.dir.name, "view-case", case=n)
        if out.returncode != 0:
            raise Stuck(out.stderr.strip().removeprefix("flow: "))
        return json.loads(out.stdout)["repo"]["now"]

    def line(self, view: dict) -> str:
        """화면의 한 줄 — 도는 중인가, 끝났는가, 왜 멈췄는가, 몇 건을 만들었는가. 목표가 없으면 ""."""
        aim = self.aim()
        if aim is None:
            return ""
        if self.server:
            return WRITING
        marks, most, made = self.marks(), goal_tasks(aim), self.made()
        if marks["done"]:
            return REACHED.substitute(why=marks["done"])
        if marks["problem"]:
            return STUCK.substitute(why=marks["problem"])
        tasks = f"{most} task{'' if most == 1 else 's'}"
        if made >= most and not view["open"]:
            return LIMIT.substitute(tasks=tasks)
        return MADE.substitute(made=made, tasks=tasks)
