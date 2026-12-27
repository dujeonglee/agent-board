"""저장소를 함께 쓰는 과제(v1.75.0) 앞의 고정 시험 — 빈 방에서 시작한 건과 글에서 시작한 건의 `STEP.md`, 새 일의 폼.

값은 v1.72.0 의 것을 그대로 적은 것이다. 저장소 건이 생겨도 두 건의 방이 읽는 글은 한 글자도 바뀌지 않는다."""

from __future__ import annotations

import pytest
from test_flow_files import bench, start  # noqa: F401

from agent_board.flow import serve

HEAD = "## Where files live\n\n"
SHARED = (
    "- {shared} is the flow's shared folder (also in `$FLOW_SHARED`). Every step and every task of this flow uses it,\n"
    "  and it stays when a task closes. Put there what another step, or a later task, should find; read what they left.\n"
)
EMPTY = (
    f"{HEAD}- This room's folder is yours alone, and it is removed when the task closes.\n{SHARED}"
    "- Other than that, only what you send with `flow send` passes between steps.\n"
)
COPIED = (
    f"{HEAD}- This room's folder holds a copy of the task's files, and it is yours alone. Work on the files here.\n"
    "- `flow diff` lists what this folder changes from the files the task started with."
)
OTHERS = (
    " `flow diff <model>` lists another model's changes, once every model has sent."
)
PASSES = {
    "read/A": "- Changes you make here stay here: other than the shared folder, only what you send with "
    "`flow send` passes on.\n",
    "design/B": "- The step after this one starts from a copy of the folder of the result that is chosen.\n",
    "build/A": "- When you send the task forward, the step that gets it starts from a copy of this folder as you "
    "leave it; a step you send it back to keeps its own folder.\n",
}


def files_live(bench, who: str, n: int) -> str:  # noqa: F811
    """그 방의 `STEP.md` 에서 "Where files live" 절 — 뒤에 오는 절은 여럿인 단계의 것 하나뿐이다."""
    text = bench.as_(who, n, "step-text")
    here = text[text.index(HEAD) :]
    section, _, rest = here.partition("\n## ")
    assert rest.startswith("Other models do this step too") or not rest
    return section.rstrip("\n") + "\n"


@pytest.mark.parametrize("who", list(PASSES))
def test_what_a_room_reads_about_its_files(bench, who: str) -> None:  # noqa: F811
    shared = bench.dir / "shared"
    assert files_live(bench, who, bench.new()) == EMPTY.format(shared=shared)
    others = OTHERS if who == "design/B" else ""
    copied = f"{COPIED}{others}\n{SHARED}{PASSES[who]}".format(shared=shared)
    assert files_live(bench, who, start(bench)) == copied


def form() -> str:
    """새 일의 폼에서 폴더의 칸부터 고른 것의 줄까지."""
    empty = {"steps": [], "done": [], "running": True, "open": 0, "need_you": 0}
    page = serve.flow_page(
        {**empty, "name": "t", "sentence": "x", "shared": "/s"}, "/f/t"
    )
    return page[page.index("<input type='text' id='from-path'") :].partition(
        "<span id='from-size'"
    )[0]


def test_the_form_asks_for_the_folder_and_how_a_repository_is_used() -> None:
    assert form() == (
        "<input type='text' id='from-path' name='path' aria-label='Folder path' placeholder='/Users/you/project' "
        "style='flex:1 1 240px;min-width:0' hidden></div>"
        "<div id='from-how' data-flow='t' style='margin-top:6px' hidden>"
        "<label><input type='radio' name='how' value='copy' checked> Copy it for every room</label> "
        "<label><input type='radio' name='how' value='share'> Rooms share it — each on its own branch</label></div>"
        "<div style='margin-top:6px'>"
    )
