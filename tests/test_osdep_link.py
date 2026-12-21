"""osdep 의 링크 이름들이 실제로 하는 일 (Windows 4단계 v1.61.7 — 결정 ④: 링크는 링크로, 못 만들면 그 항목 실패).

두 OS 에서 같은 시험(심볼릭 링크를 만들 수 있어야 한다 — Windows 는 개발자 모드·관리자)과, Windows 에서만 도는 시험
(정션, 권한 없음). `read_link` 는 만들 때 적은 글자를 돌려준다(Windows 의 ``os.readlink`` 는 절대 대상에 ``\\\\?\\`` 를
붙인다), `copy_link` 는 폴더 링크를 폴더 링크로 만든다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

from agent_board import osdep

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows 의 것")


@pytest.fixture
def place(tmp_path):
    """밖(out)의 파일·폴더와, 그것들을 가리키는 링크가 든 src."""
    out = tmp_path / "out"
    (out / "d").mkdir(parents=True)
    (out / "d" / "inner.txt").write_text("inner", encoding="utf-8", newline="\n")
    (out / "f.txt").write_text("outside", encoding="utf-8", newline="\n")
    src = tmp_path / "src"
    (src / "shared").mkdir(parents=True)
    (src / "shared" / "x").write_text("shared x", encoding="utf-8", newline="\n")
    os.symlink(out / "d", src / "to_dir", target_is_directory=True)
    os.symlink(out / "f.txt", src / "to_file")
    os.symlink(tmp_path / "nope", src / "broken")
    os.symlink(os.path.join("shared", "x"), src / "rel")
    return tmp_path, src


def test_is_link_sees_links_and_not_their_targets(place):
    _, src = place
    for name in ("to_dir", "to_file", "broken", "rel"):
        assert osdep.is_link(src / name), name
    assert not osdep.is_link(src / "shared")
    assert not osdep.is_link(src / "shared" / "x")
    assert not osdep.is_link(src / "missing")


def test_read_link_is_the_text_written(place):
    tmp_path, src = place
    assert osdep.read_link(src / "to_dir") == str(tmp_path / "out" / "d")
    assert osdep.read_link(src / "broken") == str(tmp_path / "nope")
    assert osdep.read_link(src / "rel") == os.path.join("shared", "x")


def test_copy_link_keeps_the_text_and_the_kind(place, tmp_path):
    _, src = place
    dst = tmp_path / "dst"
    dst.mkdir()
    for name in ("to_dir", "to_file", "broken", "rel"):
        osdep.copy_link(src / name, dst / name)
        assert osdep.is_link(dst / name)
        assert osdep.read_link(dst / name) == osdep.read_link(src / name)
    assert [p.name for p in (dst / "to_dir").iterdir()] == [
        "inner.txt"
    ]  # 폴더 링크로 열린다
    assert (dst / "to_file").read_text(encoding="utf-8") == "outside"
    assert not (dst / "broken").exists()


def test_copy_tree_makes_inner_links_as_links_and_does_not_follow_them(place, tmp_path):
    _, src = place
    dst = tmp_path / "dst"
    osdep.copy_tree(src, dst, ignore=None, copy_function=shutil.copy2)
    assert (dst / "shared" / "x").read_text(encoding="utf-8") == "shared x"
    for name in ("to_dir", "to_file", "broken", "rel"):
        assert osdep.is_link(dst / name), name
        assert osdep.read_link(dst / name) == osdep.read_link(src / name)
    assert (dst / "rel").read_text(
        encoding="utf-8"
    ) == "shared x"  # 새 자리 안에서 풀린다


@windows_only
def test_a_junction_is_a_link_and_is_copied_as_a_folder_link(tmp_path):
    target = tmp_path / "real"
    target.mkdir()
    (target / "a.txt").write_text("a", encoding="utf-8", newline="\n")
    junction = tmp_path / "j"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(target)],
        check=True,
        capture_output=True,
    )
    assert osdep.is_link(junction)
    assert osdep.read_link(junction) == str(target)
    copied = tmp_path / "copied"
    osdep.copy_link(junction, copied)
    assert copied.is_symlink() and osdep.read_link(copied) == str(target)
    assert [p.name for p in copied.iterdir()] == ["a.txt"]


@windows_only
def test_without_the_privilege_the_link_fails_with_one_sentence(
    place, tmp_path, monkeypatch
):
    _, src = place

    def refused(*args, **kwargs):
        raise OSError(
            None, "A required privilege is not held by the client", None, 1314
        )

    monkeypatch.setattr(os, "symlink", refused)
    with pytest.raises(PermissionError) as got:
        osdep.copy_link(src / "to_file", tmp_path / "copy")
    assert "Developer Mode or administrator rights" in str(got.value)
    assert str(src / "to_file") in str(got.value)
