"""흐름 인스턴스가 스스로 끝나는 길 (Windows 4단계 묶음 1 — 지금 값 고정).

흐름 폴더의 ``flow.json`` 이 사라지면 인스턴스는 한 줄을 찍고 끝난다 — 종료 코드 0, ``serve.json`` 은 지워진다.
끝내는 방법(신호든 정상 경로든)이 바뀌어도 이 결과는 같아야 한다.
"""

from __future__ import annotations

from test_flow_engine import Bench
from test_flow_serve import Serve


def test_a_gone_flow_json_ends_the_instance_with_0_a_line_and_no_serve_json(tmp_path):
    bench = Bench(tmp_path)
    serve = Serve(bench)
    (bench.dir / "flow.json").unlink()
    try:
        serve.call("POST", "/start")  # 바퀴를 깨운다 — 다음 바퀴가 본다
    except OSError:
        pass  # 바퀴가 먼저 보고 서버를 멈췄다 — 요청이 끊겨도 아래 결과는 같다
    out, _ = serve.proc.communicate(timeout=15)
    assert serve.proc.returncode == 0
    assert "flow.json is gone; ending" in out
    assert not (bench.dir / "serve.json").exists()
