"""osdep 의 폴더 지우기·바꿔 넣기·듣는 소켓이 실제로 하는 일 (Windows 4단계 v1.61.6) — 두 OS 에서 같은 시험이 돈다.

- `remove_tree`: 읽기 전용 파일이 든 트리도, 다른 프로세스가 잠시 쥔 파일·작업 폴더(cwd)가 든 트리도 지운다(Windows 는
  쥔 동안 지우지 못해 기다렸다 다시 한다 — 방을 멈춘 직후 venv 런처가 작업 폴더를 cwd 로 쥐고 있는 찰나). 없는 경로는
  아무 일 없다.
- `replace`: 있는 파일을 덮고, 폴더를 새 이름으로 옮긴다.
- `prepare_listener`: 다른 소켓이 듣고 있는 포트에는 바인드되지 않는다 — 빈 포트 고르기가 쓰는 중인 포트를 고르지
  않는다(Windows 의 ``SO_REUSEADDR`` 는 바인드를 허락했다).
"""

from __future__ import annotations

import socket
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from agent_board import osdep

HOLD = "import sys, time\nf = open(sys.argv[1], 'rb')\nprint('held', flush=True)\ntime.sleep(float(sys.argv[2]))\n"
IN_CWD = "import time\nprint('held', flush=True)\ntime.sleep(0.8)\n"


def _tree(root: Path) -> Path:
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "b" / "f.txt").write_text("x", encoding="utf-8", newline="\n")
    ro = root / "a" / "ro.txt"
    ro.write_text("read only", encoding="utf-8", newline="\n")
    ro.chmod(stat.S_IREAD)
    return root


def _held(argv: list[str], cwd: Path | None = None) -> subprocess.Popen:
    proc = subprocess.Popen(
        argv, cwd=cwd, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL
    )
    assert proc.stdout.readline().strip() == b"held"
    return proc


def test_remove_tree_removes_a_tree_with_a_read_only_file(tmp_path):
    root = _tree(tmp_path / "ws")
    osdep.remove_tree(root)
    assert not root.exists()


def test_remove_tree_of_a_missing_path_does_nothing(tmp_path):
    osdep.remove_tree(tmp_path / "nowhere")
    assert not (tmp_path / "nowhere").exists()


def test_remove_tree_waits_out_a_file_held_for_a_moment(tmp_path):
    root = _tree(tmp_path / "ws")
    proc = _held([sys.executable, "-c", HOLD, str(root / "a" / "b" / "f.txt"), "0.8"])
    try:
        osdep.remove_tree(root)
        assert not root.exists()
    finally:
        proc.wait(timeout=10)


def test_remove_tree_waits_out_a_process_whose_cwd_is_inside(tmp_path):
    root = _tree(tmp_path / "ws")
    proc = _held([sys.executable, "-c", IN_CWD], cwd=root / "a")
    try:
        osdep.remove_tree(root)
        assert not root.exists()
    finally:
        proc.wait(timeout=10)


def test_replace_overwrites_a_file_and_moves_a_folder(tmp_path):
    src, dst = tmp_path / "x.part", tmp_path / "x.json"
    dst.write_text("old", encoding="utf-8", newline="\n")
    src.write_text("new", encoding="utf-8", newline="\n")
    osdep.replace(src, dst)
    assert dst.read_text(encoding="utf-8") == "new" and not src.exists()
    folder = tmp_path / "flow"
    (folder / "sub").mkdir(parents=True)
    osdep.replace(folder, tmp_path / "trash-flow")
    assert (tmp_path / "trash-flow" / "sub").is_dir() and not folder.exists()


@pytest.mark.parametrize("other_reuses", [False, True])
def test_a_port_someone_listens_on_is_not_bindable(other_reuses):
    other = socket.socket()
    try:
        if other_reuses:
            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        probe = socket.socket()
        try:
            osdep.prepare_listener(probe)
            with pytest.raises(OSError):
                probe.bind(("127.0.0.1", port))
        finally:
            probe.close()
    finally:
        other.close()


def test_a_freed_port_is_bindable_again():
    first = socket.socket()
    osdep.prepare_listener(first)
    first.bind(("127.0.0.1", 0))
    first.listen()
    port = first.getsockname()[1]
    first.close()
    again = socket.socket()
    try:
        osdep.prepare_listener(again)
        again.bind(("127.0.0.1", port))
    finally:
        again.close()
