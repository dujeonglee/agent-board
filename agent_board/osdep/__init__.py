"""OS 마다 다른 일의 한 자리 — **그 밖의 코드는 OS 를 묻지 않는다**.

이 모듈 밖에서는 OS 고유 모듈(``fcntl`` 등)을 import 하지 않고, 여기 이름만 부른다. 구현은 둘 — `posix`(Linux·macOS,
옮겨 오기 전 자리의 코드를 문장 그대로 옮긴 것)와 `windows` — 이고, 어느 것을 쓸지는 아래 한 줄이 고른다(OS 를 묻는
유일한 자리). 두 구현은 같은 이름·같은 인자 모양을 갖는다(`tests/test_osdep_parity.py`). 정책(문구·유예)은 부르는 쪽에
남는다 — 여기는 OS 가 하는 한 동작만 맡는다. ``agent_board`` 의 다른 모듈을 import 하지 않는다. agent-cli 의
``agent_cli.osdep`` 과 같은 규칙이지만 따로다 — 보드는 agent-cli 없이도 돈다.
"""

import sys

if sys.platform == "win32":
    from agent_board.osdep.windows import (
        TEXT_ENCODING,
        console_note,
        copy_link,
        copy_tree,
        group_popen_kwargs,
        is_link,
        kill,
        on_terminate,
        pid_alive,
        prepare_listener,
        read_link,
        remove_tree,
        replace,
        spawned,
        terminate,
        try_lock,
        utf8_stdio,
    )
else:
    from agent_board.osdep.posix import (
        TEXT_ENCODING,
        console_note,
        copy_link,
        copy_tree,
        group_popen_kwargs,
        is_link,
        kill,
        on_terminate,
        pid_alive,
        prepare_listener,
        read_link,
        remove_tree,
        replace,
        spawned,
        terminate,
        try_lock,
        utf8_stdio,
    )

__all__ = [
    "TEXT_ENCODING",
    "console_note",
    "copy_link",
    "copy_tree",
    "group_popen_kwargs",
    "is_link",
    "kill",
    "on_terminate",
    "pid_alive",
    "prepare_listener",
    "read_link",
    "remove_tree",
    "replace",
    "spawned",
    "terminate",
    "try_lock",
    "utf8_stdio",
]
