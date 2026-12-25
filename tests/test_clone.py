"""clone.py 유닛 — 트리 목록 + 세션 remap 복사 (v1.20.0)."""

from __future__ import annotations

import json

import pytest

from agent_board import clone, osdep


def _mk_session(ws, sid, *, meta_ws="/old/ws", sidecars=True):
    d = ws / ".agent-cli" / "sessions" / sid
    d.mkdir(parents=True)
    (d / "session.jsonl").write_text(
        json.dumps(
            {
                "_meta": {
                    "session_id": sid,
                    "workspace": meta_ws,
                    "updated_at": "x",
                    "response_format": "json_fc",
                }
            }
        )
        + "\n"
        + json.dumps({"role": "user", "content": "hi"})
        + "\n",
        encoding="utf-8",
    )
    (d / "history.jsonl").write_text('{"role":"user"}\n', encoding="utf-8")
    (d / "agents.json").write_text(
        '{"version":1,"agents":[],"pending":[]}', encoding="utf-8"
    )
    if sidecars:
        (d / "web.json").write_text('{"pid":999,"port":1}', encoding="utf-8")
        (d / "status.json").write_text('{"busy":false}', encoding="utf-8")
        (d / "instance.log").write_text("log", encoding="utf-8")
    return d


class TestSafeJoin:
    def test_traversal_rejected(self, tmp_path):
        with pytest.raises(ValueError):
            clone._safe_join(tmp_path, "../etc/passwd")
        with pytest.raises(ValueError):
            clone._safe_join(tmp_path, "/abs")
        with pytest.raises(ValueError):
            clone._safe_join(tmp_path, "a/../../b")

    def test_normal_resolves_under_root(self, tmp_path):
        assert clone._safe_join(tmp_path, "a/b").parent.name == "a"


class TestListTree:
    def test_dirs_first_and_sizes(self, tmp_path):
        (tmp_path / "z.txt").write_text("12345", encoding="utf-8")
        (tmp_path / "adir").mkdir()
        (tmp_path / "adir" / "f").write_text("xy", encoding="utf-8")
        tree = clone.list_tree(tmp_path)
        assert [e["name"] for e in tree] == ["adir", "z.txt"]  # dirs first
        assert tree[0]["type"] == "dir" and tree[0]["size"] == 2
        assert tree[1]["size"] == 5

    def test_agent_cli_visible(self, tmp_path):
        _mk_session(tmp_path, "111")
        names = [e["name"] for e in clone.list_tree(tmp_path)]
        assert ".agent-cli" in names

    def test_nested_level(self, tmp_path):
        _mk_session(tmp_path, "111")
        sub = clone.list_tree(tmp_path, ".agent-cli/sessions")
        assert [e["name"] for e in sub] == ["111"]

    def test_missing_dir_empty(self, tmp_path):
        assert clone.list_tree(tmp_path, "nope") == []


class TestClonePathsFilesOnly:
    def test_copies_selected_files_no_session(self, tmp_path):
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        (src / "main.py").write_text("print(1)", encoding="utf-8")
        (src / "sub").mkdir()
        (src / "sub" / "a.txt").write_text("A", encoding="utf-8")
        sid = clone.clone_paths(src, dst, ["main.py", "sub"], new_session_id="999")
        assert sid is None  # 세션 없음 = fresh
        assert (dst / "main.py").read_text(encoding="utf-8") == "print(1)"
        assert (dst / "sub" / "a.txt").read_text(encoding="utf-8") == "A"


