"""`python -m agent_board.flow serve <이름>` 은 흐름 인스턴스, 그 밖은 엔진 명령(방 안의 `flow`).

엔진 모듈은 import 하는 순간 흐름(`FLOW_NAME`)을 읽으므로 인스턴스를 띄울 때는 불러오지 않는다."""

import sys

from agent_board import osdep

# 표준 입출력을 먼저 UTF-8 로(Windows — POSIX 는 아무것도 하지 않는다). 부르는 쪽(보드·흐름 인스턴스)은
# 이 출력을 `osdep.TEXT_ENCODING` 으로 읽는다
osdep.utf8_stdio()

if sys.argv[1:2] == ["serve"]:
    from agent_board.flow import serve

    serve.main(sys.argv[2:])
else:
    from agent_board.flow import flow

    flow.main()
