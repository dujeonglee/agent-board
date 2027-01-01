"""흐름이 가진 원본의 git 사본(`flow.copies`, v1.81.0) — 진짜 git 으로."""

from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest
from test_repo import commit, git, made

from agent_board import repo
from agent_board.flow import copies

GO = threading.Event()  # 켜지 않는다


@pytest.fixture
def flow(tmp_path: Path) -> Path:
    (tmp_path / "flow").mkdir()
    return tmp_path / "flow"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """커밋 하나가 있는 저장소 — 경로에 빈칸이 있다."""
    folder = made(tmp_path / "out" / "my cart")
    commit(folder, "a.txt")
    return folder


@pytest.fixture
def notes(tmp_path: Path) -> Path:
    folder = tmp_path / "out" / "my notes"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.txt").write_text("first")
    (folder / "sub" / "한글.txt").write_text("x")
    return folder


def bring(flow: Path, source: Path, stop: threading.Event = GO):
    return copies.bring(flow, source, repo.head(source), stop)


def files(copy: Path, commit: str) -> list[str]:
    out = git(copy, "ls-tree", "-r", "--name-only", "-z", commit)
    return sorted(out.strip("\0").split("\0")) if out else []


def snapshot(folder: Path) -> dict[str, tuple]:
    return {
        str(p.relative_to(folder)): (p.lstat().st_mtime_ns, p.lstat().st_size)
        for p in folder.rglob("*")
    }


def left(flow: Path) -> list[str]:
    return sorted(p.name for p in (flow / "repos").iterdir())


def chosen(monkeypatch, source: Path, branch: str = ""):
    """`look` 의 답 — 보드의 판정 자리에 진짜 저장소를 읽은 것을 준다."""
    now = repo.head(source)
    found = now and {"branch": now[0], "commit": now[1]}
    found = found and {**found, "branches": repo.branches(source)}
    answer = {"path": str(source), "repo": found}
    monkeypatch.setattr(copies, "board", lambda *_: answer)
    return copies.look("", "t", str(source), branch)


# ── git 저장소 ──


def test_what_is_committed_comes_and_nothing_else(flow, project) -> None:
    git(project, "branch", "flow/t-1-build-A")
    (project / "loose.txt").write_text("not committed")
    head, before = git(project, "rev-parse", "HEAD"), snapshot(project)
    copy, branch, start = bring(flow, project)
    assert copy == copies.place(flow, project) and copy.name.startswith("my cart-")
    assert (branch, start) == ("main", head)
    assert files(copy, start) == ["a.txt"]
    assert [p.name for p in copy.iterdir()] == [".git"]
    assert git(copy, "branch", "-a", "--format=%(refname)") == "refs/heads/main"
    assert git(copy, "remote") == ""
    assert snapshot(project) == before and left(flow) == [copy.name]


def test_the_copy_follows_the_repository(flow, project) -> None:
    """원본이 나아가고, 브랜치를 바꾸고, 이력을 다시 쓴다."""
    copy, _branch, first = bring(flow, project)
    later = commit(project, "b.txt")
    assert bring(flow, project) == (copy, "main", later)
    git(project, "commit", "-q", "--amend", "-m", "again")
    again = git(project, "rev-parse", "HEAD")
    assert bring(flow, project) == (copy, "main", again) and again != later
    git(project, "checkout", "-q", "-b", "dev", first)
    assert bring(flow, project) == (copy, "dev", first)


def test_a_repository_on_no_branch(flow, project) -> None:
    bring(flow, project)
    git(project, "checkout", "-q", "--detach")
    later = commit(project, "b.txt")
    copy, branch, start = bring(flow, project)
    assert (branch, start) == ("", later)
    assert files(copy, start) == ["a.txt", "b.txt"]


