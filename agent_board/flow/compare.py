"""compare — 두 폴더의 차이: 일을 시작한 글의 폴더(지금의 모습) 대비 방의 폴더. 부수효과가 없다(엔진과 인스턴스가 함께 쓴다).

- 크기와 수정 시각이 같으면 같은 파일이다 — 읽지 않는다(보드의 복사는 수정 시각을 그대로 옮긴다). 다르면 내용으로 본다.
- 링크는 따라가지 않고 가리키는 글을 비교한다.
- 파일의 내용은 :func:`changes` 가 준 목록의 것만 연다 — 부르는 쪽이 적은 경로는 목록에서 찾기만 한다(:func:`find`). 그래서
  폴더 밖(`..`·절대 경로·링크 너머)으로 나갈 길이 없다.
"""

from __future__ import annotations

import difflib
import filecmp
import os
import posixpath
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from agent_board import osdep

# 보드와 하니스가 방에 놓은 것 — 맨 위에서만 뺀다
OURS = frozenset({".agent-cli", "STEP.md", "tmp"})
# 도구가 만드는 폴더 — 어느 깊이에서든 한 줄로 접어 바뀐 파일의 수만 센다
FOLDED = frozenset(
    {
        ".git",
        "__pycache__",
        ".pytest_cache",
        "node_modules",
        ".venv",
        ".mypy_cache",
        ".ruff_cache",
    }
)
MAX_BYTES = 2 * 1024 * 1024  # 이보다 큰 글자 파일은 줄을 비교하지 않는다
MAX_LINES = 500  # 한 번에 보이는 줄 — 목록도, 파일 하나의 차이도


class Unshown(Exception):
    """줄로 보일 수 없는 파일 — 글은 그 까닭 한 마디."""


@dataclass(frozen=True)
class Item:
    """폴더 안의 파일 하나. ``link`` 는 링크가 가리키는 글(링크가 아니면 None), ``folded`` 는 그것을 접은 폴더."""

    path: Path
    size: int
    mtime_ns: int
    link: str | None
    folded: str

    def lines(self) -> list[str]:
        """줄들(줄바꿈을 단 채로) — 링크는 한 줄이다."""
        if self.link is not None:
            return [f"link to {legible(self.link)}\n"]
        if self.size > MAX_BYTES:
            raise Unshown("too large to compare")
        try:
            text = self.path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            raise Unshown("binary") from None
        except OSError:
            raise Unshown("unreadable") from None
        *whole, last = text.split("\n")
        return [*(f"{x}\n" for x in whole), *([last] if last else [])]


@dataclass(frozen=True)
class Change:
    """바뀐 것 하나 — 파일이거나, 접힌 폴더(``files`` 는 그 안의 바뀐 파일의 수, 파일이면 0)."""

    path: str
    kind: str  # added · modified · deleted, 접힌 폴더는 changed
    old: Item | None = None
    new: Item | None = None
    files: int = 0

    def _both(self) -> tuple[list[str], list[str]]:
        old, new = (i.lines() if i else [] for i in (self.old, self.new))
        return old, new

    def size(self) -> str:
        """목록에서 이름 옆의 말 — `+12 −3`, `binary`…, 접힌 폴더면 `(38 files)`."""
        if self.files:
            return f"({n_files(self.files)})"
        try:
            pair = self._both()
        except Unshown as e:
            return str(e)
        plus = minus = 0
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, *pair).get_opcodes():
            if tag != "equal":
                minus, plus = minus + i2 - i1, plus + j2 - j1
        return f"+{plus} −{minus}"

    def diff(self) -> list[str]:
        """파일 하나의 차이(unified diff, 파일 이름의 두 줄은 뺀다) — 줄로 보일 수 없으면 그 까닭 한 줄."""
        try:
            pair = self._both()
        except Unshown as e:
            return [f"({e})"]
        out = []
        for line in islice(difflib.unified_diff(*pair), 2, None):
            out.append(line.removesuffix("\n"))
            if not line.endswith("\n"):
                out.append("\\ No newline at end of file")
        return out or ["(empty file)"]


def legible(name: str) -> str:
    """UTF-8 이 아닌 이름(Linux — 옛 인코딩의 파일)도 적을 수 있게 — 못 읽는 글자는 `?` 로."""
    return name.encode("utf-8", "replace").decode("utf-8")


def n_files(files: int) -> str:
    return f"{files:,} file{'' if files == 1 else 's'}"


def walk(root: Path, rel: str = "", folded: str = "") -> Iterator[tuple[str, Item]]:
    """``root`` 아래의 파일과 링크 — (`/` 로 이은 경로, 그 파일). 걷는 사이에 없어진 것은 지나간다."""
    try:
        entries = list(os.scandir(root / rel))
    except FileNotFoundError:
        if not rel:
            raise
        return
    for e in entries:
        if not rel and e.name in OURS:
            continue
        name = f"{rel}/{e.name}" if rel else e.name
        path = Path(e.path)
        try:
            link = osdep.read_link(path) if osdep.is_link(path) else None
            if link is None and e.is_dir(follow_symlinks=False):
                fold = folded or (name if e.name in FOLDED else "")
                yield from walk(root, name, fold)
            elif link is not None or e.is_file(follow_symlinks=False):
                st = e.stat(follow_symlinks=False)
                yield name, Item(path, st.st_size, st.st_mtime_ns, link, folded)
        except FileNotFoundError:
            continue


def same(old: Item, new: Item) -> bool:
    if old.link is not None or new.link is not None:
        return old.link == new.link
    if old.size != new.size:
        return False
    if old.mtime_ns == new.mtime_ns:
        return True
    if new.folded:  # 접힌 폴더 안의 것은 내용을 읽지 않는다
        return False
    try:
        return filecmp.cmp(old.path, new.path, shallow=False)
    except OSError:
        return False


def changes(before: Path, after: Path) -> list[Change]:
    """``before`` 대비 ``after`` 에서 바뀐 것들, 경로의 순서로."""
    olds, news = dict(walk(before)), dict(walk(after))
    out, folds = [], Counter()
    for path in olds.keys() | news.keys():
        old, new = olds.get(path), news.get(path)
        if old and new and same(old, new):
            continue
        folded = (new or old).folded
        if folded:
            folds[folded] += 1
        else:
            kind = "modified" if old and new else "added" if new else "deleted"
            out.append(Change(legible(path), kind, old, new))
    out += [
        Change(f"{legible(path)}/", "changed", files=n) for path, n in folds.items()
    ]
    return sorted(out, key=lambda c: c.path)


def find(found: list[Change], path: str) -> Change | None:
    """부르는 쪽이 적은 경로의 바뀐 파일 — 목록에 없으면(접힌 폴더도) None."""
    path = posixpath.normpath(path)
    return next((c for c in found if c.path == path and not c.files), None)


def capped(rows: list) -> tuple[list, str]:
    """한 번에 보일 만큼과, 남은 것이 있으면 그 수를 말하는 줄."""
    left = len(rows) - MAX_LINES
    return rows[:MAX_LINES], f"… {left:,} more lines" if left > 0 else ""


def against(title: str) -> str:
    """목록의 첫 줄 — 무엇과 비교했는가."""
    return f'Compared with the post "{title}" as it is now.'
