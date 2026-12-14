"""`python -m agent_board.flow serve <이름>` 은 흐름 인스턴스, `draft <폴더> <동사>` 는 흐름의 초안, 그 밖은 엔진 명령
(방 안의 `forge`).

먼저 파이썬 버전을 본다(엔진은 3.11+ 의 `tomllib` 를 쓴다). 엔진 모듈은 import 하는 순간 흐름(`FORGE_FLOW`)을
읽으므로 인스턴스를 띄울 때는 불러오지 않는다."""

import sys

from agent_board.flow_env import python_problem

problem = python_problem(sys.version_info)
if problem:
    sys.exit(problem)
if sys.argv[1:2] == ["serve"]:
    from agent_board.flow import serve

    serve.main(sys.argv[2:])
elif sys.argv[1:2] == ["draft"]:  # 흐름의 초안 — 흐름이 없어도 돈다
    from agent_board.flow import draft_page

    draft_page.main(sys.argv[2:])
elif sys.argv[1:2] == [
    "draft-set"
]:  # 만드는 방이 쓴 단계를 적는다(`forge draft-set`) — 흐름이 없어도
    from agent_board.flow import draft_page

    draft_page.draft_set(sys.argv[2:])
else:
    from agent_board.flow import flow

    flow.main()
