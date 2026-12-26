"""두 폴더의 차이(`flow/compare.py`, v1.68.0) — 임시 폴더로만."""

from __future__ import annotations

import dataclasses
import os
import shutil
from pathlib import Path

import pytest

from agent_board.flow import compare
from agent_board.flow.compare import MAX_LINES, capped, changes, find

FILES = {
    "main.py": "one\ntwo\nthree\n",
    "docs/a.md": "read me\n",
    "src/tmp/x.txt": "x\n",
    "src/__pycache__/a.pyc": "1",
    "src/__pycache__/b.pyc": "1",
    ".git/objects/aa": "blob",
    "STEP.md": "the user's own",
    "tmp/n": "n",
    ".agent-cli/talk": "secret",
}


def write(root: Path, files: dict[str, str | bytes]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())


@pytest.fixture
def two(tmp_path: Path) -> tuple[Path, Path]:
    """시작한 폴더와 그 복사본(수정 시각까지 같다 — 보드의 복사처럼)."""
    write(tmp_path / "a", FILES)
    shutil.copytree(tmp_path / "a", tmp_path / "b", symlinks=True)
    return tmp_path / "a", tmp_path / "b"


def said(two) -> list[str]:
    return [f"{c.kind} {c.path} {c.size()}" for c in changes(*two)]


def test_a_copy_has_no_changes_and_reads_nothing(two, monkeypatch) -> None:
    def never(*_a, **_k):
        raise AssertionError("a file was read")

    monkeypatch.setattr(compare.filecmp, "cmp", never)
    monkeypatch.setattr(Path, "read_bytes", never)
    assert changes(*two) == []


def test_added_modified_and_deleted_with_their_lines(two) -> None:
    a, b = two
    write(b, {"main.py": "one\n2\nthree\nfour\n", "new/한글.txt": "하나\n둘"})
    (b / "docs" / "a.md").unlink()
    assert said(two) == [
        "deleted docs/a.md +0 −1",
        "modified main.py +2 −1",
        "added new/한글.txt +2 −0",
    ]
    found = changes(a, b)
    assert find(found, "./main.py").diff() == [
        "@@ -1,3 +1,4 @@",
        " one",
        "-two",
        "+2",
        " three",
        "+four",
    ]
    assert find(found, "docs/a.md").diff() == ["@@ -1 +0,0 @@", "-read me"]
    assert find(found, "new/한글.txt").diff() == [
        "@@ -0,0 +1,2 @@",
        "+하나",
        "+둘",
        "\\ No newline at end of file",
    ]


def test_the_same_size_or_a_new_time_alone_is_settled_by_the_content(two) -> None:
    a, b = two
    os.utime(b / "main.py", ns=(1, 1))
    assert changes(a, b) == []
    write(b, {"main.py": "one\ntwo\nTHREE\n"})
    os.utime(b / "main.py", ns=(2, 2))
    assert said(two) == ["modified main.py +1 −1"]


def test_what_the_board_put_in_the_room_is_left_out_only_at_the_top(two) -> None:
    ours = {"STEP.md": "engine", "tmp/note.md": "n", ".agent-cli/talk": "other"}
    write(two[1], {**ours, "src/tmp/x.txt": "y\n", "src/STEP.md": "s\n"})
    assert said(two) == ["added src/STEP.md +1 −0", "modified src/tmp/x.txt +1 −1"]


def test_folders_that_tools_make_are_one_line_and_are_not_read(two, monkeypatch):
    a, b = two
    monkeypatch.setattr(
        compare.filecmp, "cmp", lambda *_a, **_k: pytest.fail("a file was read")
    )
    os.utime(b / "src" / "__pycache__" / "a.pyc", ns=(1, 1))
    (b / "src" / "__pycache__" / "b.pyc").unlink()
    write(b, {"node_modules/x/node_modules/y/i.js": "1"})
    assert said(two) == [
        "changed node_modules/ (1 file)",
        "changed src/__pycache__/ (2 files)",
    ]
    found = changes(a, b)
    for path in ("src/__pycache__/", "src/__pycache__", "src/__pycache__/a.pyc"):
        assert find(found, path) is None


def test_a_file_named_like_such_a_folder_is_a_file(two) -> None:
    write(two[1], {"sub/.git": "gitdir: /elsewhere\n"})  # git worktree
    assert said(two) == ["added sub/.git +1 −0"]


