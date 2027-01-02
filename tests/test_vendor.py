"""남이 만든 파일(`static/vendor/`, v1.87.0) — 표에 적은 그대로이고, wheel 에 들어간다."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "agent_board" / "static" / "vendor"


def test_the_files_are_the_ones_in_the_table() -> None:
    table = (VENDOR / "README.md").read_text(encoding="utf-8")
    want = dict(
        re.findall(r"^\| `([^`]+)` .*`([0-9a-f]{64})` \|$", table, re.MULTILINE)
    )
    found = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in VENDOR.glob("*.js")
    }
    assert found == want and len(found) == 3


def test_the_wheel_carries_them(tmp_path) -> None:
    cmd = [sys.executable, "-m", "pip", "wheel", str(ROOT), "--no-deps", "-q", "-w"]
    subprocess.run([*cmd, str(tmp_path)], check=True, capture_output=True)
    (wheel,) = tmp_path.glob("agent_board-*.whl")
    names = set(zipfile.ZipFile(wheel).namelist())
    files = {p.relative_to(ROOT).as_posix() for p in VENDOR.iterdir()}
    assert len(files) == 7 and files <= names
