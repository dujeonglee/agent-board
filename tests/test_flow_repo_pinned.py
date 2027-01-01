"""고정 시험 — 빈 방에서 시작한 건의 `STEP.md`(v1.72.0 의 글 그대로)와 새 일의 폼."""

from __future__ import annotations

import pytest
from test_flow_files import bench  # noqa: F401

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


def files_live(bench, who: str, n: int) -> str:  # noqa: F811
    """그 방의 `STEP.md` 에서 "Where files live" 절 — 뒤에 오는 절은 여럿인 단계의 것 하나뿐이다."""
    text = bench.as_(who, n, "step-text")
    here = text[text.index(HEAD) :]
    section, _, rest = here.partition("\n## ")
    assert rest.startswith("Other models do this step too") or not rest
    return section.rstrip("\n") + "\n"


@pytest.mark.parametrize("who", ["read/A", "design/B", "build/A"])
def test_what_a_room_reads_about_its_files(bench, who: str) -> None:  # noqa: F811
    shared = bench.dir / "shared"
    assert files_live(bench, who, bench.new()) == EMPTY.format(shared=shared)


def form() -> str:
    """새 일의 폼에서 폴더의 칸부터 고른 것의 줄까지."""
    empty = {"steps": [], "done": [], "running": True, "open": 0, "need_you": 0}
    page = serve.flow_page(
        {**empty, "name": "t", "sentence": "x", "shared": "/s"}, "/f/t"
    )
    return page[page.index("<input type='text' id='from-path'") :].partition(
        "<span id='from-line'"
    )[0]


def test_the_form_asks_for_the_folder_and_its_branch() -> None:
    assert form() == (
        "<input type='text' id='from-path' name='path' aria-label='Folder path' placeholder='/Users/you/project' "
        "style='flex:1 1 240px;min-width:0' value=''>"
        "<label hidden>Branch <select id='from-branch' name='branch' disabled><option></option></select></label></div>"
        "<div style='margin-top:6px'>"
    )