def test_links_are_compared_by_where_they_point(two, tmp_path) -> None:
    a, b = two
    write(tmp_path / "out", {"d/secret": "secret"})
    for root in two:
        (root / "same").symlink_to(tmp_path / "out" / "d")
        (root / "moved").symlink_to("main.py")
    (b / "moved").unlink()
    (b / "moved").symlink_to("nowhere")
    (b / "folder").symlink_to(tmp_path / "out" / "d")
    (b / "main.py").unlink()
    (b / "main.py").symlink_to("docs/a.md")
    out = tmp_path / "out" / "d"
    found = changes(a, b)
    assert [c.path for c in found] == ["folder", "main.py", "moved"]
    assert find(found, "folder").diff() == ["@@ -0,0 +1 @@", f"+link to {out}"]
    assert find(found, "moved").diff()[1:] == ["-link to main.py", "+link to nowhere"]
    assert find(found, "main.py").diff()[-1] == "+link to docs/a.md"


def test_a_file_that_became_a_folder(two) -> None:
    (two[1] / "main.py").unlink()
    write(two[1], {"main.py/x": "x\n"})
    assert said(two) == ["deleted main.py +0 −3", "added main.py/x +1 −0"]


def test_files_without_lines_say_why(two, monkeypatch) -> None:
    a, b = two
    monkeypatch.setattr(compare, "MAX_BYTES", 20)
    write(b, {"bin": b"\xff\x00", "big": "x\n" * 11, "fits": "x\n" * 10, "none": ""})
    assert said(two) == [
        "added big too large to compare",
        "added bin binary",
        "added fits +10 −0",
        "added none +0 −0",
    ]
    found = changes(a, b)
    said_ = [find(found, p).diff() for p in ("big", "bin", "none")]
    assert said_ == [["(too large to compare)"], ["(binary)"], ["(empty file)"]]


def test_only_the_last_newline_changed(two) -> None:
    write(two[1], {"docs/a.md": "read me"})
    (change,) = changes(*two)
    assert change.diff() == [
        "@@ -1 +1 @@",
        "-read me",
        "+read me",
        "\\ No newline at end of file",
    ]


def test_nothing_outside_the_list_is_found(two, tmp_path) -> None:
    a, b = two
    write(tmp_path, {"secret": "s"})
    write(b, {"main.py": "changed\n"})
    (b / "out").symlink_to(tmp_path)
    found = changes(a, b)
    outside = ("../secret", str(tmp_path / "secret"), "out/secret", "src/../../secret")
    for path in (*outside, "docs/a.md", "nope", "", "."):
        assert find(found, path) is None
    assert find(found, "docs/../main.py").path == "main.py"


def test_the_cap_says_how_much_is_left() -> None:
    assert capped(["x"] * MAX_LINES) == (["x"] * MAX_LINES, "")
    rows, left = capped(["x"] * (MAX_LINES + 1204))
    assert len(rows) == MAX_LINES and left == "… 1,204 more lines"


def test_a_missing_folder_is_an_error(two, tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        changes(tmp_path / "gone", two[1])


def test_a_name_that_is_not_utf8_can_still_be_written(two, monkeypatch) -> None:
    """macOS 는 그런 이름의 파일을 만들지 못한다 — 걷기가 준 것으로 본다."""
    a, b = two
    write(b, {"main.py": "new\n", "x/__pycache__/a": "1"})
    real, bad = (
        {root: list(compare.walk(root)) for root in two},
        b"\xc7\xd1".decode("utf-8", "surrogateescape"),
    )

    def walk(root: Path):
        for path, item in real[root]:
            if root == b and path == "main.py":
                yield f"{bad}.py", item
            elif item.folded == "x/__pycache__":
                yield path, dataclasses.replace(item, folded=bad)
            else:
                yield path, item

    monkeypatch.setattr(compare, "walk", walk)
    assert said(two) == [
        "added ??.py +1 −0",
        "changed ??/ (1 file)",
        "deleted main.py +0 −3",
    ]
    assert find(changes(a, b), "??.py").diff() == ["@@ -0,0 +1 @@", "+new"]
    item = compare.Item(b, 0, 0, bad, "")
    assert item.lines() == ["link to ??\n"]
