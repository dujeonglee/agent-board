"""Packaging guard: non-.py 리소스가 package-data 에 덮여 있는지.

agent-cli 실측 교훈 이식 — editable install 은 소스 트리를 직접 읽어
리소스 누락을 가리고, pip wheel 설치에서만 터진다 (agent-cli 의
reviewer.md·woff2 누락 사고). 디스크의 모든 non-.py 리소스가
package-data 글롭에 매칭되지 않으면 실패.
"""

from __future__ import annotations

import fnmatch
import subprocess
import sys
import zipfile
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # py3.10
    import tomli as tomllib  # type: ignore[no-redef]

_PKG = Path(__file__).resolve().parent.parent / "agent_board"
_PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def _patterns() -> list[str]:
    data = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))
    return data["tool"]["setuptools"]["package-data"]["agent_board"]


def _covered(rel: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, pat) for pat in patterns)


class TestPackageData:
    def test_all_static_resources_covered(self):
        patterns = _patterns()
        missing = []
        for f in _PKG.rglob("*"):
            if f.is_dir() or f.suffix == ".py" or "__pycache__" in f.parts:
                continue
            rel = str(f.relative_to(_PKG))
            if not _covered(rel, patterns):
                missing.append(rel)
        assert not missing, f"package-data 에 안 덮인 리소스: {missing}"

    def test_recursive_glob(self):
        # "static/*" 비재귀 회귀 방지 — 하위 디렉토리 자원도 커버되어야 함.
        assert _covered("static/fonts/hypothetical.woff2", _patterns())


class TestWheel:
    def test_wheel_carries_the_flow_definitions(self, tmp_path):
        """빌드한 wheel 에 흐름 엔진의 내장 정의(flow.toml, roles/*.md)가 들어 있다."""
        src = _PKG.parent
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                str(src),
                "--no-deps",
                "-q",
                "-w",
                str(tmp_path),
            ],
            check=True,
            capture_output=True,
        )
        (wheel,) = tmp_path.glob("agent_board-*.whl")
        names = set(zipfile.ZipFile(wheel).namelist())
        want = {
            str(p.relative_to(src))
            for p in (_PKG / "flow" / "flows").rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
        }
        assert want and want <= names
        assert "agent_board/flow/flows/code-improve/flow.toml" in want
        # 흐름의 스크립트는 실행 비트를 가진 채 실린다 — init 이 그대로 복사하고 표가 실행 가능한지 본다.
        # `_` 로 시작하는 것(스크립트들이 함께 쓰는 모듈 `_flowlib.py`)은 단계가 아니라 실행 파일이 아니다
        modes = {
            i.filename: i.external_attr >> 16
            for i in zipfile.ZipFile(wheel).infolist()
            if "/scripts/" in i.filename
            and not i.filename.rsplit("/", 1)[1].startswith("_")
        }
        assert modes and all(m & 0o111 for m in modes.values()), modes
