"""agent-cli 노브 표 (`agent-cli knobs --json`) → 보드의 검증·spawn 인자 (v1.36.0).

보드는 노브 이름·플래그를 손으로 적지 않는다. 여기서 고정하는 것: 표의 종류별
검증(빈 값=기본, 선택지, bool 글자, 숫자, 기간, 미지 이름 거부), 표 순서의 인자
변환(bool 은 --x/--no-x), 표 없는 구버전은 모델만, 그리고 실 바이너리와의 계약.
"""

from __future__ import annotations

import shutil
import subprocess

import pytest

from agent_board import knobs_spec, osdep

# autouse 픽스처가 `knobs_spec.load` 를 가짜로 바꾸기 전(수집 시점)에 원함수를 잡아 둔다
_REAL_LOAD = knobs_spec.load
from conftest import FAKE_SPEC  # tests/ 가 sys.path 에 오른다 (prepend import mode)


class TestValidate:
    def test_empty_values_are_dropped(self):
        assert knobs_spec.validate(
            FAKE_SPEC, {"model": "m", "thinking": "", "stall": None}
        ) == {"model": "m"}

    def test_choice_is_lowercased_and_checked(self):
        assert knobs_spec.validate(FAKE_SPEC, {"thinking": "ON"}) == {"thinking": "on"}
        with pytest.raises(ValueError, match="thinking"):
            knobs_spec.validate(FAKE_SPEC, {"thinking": "sometimes"})

    @pytest.mark.parametrize(
        "given, expected",
        [
            (True, True),
            ("on", True),
            ("1", True),
            ("off", False),
            ("false", False),
            ("0", False),
        ],
    )
    def test_bool_words(self, given, expected):
        assert knobs_spec.validate(FAKE_SPEC, {"auditor": given}) == {
            "auditor": expected
        }

    def test_bool_rejects_other_words(self):
        with pytest.raises(ValueError):
            knobs_spec.validate(FAKE_SPEC, {"auditor": "maybe"})

    def test_number_is_numeric(self):
        assert knobs_spec.validate(FAKE_SPEC, {"max_agents": "3"}) == {"max_agents": 3}
        assert knobs_spec.validate(FAKE_SPEC, {"max_agents": 2.5}) == {
            "max_agents": 2.5
        }
        with pytest.raises(ValueError, match="max_agents"):
            knobs_spec.validate(FAKE_SPEC, {"max_agents": "many"})

    def test_duration_shapes(self):
        assert knobs_spec.validate(FAKE_SPEC, {"stall": "10m"}) == {"stall": "10m"}
        assert knobs_spec.validate(FAKE_SPEC, {"stall": "600"}) == {"stall": 600}
        assert knobs_spec.validate(FAKE_SPEC, {"stall": 0}) == {"stall": 0}
        with pytest.raises(ValueError, match="stall"):
            knobs_spec.validate(FAKE_SPEC, {"stall": "ten minutes"})

    def test_unknown_name_is_rejected(self):
        with pytest.raises(ValueError, match="unknown knob"):
            knobs_spec.validate(FAKE_SPEC, {"nope": 1})

    def test_none_is_empty(self):
        assert knobs_spec.validate(FAKE_SPEC, None) == {}


def _ranged(name, kind, low, high, off=None) -> dict:
    """agent-cli ≥ 10.194.0 의 행 — 받는 범위(``min``·``max``)와 그 밖의 끔 값(``off``)."""
    return {
        "name": name,
        "flag": f"--{name}",
        "kind": kind,
        "min": low,
        "max": high,
        "off": off,
    }


class TestRange:
    SPEC = (
        _ranged("temperature", "number", 0.0, 2.0),
        _ranged("attempts", "number", 1, 10, off=0),
        _ranged("max_agents", "number", None, None),
        _ranged("stall", "duration", 60, 3600, off=0),
    )

    @pytest.mark.parametrize(
        "name, value, error",
        [
            ("temperature", "3", "temperature: must be between 0 and 2"),
            ("temperature", -0.1, "temperature: must be between 0 and 2"),
            ("attempts", 11, "attempts: must be 0 (off) or between 1 and 10"),
            ("stall", "30", "stall: must be 0 (off) or between 60 and 3600"),
            ("stall", "59s", "stall: must be 0 (off) or between 60 and 3600"),
            ("stall", "2h", "stall: must be 0 (off) or between 60 and 3600"),
        ],
    )
    def test_out_of_range(self, name, value, error):
        with pytest.raises(ValueError) as e:
            knobs_spec.validate(self.SPEC, {name: value})
        assert str(e.value) == error

    @pytest.mark.parametrize(
        "name, value",
        [
            ("temperature", 0),
            ("temperature", 0.7),
            ("temperature", 2),
            ("attempts", 1),
            ("attempts", 10),
            ("attempts", 0),  # 끔 — 범위 밖이지만 받는 값 하나
            ("max_agents", -1),  # 범위가 없는 노브
        ],
    )
    def test_accepted_values(self, name, value):
        assert knobs_spec.validate(self.SPEC, {name: str(value)}) == {name: value}

    @pytest.mark.parametrize(
        "value, stored",
        [
            ("60", 60),
            ("60s", "60s"),
            ("10m", "10m"),
            ("1h", "1h"),
            (0, 0),
            ("0m", "0m"),
        ],
    )
    def test_duration_is_compared_in_seconds_and_stored_as_given(self, value, stored):
        assert knobs_spec.validate(self.SPEC, {"stall": value}) == {"stall": stored}

    def test_empty_is_not_set(self):
        assert knobs_spec.validate(self.SPEC, {"temperature": " "}) == {}

    def test_table_without_ranges_is_not_checked(self):
        # agent-cli < 10.194.0 — 행에 min·max·off 가 없다
        assert knobs_spec.validate(FAKE_SPEC, {"max_agents": 999}) == {
            "max_agents": 999
        }


