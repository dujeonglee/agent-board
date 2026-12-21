"""흐름의 초안 (v1.58.0, 실험 기능) — 초안은 하나이고 파일 하나다: ``<data_dir>/flows/.draft/flow.json``.

모양은 흐름과 같고(:mod:`agent_board.flow.definition`), 초안에만 있는 열쇠가 하나 있다: ``writer``(프롬프트를 쓰는
모델 ``{endpoint, model, thinking}``) — 정의가 아니라 판정이 보지 않고, Create 가 흐름에 옮기지 않는다. 초안 화면(``/flows/new``)이 고칠 때마다 통째로 저장하고,
저장의 답에 검사의 한 문장과 그림이 온다 — 판정은 여기 하나(``check``)다. 폴더 이름이 이름 규칙에 맞지 않아
흐름의 목록에는 나오지 않는다.

- ``check``: 정의의 판정(``definition.problem``) → 없으면 같은 이름의 흐름(폴더). 검사 줄·초안 줄·Create 가 함께 쓴다.
- ``create``: 검사가 None 일 때만, 흐름의 폴더와 공용 폴더(``shared/``)를 만들고 ``flow.json`` 을 옮기고 ``.draft`` 폴더를 지운다.
- ``write_prompt``: 모델 단계 하나의 "하고자 하는 일" 을 ``writer`` 로 한 번 물어 프롬프트로 바꾼다 —
  보드는 모델과 직접 말하지 않고 ``agent-cli run`` 을 빈 임시 폴더에서 한 번 띄운다(끝나면 그 폴더를 지운다).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from string import Template

from agent_board import osdep
from agent_board.config import Config
from agent_board.flow.definition import FLOW_FILE, HUMAN, destinations, problem
from agent_board.flow_env import SHARED_DIR

WRITER = "writer"  # 초안에만 있는 열쇠 — 프롬프트를 쓰는 모델
DRAFT = (
    ".draft"  # 초안의 폴더 — 이름 규칙(점으로 시작할 수 없다)에 맞지 않아 흐름이 아니다
)
QUERY = Path(__file__).resolve().parent / "flow" / "write_prompt.md"
WRITE_S = 300  # 프롬프트 작성 한 번의 시간 상한
WRITE_TURNS = 3  # 답은 종결 호출로 온다 — 산문만 쓴 턴은 런을 끝내지 않아 1 이 아니라 3


class DraftProblem(Exception):
    """초안으로 할 수 없는 일 — 글은 화면에 보일 한 문장."""


def path(config: Config) -> Path:
    return config.flows_root / DRAFT / FLOW_FILE


def load(config: Config) -> dict | None:
    """초안 — 없거나 JSON 이 아니면 None(화면이 빈 것을 만들어 저장한다)."""
    try:
        got = json.loads(path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def save(config: Config, flow: dict) -> None:
    """통째로 쓴다 — 반쯤 쓴 파일이 읽히지 않게 옆에 쓰고 바꿔 넣는다."""
    target = path(config)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    part.write_text(
        json.dumps(flow, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    part.replace(target)


def check(config: Config, flow: dict) -> str | None:
    """빠진 것 한 문장(없으면 None) — 정의의 판정, 그다음 같은 이름의 흐름(어떤 폴더든 있으면)."""
    why = problem(flow)
    if why is None and (config.flows_root / flow["name"]).exists():
        why = f"A flow named {flow['name']} already exists."
    return why


def discard(config: Config) -> None:
    shutil.rmtree(config.flows_root / DRAFT, ignore_errors=True)


def create(config: Config) -> str:
    """초안을 흐름으로 → 그 이름. 검사가 None 이 아니면 그 문장으로 `DraftProblem`."""
    flow = load(config)
    if flow is None:
        raise DraftProblem("There is no draft.")
    why = check(config, flow)
    if why:
        raise DraftProblem(why)
    folder = config.flows_root / flow["name"]
    folder.mkdir()
    (folder / SHARED_DIR).mkdir()  # 흐름의 공용 폴더
    defined = {
        k: v for k, v in flow.items() if k != WRITER
    }  # 프롬프트를 쓰는 모델은 정의가 아니다
    (folder / FLOW_FILE).write_text(
        json.dumps(defined, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    discard(config)
    return flow["name"]


def query(flow: dict, i: int) -> str:
    """단계 i 의 프롬프트를 쓰게 하는 질의 — 패키지의 글(`write_prompt.md`)을 이 흐름으로 채운다."""
    steps = flow["steps"]
    step = steps[i]
    places = destinations(steps, i)

    def line(n: int, s: dict) -> str:
        who = "a person" if s.get("by") == HUMAN else "a model"
        to = ", ".join(destinations(steps, n)) or "nothing (the task ends here)"
        return f"{n + 1}. {s.get('name') or '(unnamed)'}, done by {who}, sends the task to {to}"

    if len(places) > 1:
        send = f"`flow send <step> FILE`, where <step> is one of: {', '.join(places)}."
        criteria = (
            "- for each place it can send the task to, when to send it there: "
            + ", ".join(places)
            + "."
        )
    else:
        send = "`flow send FILE` sends the task on."
        criteria = ""
    return Template(QUERY.read_text(encoding="utf-8")).substitute(
        flow=flow.get("name") or "(unnamed)",
        steps="\n".join(line(n, s) for n, s in enumerate(steps)),
        rules=str(flow.get("rules") or "").strip() or "(none)",
        step=step.get("name") or f"step {i + 1}",
        places=", ".join(places) or "nothing",
        text=str(step.get("prompt") or "").strip(),
        send=send,
        criteria=criteria,
    )


def without_checked_lines(answer: str) -> str:
    """답 끝의 `Checked:` / `Not checked:` 두 줄을 뗀다 — 그 둘이 그 순서로 맨 끝에 있을 때만.

    agent-cli 의 끝내는 호출(`complete`, tools/virtual.py)은 일에 기댄 답이면 끝에 이 고정 틀 두 줄을 붙이라고 한다.
    `--result-file` 은 그 답 원문이라 두 줄이 프롬프트 칸에 섞여 들어왔다. 프롬프트가 아니라 답의 꼬리다."""
    lines = answer.rstrip().splitlines()
    if (
        len(lines) >= 2
        and lines[-1].startswith("Not checked:")
        and lines[-2].startswith("Checked:")
    ):
        return "\n".join(lines[:-2]).rstrip()
    return answer.strip()


def write_prompt(config: Config, i: int) -> str:
    """초안의 단계 i 의 글을 프롬프트를 쓰는 모델(``writer``)로 프롬프트로 바꾼다 → 그 글. 못 하면 `DraftProblem`.

    `agent-cli run` 한 번: 빈 임시 폴더에서(읽을 것이 없다), 턴 상한, `--result-file` 의 답 원문만 읽는다.
    `--auto-approve` 는 주지 않는다 — 확인이 필요한 명령은 묻는 사람이 없어 거절된다."""
    flow = load(config)
    steps = flow.get("steps") if flow else None
    if not isinstance(steps, list) or not 0 <= i < len(steps):
        raise DraftProblem("There is no such step in the draft.")
    step = steps[i]
    if not isinstance(step, dict) or step.get("by") == HUMAN:
        raise DraftProblem("Only a model step has a prompt.")
    if not str(step.get("prompt") or "").strip():
        raise DraftProblem("Write what the step should do first.")
    writer = flow.get(WRITER)
    if (
        not isinstance(writer, dict)
        or not writer.get("endpoint")
        or not writer.get("model")
    ):
        raise DraftProblem("Choose the prompt writer's server and model first.")
    work = Path(tempfile.mkdtemp(prefix="agent-board-prompt-"))
    answer = work / "answer.md"
    cmd = [
        config.agent_cli_bin,
        "run",
        "--endpoint",
        str(writer["endpoint"]),
        "--model",
        str(writer["model"]),
        "--thinking",
        "on" if writer.get("thinking") == "on" else "off",
        "--max-turns",
        str(WRITE_TURNS),
        "--no-record-turns",
        "--result-file",
        str(answer),
        query(flow, i),
    ]
    try:
        try:
            out = subprocess.run(
                cmd,
                cwd=work,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding=osdep.TEXT_ENCODING,
                timeout=WRITE_S,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise DraftProblem(
                f"The model did not answer in {WRITE_S} seconds."
            ) from None
        except OSError as e:
            raise DraftProblem(f"agent-cli could not start: {e}") from None
        text = (
            without_checked_lines(answer.read_text(encoding="utf-8"))
            if answer.is_file()
            else ""
        )
        if not text:
            said = (out.stderr or out.stdout).strip().splitlines()
            tail = f": {said[-1]}" if said else ""
            raise DraftProblem(
                f"The model gave no prompt (agent-cli exit {out.returncode}){tail}"
            )
        return text
    finally:
        shutil.rmtree(work, ignore_errors=True)