class TestClonePathsSessionRemap:
    def test_session_remap_full(self, tmp_path):
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        _mk_session(src, "1111111111")
        (src / "code.py").write_text("x", encoding="utf-8")

        sid = clone.clone_paths(
            src, dst, [".agent-cli", "code.py"], new_session_id="2222222222"
        )
        # 새 sid 반환 → 호출부가 set_session_id 로 --resume 배선
        assert sid == "2222222222"
        newdir = dst / ".agent-cli" / "sessions" / "2222222222"
        assert newdir.is_dir()
        assert not (dst / ".agent-cli" / "sessions" / "1111111111").exists()
        # 대화 레코드 보존
        assert (newdir / "history.jsonl").exists()
        assert (newdir / "agents.json").exists()
        # 사이드카 제외
        for name in ("web.json", "status.json", "instance.log"):
            assert not (newdir / name).exists(), name
        # _meta 재작성: session_id + workspace
        header = json.loads(
            (newdir / "session.jsonl").read_text(encoding="utf-8").splitlines()[0]
        )
        assert header["_meta"]["session_id"] == "2222222222"
        assert header["_meta"]["workspace"] == str(dst.resolve())
        # _meta 아래 대화 레코드는 그대로
        second = (newdir / "session.jsonl").read_text(encoding="utf-8").splitlines()[1]
        assert json.loads(second)["content"] == "hi"
        # 일반 파일도 복사됨
        assert (dst / "code.py").read_text(encoding="utf-8") == "x"

    def test_selecting_only_session_dir_deep(self, tmp_path):
        """`.agent-cli/sessions/<sid>` 만 콕 집어 선택해도 remap 된다."""
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        _mk_session(src, "1111111111")
        sid = clone.clone_paths(
            src,
            dst,
            [".agent-cli/sessions/1111111111"],
            new_session_id="3333333333",
        )
        assert sid == "3333333333"
        assert (dst / ".agent-cli" / "sessions" / "3333333333").is_dir()

    def test_sidecars_excluded_even_if_dir_copy(self, tmp_path):
        """디렉토리 통째 복사여도 사이드카는 안 들어온다(ignore_patterns
        + remap 재삭제 이중 방어)."""
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        _mk_session(src, "1111111111")
        clone.clone_paths(src, dst, [".agent-cli"], new_session_id="4444444444")
        newdir = dst / ".agent-cli" / "sessions" / "4444444444"
        assert not (newdir / "web.json").exists()

    def test_no_meta_key_left_intact(self, tmp_path):
        """session.jsonl 에 _meta 가 없으면(손상) 조용히 넘어감."""
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        d = src / ".agent-cli" / "sessions" / "1111111111"
        d.mkdir(parents=True)
        (d / "session.jsonl").write_text('{"other":1}\n', encoding="utf-8")
        sid = clone.clone_paths(src, dst, [".agent-cli"], new_session_id="5555555555")
        assert sid == "5555555555"  # rename 은 됨
        header = json.loads(
            (dst / ".agent-cli" / "sessions" / "5555555555" / "session.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()[0]
        )
        assert header == {"other": 1}  # 손 안 댐


class TestWorkspacePathRewrite:
    """clone 후 .agent-cli 내 이전 workspace 절대경로 → 새 것 치환
    (v1.22.0) — 이어받은 대화에 옛 경로 누출 방지 (사용자 보고)."""

    def test_old_workspace_path_rewritten_everywhere(self, tmp_path):
        root = tmp_path / "wsroot"
        src = root / "OLDPOSTID"
        dst = root / "NEWPOSTID"
        src.mkdir(parents=True)
        dst.mkdir(parents=True)
        sdir = src / ".agent-cli" / "sessions" / "1111111111"
        adir = sdir / "agents" / "agt-abc"
        adir.mkdir(parents=True)
        old = str(src.resolve())
        # session.jsonl _meta.workspace + history 도구 인자 + 중첩 agent history
        (sdir / "session.jsonl").write_text(
            '{"_meta": {"session_id": "1111111111", "workspace": "' + old + '"}}\n'
            '{"role": "user", "content": "read ' + old + '/main.py"}\n',
            encoding="utf-8",
        )
        (sdir / "history.jsonl").write_text(
            '{"tool": "read_file", "path": "' + old + '/src/a.py"}\n', encoding="utf-8"
        )
        (adir / "history.jsonl").write_text(
            '{"observation": "wrote ' + old + '/b.py"}\n', encoding="utf-8"
        )
        # 워크스페이스 밖 절대경로 — 안 건드려야
        (sdir / "notes.md").write_text(
            "system: /etc/hosts and " + old + "/x", encoding="utf-8"
        )

        clone.clone_paths(src, dst, [".agent-cli"], new_session_id="2222222222")
        new = str(dst.resolve())
        newdir = dst / ".agent-cli" / "sessions" / "2222222222"

        # 모든 파일에서 옛 경로 소멸 + 새 경로로
        for rel in ["session.jsonl", "history.jsonl", "agents/agt-abc/history.jsonl"]:
            body = (newdir / rel).read_text(encoding="utf-8")
            assert old not in body, rel
            assert new in body, rel
        notes = (newdir / "notes.md").read_text(encoding="utf-8")
        assert "/etc/hosts" in notes  # 워크스페이스 밖은 보존
        assert old not in notes and new in notes

    def test_memory_jsonl_paths_rewritten(self, tmp_path):
        """★회귀 가드: memory.jsonl(<session>/memory.jsonl, .agent-cli
        하위)의 workspace 경로도 치환된다 — rglob 순회가 특정 파일을
        빠뜨리는 리팩터를 잡는다. 사용자 확인 요청."""
        import json as _json

        root = tmp_path / "wsroot"
        src, dst = root / "OLDPID", root / "NEWPID"
        src.mkdir(parents=True)
        dst.mkdir(parents=True)
        sdir = src / ".agent-cli" / "sessions" / "1111111111"
        sdir.mkdir(parents=True)
        old = str(src.resolve())
        (sdir / "session.jsonl").write_text(
            _json.dumps({"_meta": {"session_id": "1111111111", "workspace": old}})
            + "\n",
            encoding="utf-8",
        )
        # 모델이 기록한 memory 엔트리에 workspace 절대경로가 박힘
        (sdir / "memory.jsonl").write_text(
            _json.dumps({"type": "project", "summary": "config at " + old + "/c.yaml"})
            + "\n",
            encoding="utf-8",
        )
        clone.clone_paths(src, dst, [".agent-cli"], new_session_id="2222222222")
        new = str(dst.resolve())
        memf = dst / ".agent-cli" / "sessions" / "2222222222" / "memory.jsonl"
        body = memf.read_text(encoding="utf-8")
        assert _json.loads(body) == {
            "type": "project",
            "summary": "config at " + new + "/c.yaml",
        }

    def test_binary_and_pathless_files_untouched(self, tmp_path):
        root = tmp_path / "wsroot"
        src, dst = root / "OLD", root / "NEW"
        src.mkdir(parents=True)
        dst.mkdir(parents=True)
        ad = src / ".agent-cli"
        ad.mkdir()
        (ad / "bin.dat").write_bytes(b"\x00\x01\xff" + str(src).encode())
        (ad / "plain.txt").write_text("no path here", encoding="utf-8")
        clone.clone_paths(src, dst, [".agent-cli"], new_session_id="9")
        # 바이너리는 그대로(치환 안 함 — 크래시도 안 함), plain 도 무변경
        assert (dst / ".agent-cli" / "bin.dat").read_bytes().startswith(b"\x00\x01\xff")
        assert (dst / ".agent-cli" / "plain.txt").read_text(
            encoding="utf-8"
        ) == "no path here"


class TestRemapSessionEdges:
    """세션 remap 엣지 (v1.21.1 감사) — 크래시/조용한 데이터 경로."""

    def test_corrupt_meta_first_line_survives(self, tmp_path):
        """session.jsonl 첫 줄이 깨진 JSON(중단된 writer) 이어도 remap 은
        rename 까지 하고 크래시하지 않는다 — 안 그러면 POST 500+롤백."""
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        d = src / ".agent-cli" / "sessions" / "1111111111"
        d.mkdir(parents=True)
        (d / "session.jsonl").write_text("{bad json\n", encoding="utf-8")
        sid = clone.clone_paths(src, dst, [".agent-cli"], new_session_id="6666666666")
        assert sid == "6666666666"  # rename 은 됨
        newmeta = (
            dst / ".agent-cli" / "sessions" / "6666666666" / "session.jsonl"
        ).read_text(encoding="utf-8")
        assert newmeta == "{bad json\n"  # 손 안 댐(파싱 실패=그대로)

    def test_session_dir_without_session_jsonl(self, tmp_path):
        """세션 dir 에 session.jsonl 이 없으면 rename 만 하고 재작성 스킵."""
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        d = src / ".agent-cli" / "sessions" / "1111111111"
        d.mkdir(parents=True)
        (d / "history.jsonl").write_text("{}\n", encoding="utf-8")  # session.jsonl 없음
        sid = clone.clone_paths(src, dst, [".agent-cli"], new_session_id="7777777777")
        assert sid == "7777777777"
        newdir = dst / ".agent-cli" / "sessions" / "7777777777"
        assert newdir.is_dir() and (newdir / "history.jsonl").exists()

    def test_source_session_id_picks_the_right_dir(self, tmp_path):
        """v1.33.1: 여러 세션 dir 이면 **원본 글의 세션**(보드가 저장한 id)을
        remap 한다 — 정렬 순서가 아니라. 나머지는 그대로."""
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        _mk_session(src, "1111111111", sidecars=False)
        _mk_session(src, "2222222222", sidecars=False)
        sid = clone.clone_paths(
            src,
            dst,
            [".agent-cli"],
            new_session_id="9999999999",
            src_session_id="2222222222",
        )
        sessions = sorted(p.name for p in (dst / ".agent-cli" / "sessions").iterdir())
        assert sid == "9999999999"
        assert sessions == ["1111111111", "9999999999"]
        header = json.loads(
            (dst / ".agent-cli" / "sessions" / "9999999999" / "session.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()[0]
        )
        assert header["_meta"]["session_id"] == "9999999999"

    def test_source_session_not_copied_means_fresh(self, tmp_path):
        """원본 글의 세션 dir 이 선택에 안 들어왔으면 다른 dir 을 대신 집지 않는다."""
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        _mk_session(src, "1111111111", sidecars=False)
        _mk_session(src, "2222222222", sidecars=False)
        sid = clone.clone_paths(
            src,
            dst,
            [".agent-cli/sessions/1111111111"],
            new_session_id="9999999999",
            src_session_id="2222222222",
        )
        assert sid is None
        assert sorted(p.name for p in (dst / ".agent-cli" / "sessions").iterdir()) == [
            "1111111111"
        ]

    def test_unknown_source_with_several_dirs_does_not_guess(self, tmp_path):
        """원본 글에 세션이 없는데(한 번도 안 연 글) dir 이 여럿이면 고르지 않는다."""
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        _mk_session(src, "1111111111", sidecars=False)
        _mk_session(src, "2222222222", sidecars=False)
        sid = clone.clone_paths(src, dst, [".agent-cli"], new_session_id="9999999999")
        assert sid is None
        assert sorted(p.name for p in (dst / ".agent-cli" / "sessions").iterdir()) == [
            "1111111111",
            "2222222222",
        ]

    def test_unknown_source_with_one_dir_uses_it(self, tmp_path):
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        _mk_session(src, "1111111111", sidecars=False)
        sid = clone.clone_paths(src, dst, [".agent-cli"], new_session_id="9999999999")
        assert sid == "9999999999"
        assert [p.name for p in (dst / ".agent-cli" / "sessions").iterdir()] == [
            "9999999999"
        ]


class TestClonePathsSafety:
    def test_traversal_path_rejected(self, tmp_path):
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        (tmp_path / "secret").write_text("s", encoding="utf-8")
        with pytest.raises(ValueError):
            clone.clone_paths(src, dst, ["../secret"], new_session_id="9")

    def test_missing_source_path_skipped(self, tmp_path):
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        sid = clone.clone_paths(src, dst, ["nope.txt"], new_session_id="9")
        assert sid is None


class TestProgress:
    """v1.42.0: 진행 콜백 — 복제 작업이 메모리 상태를 갱신하고 모달·카드가 폴링한다."""

    def _tree(self, src):
        (src / "a.txt").write_text("aaaa", encoding="utf-8")
        (src / "sub").mkdir()
        (src / "sub" / "b.bin").write_bytes(b"\0" * 1000)
        _mk_session(src, "1111111111")  # 사이드카(web.json·status.json…) 포함
        return ["a.txt", "sub", ".agent-cli"]

    @staticmethod
    def _copied(dst):
        files = [p for p in dst.rglob("*") if p.is_file()]
        return len(files), sum(p.stat().st_size for p in files)

    def test_totals_match_what_is_copied_and_sidecars_are_excluded(self, tmp_path):
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        paths = self._tree(src)
        files_total, bytes_total = clone.plan_paths(src, paths)
        calls = []
        clone.clone_paths(
            src,
            dst,
            paths,
            new_session_id="2222222222",
            progress=lambda f, b, cur: calls.append((f, b, cur)),
        )
        # 사이드카는 total 에도 없다
        sidecar_bytes = sum(
            (src / ".agent-cli" / "sessions" / "1111111111" / n).stat().st_size
            for n in ("web.json", "status.json", "instance.log")
            if (src / ".agent-cli" / "sessions" / "1111111111" / n).exists()
        )
        assert sidecar_bytes > 0
        last = calls[-1]
        assert last[0] == files_total and last[1] == bytes_total
        # 복사 직후(재작성 전) 기준이라 _meta 재작성으로 바뀌는 크기와 비교하지 않고
        # 파일 수로 맞춘다 — 사이드카 제외가 반영됐다
        assert self._copied(dst)[0] == files_total
        # a.txt, sub/b.bin, session.jsonl, history.jsonl, agents.json
        assert files_total == 5

    def test_big_file_reports_many_times(self, tmp_path):
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        size = 10 * 1024 * 1024
        (src / "big.bin").write_bytes(b"x" * size)
        calls = []
        clone.clone_paths(
            src,
            dst,
            ["big.bin"],
            new_session_id="2",
            progress=lambda f, b, cur: calls.append((f, b, cur)),
        )
        mid = [c for c in calls if c[0] == 0]  # 파일이 끝나기 전의 조각 보고
        assert len(mid) >= 2 and mid[0][1] < size and mid[-1][2] == "big.bin"
        assert calls[-1] == (1, size, None)
        assert (dst / "big.bin").read_bytes() == b"x" * size
        # copy2 의미 — 수정 시각도 옮겨 온다
        assert (dst / "big.bin").stat().st_mtime == pytest.approx(
            (src / "big.bin").stat().st_mtime, abs=1e-3
        )

    def test_without_callback_the_result_is_the_same(self, tmp_path):
        src = tmp_path / "src"
        src.mkdir()
        paths = self._tree(src)
        a, b = tmp_path / "a", tmp_path / "b"
        a.mkdir()
        b.mkdir()
        clone.clone_paths(src, a, paths, new_session_id="2222222222")
        clone.clone_paths(
            src, b, paths, new_session_id="2222222222", progress=lambda *x: None
        )
        rel = lambda root: sorted(
            (
                p.relative_to(root).as_posix(),
                p.read_bytes()
                .replace(str(root).encode(), b"<WS>")
                .replace(
                    json.dumps(str(root), ensure_ascii=False)[1:-1].encode(), b"<WS>"
                ),
            )
            for p in root.rglob("*")
            if p.is_file()
        )
        assert rel(a) == rel(b)

    def test_plan_rejects_traversal(self, tmp_path):
        with pytest.raises(ValueError):
            clone.plan_paths(tmp_path, ["../x"])


class TestSymlinksAreKeptAsLinks:
    """v1.43.0 (B-11 닫힘, 사용자 결정 2026-11-07): 복제는 링크를 링크로 — 대상 문자열
    그대로 다시 만들고 내용은 따라가지 않는다. 안·밖·깨진 링크 모두 같은 규칙."""

    @staticmethod
    def _ws(tmp_path):
        import os

        src, dst, out = tmp_path / "src", tmp_path / "dst", tmp_path / "outside"
        (src / "proj").mkdir(parents=True)
        dst.mkdir()
        (out / "d").mkdir(parents=True)
        (out / "d" / "secret.txt").write_text("secret", encoding="utf-8")
        (out / "f.txt").write_text("outside file", encoding="utf-8")
        (src / "proj" / "main.py").write_text("print(1)", encoding="utf-8")
        os.symlink(out / "d", src / "proj" / "out_dir")
        os.symlink(out / "f.txt", src / "proj" / "out_file")
        os.symlink(src / "nope", src / "proj" / "broken")
        (src / "shared").mkdir()
        (src / "shared" / "x").write_text("shared x", encoding="utf-8")
        os.symlink(os.path.join("..", "shared", "x"), src / "proj" / "rel_link")
        return src, dst, out

    def test_outside_links_are_links_and_their_content_is_not_copied(self, tmp_path):

        src, dst, out = self._ws(tmp_path)
        clone.clone_paths(src, dst, ["proj"], new_session_id="2")
        for name, target in (("out_dir", out / "d"), ("out_file", out / "f.txt")):
            p = dst / "proj" / name
            assert p.is_symlink() and osdep.read_link(p) == str(target)
        # 디렉터리 링크 아래 실제 파일이 생기지 않았다 — 링크 자체뿐
        assert not any(
            f.is_file() and not f.is_symlink()
            for f in (dst / "proj").rglob("*")
            if "secret" in f.name
        )
        assert (dst / "proj" / "main.py").read_text(encoding="utf-8") == "print(1)"

    def test_relative_inside_link_resolves_when_its_target_is_cloned_too(
        self, tmp_path
    ):
        import os

        src, dst, _ = self._ws(tmp_path)
        clone.clone_paths(src, dst, ["proj", "shared"], new_session_id="2")
        link = dst / "proj" / "rel_link"
        assert link.is_symlink() and osdep.read_link(link) == os.path.join(
            "..", "shared", "x"
        )
        assert link.read_text(encoding="utf-8") == "shared x"  # 새 방 안에서 풀린다

    def test_relative_link_without_its_target_stays_a_broken_link(self, tmp_path):
        src, dst, _ = self._ws(tmp_path)
        clone.clone_paths(src, dst, ["proj"], new_session_id="2")  # 오류 없음
        link = dst / "proj" / "rel_link"
        assert link.is_symlink() and not link.exists()

    def test_a_broken_link_does_not_fail_the_clone(self, tmp_path):

        src, dst, _ = self._ws(tmp_path)
        clone.clone_paths(src, dst, ["proj"], new_session_id="2")
        b = dst / "proj" / "broken"
        assert b.is_symlink() and osdep.read_link(b) == str(src / "nope")

    def test_a_directly_selected_link_is_copied_as_a_link(self, tmp_path):
        """rel 이 링크 자체 — 밖을 가리켜도 "path escapes root" 가 아니라 링크로."""

        src, dst, out = self._ws(tmp_path)
        clone.clone_paths(
            src, dst, ["proj/out_dir", "proj/out_file"], new_session_id="2"
        )
        assert osdep.read_link(dst / "proj" / "out_dir") == str(out / "d")
        assert osdep.read_link(dst / "proj" / "out_file") == str(out / "f.txt")
        assert not (dst / "proj" / "main.py").exists()

    def test_an_existing_link_at_the_target_is_replaced(self, tmp_path):
        import os

        src, dst, out = self._ws(tmp_path)
        (dst / "proj").mkdir()
        os.symlink("old", dst / "proj" / "out_file")
        clone.clone_paths(src, dst, ["proj/out_file"], new_session_id="2")
        assert osdep.read_link(dst / "proj" / "out_file") == str(out / "f.txt")

    def test_plan_skips_links_and_matches_progress_exactly(self, tmp_path):
        src, dst, _ = self._ws(tmp_path)
        paths = ["proj", "shared", "proj/out_file"]
        files_total, bytes_total = clone.plan_paths(src, paths)
        assert (files_total, bytes_total) == (2, len("print(1)") + len("shared x"))
        calls = []
        clone.clone_paths(
            src,
            dst,
            paths,
            new_session_id="2",
            progress=lambda f, b, cur: calls.append((f, b)),
        )
        assert calls[-1] == (files_total, bytes_total)

    def test_list_tree_shows_links_without_following(self, tmp_path):
        import os

        src, _, out = self._ws(tmp_path)
        by = {e["name"]: e for e in clone.list_tree(src, "proj")}
        assert by["out_dir"] == {
            "name": "out_dir",
            "rel": "proj/out_dir",
            "type": "link",
            "size": 0,
            "target": str(out / "d"),
        }
        assert by["rel_link"]["type"] == "link" and by["rel_link"]["target"] == (
            os.path.join("..", "shared", "x")
        )
        assert by["broken"]["type"] == "link"
        assert by["main.py"]["type"] == "file"
        # 상위 레벨의 디렉터리 크기에 링크 너머의 바이트가 없다
        top = {e["name"]: e for e in clone.list_tree(src)}
        assert top["proj"]["size"] == len("print(1)")
        assert os.path.getsize(out / "f.txt") > 0

    def test_path_rewrite_does_not_follow_links_out_of_the_workspace(self, tmp_path):
        import os

        src, dst, out = tmp_path / "src", tmp_path / "dst", tmp_path / "outside"
        (src / ".agent-cli").mkdir(parents=True)
        dst.mkdir()
        out.mkdir()
        victim = out / "notes.txt"
        victim.write_text(f"see {src.resolve()}/a", encoding="utf-8")
        os.symlink(victim, src / ".agent-cli" / "notes.txt")
        (src / ".agent-cli" / "own.txt").write_text(
            f"see {src.resolve()}/a", encoding="utf-8"
        )
        clone.clone_paths(src, dst, [".agent-cli"], new_session_id="2")
        assert (
            victim.read_text(encoding="utf-8") == f"see {src.resolve()}/a"
        )  # 밖의 파일 그대로
        assert (dst / ".agent-cli" / "own.txt").read_text(
            encoding="utf-8"
        ) == f"see {dst.resolve()}/a"
        assert (dst / ".agent-cli" / "notes.txt").is_symlink()


class TestSidecarNamesInTheProject:
    """사이드카와 이름이 같은 프로젝트 파일은 복사된다 — 그 이름들은 `.agent-cli/` 아래에서만 뺀다 (v1.67.0).
    계획(:func:`clone.plan_paths`)과 복사는 같은 규칙이다."""

    def _tree(self, src):
        """사이드카의 이름 여섯이 네 자리에 — 맨 위, `app/`, `.agent-cli/`, 세션 폴더."""
        session = _mk_session(src, "1111111111")
        (src / "app").mkdir()
        (src / "app" / "main.py").write_text("x", encoding="utf-8")
        for folder in (src, src / "app", src / ".agent-cli", session):
            for name in clone._SIDECAR_EXCLUDE:
                (folder / name).write_text("{}", encoding="utf-8")

    def _clone(self, tmp_path, paths):
        """``(복사된 파일들, 계획한 파일 수·바이트, 복사가 알린 마지막 파일 수·바이트)``"""
        src, dst = tmp_path / "src", tmp_path / "dst"
        src.mkdir()
        dst.mkdir()
        self._tree(src)
        last = [(0, 0)]
        plan = clone.plan_paths(src, paths)
        clone.clone_paths(
            src,
            dst,
            paths,
            new_session_id="2222222222",
            progress=lambda files, size, _rel: last.append((files, size)),
        )
        copied = {p.relative_to(dst).as_posix() for p in dst.rglob("*") if p.is_file()}
        return copied, plan, last[-1]

    def test_a_folder_and_files_picked_by_name(self, tmp_path):
        names = sorted(clone._SIDECAR_EXCLUDE)
        copied, plan, done = self._clone(tmp_path, ["app", *names])
        assert copied == {"app/main.py", *names, *(f"app/{n}" for n in names)}
        assert plan == done == (13, 25)

    def test_a_file_picked_inside_a_folder(self, tmp_path):
        copied, plan, done = self._clone(tmp_path, ["app/web.json"])
        assert copied == {"app/web.json"}
        assert plan == done == (1, 2)

    def test_the_rooms_own_are_left_out(self, tmp_path):
        kept = {"session.jsonl", "history.jsonl", "agents.json"}
        copied, plan, done = self._clone(
            tmp_path, [".agent-cli", ".agent-cli/instance.log"]
        )
        assert copied == {f".agent-cli/sessions/2222222222/{n}" for n in kept}
        assert plan == done and plan[0] == 3

    def test_a_link_with_such_a_name_is_copied_as_a_link(self, tmp_path):
        src, dst = tmp_path / "src", tmp_path / "dst"
        (src / "app").mkdir(parents=True)
        dst.mkdir()
        for link in (src / "status.json", src / "app" / "web.json"):
            link.symlink_to("real.json")
        clone.clone_paths(src, dst, ["app", "status.json"], new_session_id="2")
        assert osdep.is_link(dst / "status.json")
        assert osdep.is_link(dst / "app" / "web.json")