# ── 그 밖의 폴더 ──


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 의 링크·권한·파이프")
def test_the_files_of_a_folder(flow, notes) -> None:
    (notes / ".gitignore").write_text("*.log\n")
    (notes / "x.log").write_text("ignored")
    (notes / "run.sh").write_text("#!/bin/sh\n")
    (notes / "run.sh").chmod(0o755)
    (notes / "link").symlink_to("/etc")
    (notes / "empty").mkdir()
    for place in (notes / ".agent-cli", notes / "sub" / ".agent-cli"):
        place.mkdir()
        (place / "web.json").write_text("{}")
    commit(made(notes / "inner"), "deep.txt")
    (notes / "module").mkdir()
    (notes / "module" / ".git").write_text("gitdir: ../nowhere\n")
    (notes / "module" / "m.txt").write_text("m")
    os.mkfifo(notes / "pipe")
    before = snapshot(notes)
    copy, branch, start = bring(flow, notes)
    assert branch == "main" and files(copy, start) == [
        *(".gitignore", "a.txt", "inner/deep.txt", "link", "module/m.txt", "run.sh"),
        *("sub/.agent-cli/web.json", "sub/한글.txt", "x.log"),
    ]
    modes = git(copy, "ls-tree", start, "link", "run.sh").splitlines()
    assert [m.split()[0] for m in modes] == ["120000", "100755"]
    who = git(copy, "log", "--format=%an <%ae>, %cn <%ce>: %s")
    mine = "Agent Board <agent-board@localhost>"
    assert who == f"{mine}, {mine}: Files of {notes}"
    assert snapshot(notes) == before and [p.name for p in copy.iterdir()] == [".git"]


def test_a_changed_folder_is_one_more_commit(flow, notes) -> None:
    copy, _branch, first = bring(flow, notes)
    assert bring(flow, notes) == (copy, "main", first)
    (notes / "a.txt").write_text("other")
    shutil.rmtree(notes / "sub")
    start = bring(flow, notes)[2]
    assert git(copy, "rev-parse", f"{start}^") == first
    assert files(copy, start) == ["a.txt"]
    assert git(copy, "show", f"{start}:a.txt") == "other"


def test_an_empty_folder(flow, tmp_path) -> None:
    (tmp_path / "none").mkdir()
    copy, _branch, start = bring(flow, tmp_path / "none")
    assert files(copy, start) == []


def test_a_folder_inside_a_repository(flow, project) -> None:
    """하위 폴더는 그 밖의 폴더와 같다 — 위쪽 저장소의 것이 아니다."""
    (project / "part").mkdir()
    (project / "part" / "new.txt").write_text("not committed")
    copy, branch, start = bring(flow, project / "part")
    assert branch == "main" and files(copy, start) == ["new.txt"]
    assert git(project, "status", "--short") == "?? part/"


