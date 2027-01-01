"""copies — 흐름이 가진 원본 폴더의 git 사본(v1.81.0). 원본 경로마다 하나, `<흐름>/repos/` 아래에 있고 흐름을 지우면 함께 없어진다.

규칙 하나: 일이 원본에서 시작할 때마다 원본의 지금 모습을 사본에 가져오고(:func:`bring`), 방은 그 커밋에서 갈라진다. 원본에는 아무것도
적지 않는다.

- 원본이 git 저장소면 커밋한 것만 온다. 그 밖의 폴더면 그 안의 파일로 커밋 하나를 만든다.
- 사본에는 `.git` 만 있다 — 방은 worktree 로만 일한다. 원격도 없다: 방의 `git push` 가 원본에 닿지 않는다.
- 사본의 자리에 폴더가 있으면 온전한 것이다: 옆 이름에 만들고, 시작할 커밋까지 생긴 뒤에 바꿔 넣는다.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from string import Template

from agent_board import osdep, repo
from agent_board.flow.dispatch import Refused, board
from agent_board.flow.rounds import rooms_prefix

REPOS = "repos"  # 흐름의 폴더 안, 사본들의 자리
PART = ".part"  # 만드는 중인 사본의 이름 끝
COPY_S = 600  # git 명령 하나의 시간 상한
BRANCH = "main"  # git 저장소가 아닌 원본의 파일이 커밋되는 브랜치

# 엔진이 만드는 저장소와 커밋은 이 컴퓨터의 git 설정과 상관없이 같다. `repo` 는 ref 를 파일로 둔 저장소만 읽는다
FILES = {"GIT_DEFAULT_REF_FORMAT": "files"}
OURS = {
    **FILES,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    **{f"GIT_{who}_NAME": "Agent Board" for who in ("AUTHOR", "COMMITTER")},
    **{f"GIT_{who}_EMAIL": "agent-board@localhost" for who in ("AUTHOR", "COMMITTER")},
}


# 사본은 한 번에 하나만 만든다 — 사람의 일과 목표가 함께 같은 사본을 만들면 서로의 것을 지운다. 흐름마다 인스턴스가 하나라 프로세스 안의 잠금이면 된다
LOCK = threading.Lock()


# 사람이 고른 브랜치의 거절. 방의 이름이면 가져오기가 사본에 있는 그 방의 커밋을 덮어쓴다
TAKEN = Template(
    "The branch $branch is a name this flow's rooms need. Choose another branch."
)
GONE = Template("The branch $branch is not in $folder now. Choose another.")


def look(
    board_url: str, flow: str, folder: str, branch: str = ""
) -> tuple[Path, tuple[str, str] | None]:
    """사람이 적은 폴더와 고른 브랜치(없으면 지금 checkout 한 것) → (원본, :func:`bring` 에 줄 ``now``). 폴더의 판정은 보드의
    것이다 — 못 쓰면 `Refused` 와 그 문장."""
    ask = "/api/folder?" + urllib.parse.urlencode({"path": folder})
    found = board(board_url, "GET", ask)
    source, head = Path(found["path"]), found["repo"]
    if head and not head["commit"]:
        raise Refused(f"could not find the current commit of {source}")
    if branch and branch not in (head["branches"] if head else []):
        raise Refused(GONE.substitute(branch=branch, folder=source))
    if head is None:
        return source, None
    branch = branch or head["branch"]
    # `flow` 라는 브랜치가 있으면 git 은 `flow/…` 를 만들지 못한다
    if branch == "flow" or branch.startswith(rooms_prefix(flow)):
        raise Refused(TAKEN.substitute(branch=branch))
    return source, (branch, head["commit"])


@contextmanager
def _alone(stop: threading.Event) -> Iterator[None]:
    """:data:`LOCK` 을 잡은 동안 — 기다리다가도 ``stop`` 이 켜지면 그만둔다."""
    while not LOCK.acquire(timeout=repo.LOOK_S):
        if stop.is_set():
            raise OSError("it was stopped")
    try:
        yield
    finally:
        LOCK.release()


def place(flow_dir: Path, source: Path) -> Path:
    """원본 ``source`` 의 사본의 자리 — 이름이 같은 폴더들은 경로의 해시로 갈린다. 이름은 파일 이름의 길이 상한 때문에 자른다."""
    key = hashlib.sha256(os.fsencode(source)).hexdigest()[:8]
    return flow_dir / REPOS / f"{source.name[:40]}-{key}"


def bring(
    flow_dir: Path, source: Path, now: tuple[str, str] | None, stop: threading.Event
) -> tuple[Path, str, str]:
    """원본의 지금 모습을 사본에 가져온다 → (사본, 브랜치, 커밋). 못 하거나 ``stop`` 이 켜지면 ``OSError`` 와 까닭.

    ``now`` 는 :func:`look` 이 준 것 — 원본이 git 저장소면 (가져올 브랜치, checkout 한 커밋), 브랜치 없이 커밋을 checkout 했으면
    브랜치는 "". 저장소가 아니면 None."""
    with _alone(stop):
        return _bring(place(flow_dir, source), source, now, stop)


def _bring(
    copy: Path, source: Path, now: tuple[str, str] | None, stop: threading.Event
) -> tuple[Path, str, str]:
    part = copy.with_name(copy.name + PART)
    osdep.remove_tree(part)  # 인스턴스가 갑자기 죽었으면 남아 있다
    new = not copy.is_dir()
    at = part if new else copy
    at.parent.mkdir(exist_ok=True)
    try:
        if now:
            start = _fetch(at, source, *now, new, stop)
        else:
            start = _files(at, source, new, stop)
        if new:
            osdep.replace(part, copy)
    finally:
        osdep.remove_tree(part)
    return copy, *start


def _fetch(
    at: Path, source: Path, branch: str, commit: str, new: bool, stop: threading.Event
) -> tuple[str, str]:
    """git 저장소인 원본의 ``branch``(없으면 checkout 한 커밋)를 ``at`` 의 같은 이름의 브랜치로. clone 은 사람의 git 설정으로 돈다 — `safe.directory`
    로 허락해 둔 저장소가 열려야 한다."""
    if new:
        # 첫 번은 clone — 같은 디스크면 파일을 잇기만 해서 `fetch` 보다 빠르다
        how = ("-q", "--no-checkout", "--template=", "--origin", "origin")
        how += ("--branch", branch) if branch else ()
        repo.call(
            *("clone", *how, str(source), str(at)),
            cwd=at.parent,
            seconds=COPY_S,
            env=FILES,
            stop=stop,
        )
        repo.run(at, "remote", "remove", "origin")
    what = f"+{repo.HEADS}{branch}:{repo.HEADS}{branch}" if branch else "HEAD"
    how = ("-q", "--force", "--update-head-ok")
    repo.run(at, "fetch", *how, str(source), what, seconds=COPY_S, stop=stop)
    return branch, repo.commit_of(at, branch) if branch else commit


def _files(at: Path, source: Path, new: bool, stop: threading.Event) -> tuple[str, str]:
    """git 저장소가 아닌 원본의 파일 전부를 ``at`` 의 커밋 하나로. 앞 커밋과 같으면 그 커밋 그대로다."""
    if new:
        init = ("init", "-q", "--template=", "-b", BRANCH, str(at))
        repo.call(*init, cwd=at.parent, env=OURS)
    # `git add` 는 안쪽에 든 다른 저장소의 파일을 빠뜨린다 — 목록을 준다
    names = [p.relative_to(source).as_posix() for p in _walk(source, stop)]
    given = b"".join(os.fsencode(name) + b"\0" for name in names)
    with tempfile.TemporaryDirectory() as tmp:
        how = {"env": {**OURS, "GIT_INDEX_FILE": str(Path(tmp) / "index")}}
        add = (f"--work-tree={source}", "update-index", "--add", "-z", "--stdin")
        repo.run(at, *add, seconds=COPY_S, given=given, stop=stop, **how)
        tree = repo.run(at, "write-tree", seconds=COPY_S, stop=stop, **how).strip()
    old = repo.commit_of(at, BRANCH)
    if old and repo.run(at, "rev-parse", f"{old}^{{tree}}").strip() == tree:
        return BRANCH, old
    parent = ("-p", old) if old else ()
    commit = ("commit-tree", tree, *parent, "-m", f"Files of {source}")
    made = repo.run(at, *commit, env=OURS).strip()
    repo.run(at, "update-ref", repo.HEADS + BRANCH, made, env=OURS)
    return BRANCH, made


def _walk(folder: Path, stop: threading.Event, top: bool = True) -> Iterator[Path]:
    """git 에 넣을 것 — 파일과 링크(따라가지 않는다). 맨 위의 대화(`.agent-cli`)와 안쪽 저장소의 `.git` 은 뺀다."""
    if stop.is_set():
        raise OSError("it was stopped")
    with os.scandir(folder) as entries:
        for e in entries:
            path = Path(e.path)
            if e.name == ".git" or (top and e.name == ".agent-cli"):
                continue
            if osdep.is_link(path) or e.is_file(follow_symlinks=False):
                yield path
            elif e.is_dir(follow_symlinks=False):
                yield from _walk(path, stop, False)