class TestSpawnArgs:
    def test_table_order_and_bool_pairs(self):
        knobs = {"auditor": True, "model": "m", "stall": "10m", "thinking": "on"}
        assert knobs_spec.spawn_args(FAKE_SPEC, knobs) == [
            "--model",
            "m",
            "--thinking",
            "on",
            "--stall",
            "10m",
            "--auditor",
        ]
        assert knobs_spec.spawn_args(FAKE_SPEC, {"auditor": False}) == ["--no-auditor"]

    def test_unknown_and_missing_are_skipped(self):
        assert knobs_spec.spawn_args(FAKE_SPEC, {"ghost": 1, "model": None}) == []
        assert knobs_spec.spawn_args(FAKE_SPEC, None) == []

    def test_model_only_table_passes_just_the_model(self):
        spec = tuple(knobs_spec._MODEL_ONLY)
        assert not knobs_spec.is_full(spec) and knobs_spec.is_full(FAKE_SPEC)
        assert knobs_spec.spawn_args(spec, {"model": "m", "thinking": "on"}) == [
            "--model",
            "m",
        ]
        with pytest.raises(ValueError):  # 구버전엔 모델 말고는 받을 노브가 없다
            knobs_spec.validate(spec, {"thinking": "on"})


class TestLoad:
    """`load` 는 autouse 픽스처가 가짜로 바꾼다 — 여기서는 원본을 직접 부른다."""

    def _real(self):
        return _REAL_LOAD

    def test_missing_binary_is_model_only(self, tmp_path):
        spec = self._real()(str(tmp_path / "no-such-agent-cli"))
        assert [k["name"] for k in spec] == ["model"] and not knobs_spec.is_full(spec)

    def test_old_binary_without_the_subcommand_is_model_only(self, tmp_path):
        fake = tmp_path / "old-cli"
        fake.write_text(
            "#!/bin/sh\necho 'No such command knobs' >&2\nexit 2\n", encoding="utf-8"
        )
        fake.chmod(0o755)
        assert not knobs_spec.is_full(self._real()(str(fake)))

    def test_table_is_read_from_the_binary(self, tmp_path):
        import json

        fake = tmp_path / "cli"
        fake.write_text(
            "#!/bin/sh\ncat <<'EOF'\n" + json.dumps(list(FAKE_SPEC)) + "\nEOF\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
        spec = self._real()(str(fake))
        assert [k["name"] for k in spec] == [k["name"] for k in FAKE_SPEC]

    def test_malformed_table_is_model_only(self, tmp_path):
        fake = tmp_path / "cli"
        fake.write_text('#!/bin/sh\necho \'[{"flag": "--x"}]\'\n', encoding="utf-8")
        fake.chmod(0o755)
        assert not knobs_spec.is_full(self._real()(str(fake)))

    def test_failed_read_then_fixed_binary(self, tmp_path):
        # 보드가 떠 있는 동안 agent-cli 를 고친 경우 — 실패는 기억하지 않아 재시작 없이 읽힌다
        import json

        fake = tmp_path / "late-cli"
        assert not knobs_spec.is_full(_REAL_LOAD(str(fake)))
        fake.write_text(
            "#!/bin/sh\ncat <<'EOF'\n" + json.dumps(list(FAKE_SPEC)) + "\nEOF\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
        assert knobs_spec.is_full(_REAL_LOAD(str(fake)))


@pytest.mark.skipif(shutil.which("agent-cli") is None, reason="agent-cli not installed")
class TestRealBinary:
    """설치된 agent-cli 와의 계약 — 표의 모양이 보드가 읽는 키를 가진다."""

    def test_installed_agent_cli_serves_a_full_table(self):
        out = subprocess.run(
            ["agent-cli", "--version"],
            capture_output=True,
            text=True,
            check=False,
            encoding=osdep.TEXT_ENCODING,
        )
        version = tuple(
            int(x) for x in (out.stdout + out.stderr).strip().split()[-1].split(".")[:2]
        )
        spec = _REAL_LOAD("agent-cli")
        if version < (10, 45):
            assert not knobs_spec.is_full(spec)
            return
        names = [k["name"] for k in spec]
        assert names[0] == "model" and {
            "thinking",
            "grammar",
            "auditor",
            "stall",
        } <= set(names)
        for k in spec:
            assert {"name", "flag", "kind", "choices", "default", "ui", "label"} <= set(
                k
            )
            assert k["kind"] in (
                "text",
                "choice",
                "bool",
                "number",
                "duration",
                "list",
            )
        assert knobs_spec.validate(
            spec, {"model": "m", "auditor": "on", "stall": "10m"}
        ) == {
            "model": "m",
            "auditor": True,
            "stall": "10m",
        }
