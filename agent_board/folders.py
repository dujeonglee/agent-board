"""folders — 흐름의 일이 시작할 이 컴퓨터의 폴더와 브랜치의 판정(v1.82.0). 사람의 새 일, 목표를 저장하는 길(Create·Modify 의 Save),
목표의 다음 일이 모두 이것을 쓴다. 못 쓰면 ``ValueError`` 와 사람이 읽는 한 문장이다.

폴더(:func:`look`)는 보드의 자료 자리를 아는 보드만 볼 수 있어, 흐름 인스턴스는 `GET /api/folder` 로 묻는다. 브랜치(:func:`start`)는 그
답으로 정한다."""

from __future__ import annotations

from pathlib import Path
from string import Template

from agent_board import repo
from agent_board.clone import folder_at
from agent_board.config import Config
from agent_board.flow.definition import GOAL
from agent_board.flow.rounds import rooms_prefix

NO_COMMIT = "The board could not find that repository's current commit. It may have no commits yet."
# 방의 이름이면 가져오기가 사본에 있는 그 방의 커밋을 덮어쓴다
TAKEN = Template(
    "The branch $branch is a name this flow's rooms need. Choose another branch."
)
GONE = Template("The branch $branch is not in $folder now. Choose another.")


def look(config: Config, text: str) -> dict:
    """사람이 적은 폴더 → ``{path, repo}``. ``repo`` 는 git 저장소면 ``{branch, commit, branches}``(지금 checkout 한 브랜치 — 없으면
    "" — 와 그 커밋, 로컬 브랜치의 이름들), 아니면 None."""
    folder = folder_at(text, [config.data_dir, config.workspaces_root])
    if not (folder / ".git").is_dir():
        return {"path": str(folder), "repo": None}
    head = repo.head(folder)
    if head is None:
        raise ValueError(NO_COMMIT)
    here = {"branch": head[0], "commit": head[1], "branches": repo.branches(folder)}
    return {"path": str(folder), "repo": here}


def start(flow: str, found: dict, branch: str) -> tuple[Path, tuple[str, str] | None]:
    """:func:`look` 의 답과 고른 브랜치(없으면 지금 checkout 한 것) → (원본, `copies.bring` 에 줄 ``now``)."""
    source, head = Path(found["path"]), found["repo"]
    if branch and branch not in (head["branches"] if head else []):
        raise ValueError(GONE.substitute(branch=branch, folder=source))
    if head is None:
        return source, None
    branch = branch or head["branch"]
    # `flow` 라는 브랜치가 있으면 git 은 `flow/…` 를 만들지 못한다
    if branch == "flow" or branch.startswith(rooms_prefix(flow)):
        raise ValueError(TAKEN.substitute(branch=branch))
    return source, (branch, head["commit"])


def goal_problem(config: Config, flow: dict) -> str | None:
    """정의(`definition.problem` 을 지난 것)의 목표가 시작할 폴더와 브랜치를 쓸 수 없으면 그 한 문장. 폴더가 비었으면 보지 않는다."""
    goal = flow.get(GOAL, {})
    if not goal.get("folder"):
        return None
    try:
        start(flow["name"], look(config, goal["folder"]), goal.get("branch", ""))
    except ValueError as e:
        return str(e)
    return None
