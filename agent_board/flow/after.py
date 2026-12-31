"""after — 사람의 결정 뒤에 흐름이 자기 스레드에서 하는 일(wiki 정리 `tidy`, 감사 `audit`, 목표의 다음 일 `goal`)을 띄우고 멈추고 닫는다. 한 종류에 한 번에 하나.

- 언제 도는가는 인스턴스의 바퀴(`serve.Instance.dispatch`)가 정한다: ``wants()`` 가 서버의 이름을 주고 그 서버에 자리가 있으면
  ``start()``. 도는 동안 ``server`` 가 그 이름이라, 바퀴가 방 하나처럼 자리 하나로 센다.
- 도중에 끝낸 일은 아무것도 적지 않는다(Start 뒤에 다시 한다) — ``work`` 가 ``halt`` 를 보고 지킨다.
"""

from __future__ import annotations

import threading
from collections.abc import Callable


class After:
    """``done`` 은 끝난 뒤에 부른다(바퀴를 깨운다)."""

    def __init__(self, done: Callable[[], object]) -> None:
        self.done = done
        self.server = ""  # 도는 동안 그 모델의 서버
        self.halt = threading.Event()  # 도는 것을 멈춘다 — 매번 새것
        self.thread: threading.Thread | None = None
        # 바퀴의 `launch` 와 메인 스레드의 `close` 가 겹친다 — 닫힌 뒤에는 시작하지 않는다
        self.lock = threading.Lock()
        self.closed = False

    def wants(self) -> str:
        """할 일이 있으면 그 모델의 서버, 없으면 ""."""
        raise NotImplementedError

    def work(self, *args) -> None:
        """한 번 하고 적는다 — 자기 스레드에서."""
        raise NotImplementedError

    def launch(self, server: str, *args) -> None:
        with self.lock:
            if self.closed:
                return
            self.halt = threading.Event()
            self.server = server
            self.thread = threading.Thread(target=self._run, args=args, daemon=True)
            self.thread.start()

    def _run(self, *args) -> None:
        try:
            self.work(*args)
        finally:
            self.server = ""
            self.done()

    def stop(self) -> None:
        """도는 것을 끝낸다. 임시 폴더까지 지운 뒤에 돌아온다."""
        if self.server:
            self.halt.set()
            self.thread.join()

    def close(self) -> None:
        """인스턴스가 끝난다 — 바퀴가 그 뒤에 새로 시작하지 못하게 하고, 도는 것에 멈추라고 한다. 끝나기는 :meth:`stop` 이 기다린다."""
        with self.lock:
            self.closed = True
        self.halt.set()