def test_the_persons_git_settings_change_nothing(
    flow, notes, tmp_path, monkeypatch
) -> None:
    config = tmp_path / "gitconfig"
    config.write_text(
        "[user]\nname=Me\nemail=me@x\n[init]\ndefaultRefFormat=reftable\n"
        "[core]\nautocrlf=true\n[commit]\ngpgsign=true\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    (notes / "a.txt").write_bytes(b"1\r\n2\r\n")
    copy, _branch, start = bring(flow, notes)
    assert repo.commit_of(copy, "main") == start
    assert repo.run(copy, "cat-file", "-s", f"{start}:a.txt").strip() == "6"
    assert git(copy, "log", "--format=%an") == "Agent Board"
    mine = made(tmp_path / "mine")
    head = commit(mine, "a")
    assert bring(flow, mine)[2] == head


# ── 둘 다 ──


@pytest.mark.parametrize("kind", ["project", "notes"])
def test_what_a_dead_run_left_is_made_anew(flow, kind, request) -> None:
    source = request.getfixturevalue(kind)
    part = flow / "repos" / f"{copies.place(flow, source).name}.part"
    (part / ".git").mkdir(parents=True)
    (part / ".git" / "HEAD").write_text("half")
    copy, _branch, start = bring(flow, source)
    assert "a.txt" in files(copy, start) and left(flow) == [copy.name]


@pytest.mark.skipif(sys.platform == "win32", reason="가짜 git 이 sh 스크립트다")
@pytest.mark.parametrize("kind", ["project", "notes"])
def test_stop_leaves_nothing(flow, kind, request, tmp_path, monkeypatch) -> None:
    """가져오는 git 이 도는 도중에 멈춘다."""
    source = request.getfixturevalue(kind)
    fake, pid = tmp_path / "bin" / "git", tmp_path / "pid"
    fake.parent.mkdir()
    real = shutil.which("git")
    fake.write_text(
        '#!/bin/sh\ncase "$*" in *clone*|*update-index*)\n'
        f'echo $$ > "{pid}"; exec sleep 20;; esac\nexec "{real}" "$@"\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake.parent), prepend=":")
    stop, said = threading.Event(), []

    def work() -> None:
        try:
            bring(flow, source, stop)
        except OSError as e:
            said.append(str(e))

    thread = threading.Thread(target=work)
    thread.start()
    until = time.monotonic() + 10
    while not pid.exists() and time.monotonic() < until:
        time.sleep(0.02)
    stop.set()
    thread.join(timeout=10)
    assert said == ["git was stopped"] and left(flow) == []
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


def test_a_branch_that_is_not_checked_out(flow, project, monkeypatch) -> None:
    first = git(project, "rev-parse", "HEAD")
    git(project, "branch", "feat/x")
    commit(project, "b.txt")
    source, now = chosen(monkeypatch, project, "feat/x")
    copy, branch, start = copies.bring(flow, source, now, GO)
    assert (branch, start) == ("feat/x", first)
    # 고르지 않은 브랜치는 사본에 없다
    assert git(copy, "branch", "--format=%(refname:short)") == "feat/x"
    source, now = chosen(monkeypatch, project)
    assert copies.bring(flow, source, now, GO)[1:] == repo.head(project)


@pytest.mark.parametrize("name", ["flow", "flow/t-2-build-A"])
def test_a_name_of_this_flows_rooms_is_refused(project, monkeypatch, name) -> None:
    git(project, "branch", name)
    said = f"The branch {name} is a name this flow's rooms need. Choose another branch."
    with pytest.raises(copies.Refused) as e:
        chosen(monkeypatch, project, name)
    assert str(e.value) == said
    git(project, "checkout", "-q", name)
    with pytest.raises(copies.Refused, match="is a name this flow's rooms need"):
        chosen(monkeypatch, project)
    assert chosen(monkeypatch, project, "main")[1][0] == "main"


def test_the_rooms_of_another_flow_are_ordinary_names(project, monkeypatch) -> None:
    git(project, "branch", "flow/other-1-build-A")
    now = chosen(monkeypatch, project, "flow/other-1-build-A")[1]
    assert now[0] == "flow/other-1-build-A"


@pytest.mark.parametrize("kind", ["project", "notes"])
def test_a_branch_that_is_gone(kind, request, monkeypatch) -> None:
    source = request.getfixturevalue(kind)
    with pytest.raises(copies.Refused) as e:
        chosen(monkeypatch, source, "develop")
    said = f"The branch develop is not in {source} now. Choose another."
    assert str(e.value) == said


@pytest.mark.parametrize("kind", ["project", "notes"])
def test_two_at_once_make_one_copy(flow, kind, request) -> None:
    """사람의 일과 목표가 함께 같은 사본을 처음 만든다."""
    source = request.getfixturevalue(kind)
    together, made_ = threading.Barrier(2), []

    def work() -> None:
        together.wait()
        made_.append(bring(flow, source))

    both = [threading.Thread(target=work) for _ in range(2)]
    for one in both:
        one.start()
    for one in both:
        one.join(timeout=20)
    assert len(made_) == 2 and made_[0] == made_[1]
    assert left(flow) == [made_[0][0].name]


def test_waiting_for_another_copy_can_be_stopped(flow, notes) -> None:
    stop = threading.Event()
    with copies.LOCK:
        threading.Timer(0.2, stop.set).start()
        with pytest.raises(OSError, match="it was stopped"):
            bring(flow, notes, stop)
    assert bring(flow, notes)[1] == "main"


def test_two_folders_of_one_name(flow, notes, tmp_path) -> None:
    other = tmp_path / "else" / notes.name
    other.mkdir(parents=True)
    (other / "b.txt").write_text("b")
    (one, _, _), (two, _, start) = bring(flow, notes), bring(flow, other)
    assert one != two and files(two, start) == ["b.txt"]


def test_a_failure_says_why(flow, project) -> None:
    now = repo.head(project)
    shutil.rmtree(project / ".git" / "objects")
    with pytest.raises(OSError, match="does not exist"):
        copies.bring(flow, project, now, GO)
    assert left(flow) == []
