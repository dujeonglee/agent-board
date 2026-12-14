"""`python -m agent_board.flow serve <이름>` 은 흐름 인스턴스, 그 밖은 엔진 명령(방 안의 `forge`).

엔진 모듈은 import 하는 순간 흐름(`FORGE_FLOW`)을 읽으므로 인스턴스를 띄울 때는 불러오지 않는다."""

import sys

if sys.argv[1:2] == ["serve"]:
    from agent_board.flow import serve

    serve.main(sys.argv[2:])
else:
    from agent_board.flow import flow

    flow.main()
