"""agent_board.flow — 흐름 엔진(실험 기능). 보드가 흐름마다 인스턴스를 띄우고 비춘다.

- `python -m agent_board.flow <명령…>` 이 엔진 명령(방 안에서는 `flow`), `python -m agent_board.flow serve <이름>
  --port N --board URL --base-path /f/<이름>` 이 흐름 인스턴스(배차·화면) — 보드가 띄운다.
- 흐름 하나의 데이터는 `<보드 데이터 폴더>/flows/<이름>/` — `flow.json`(이름·rules·단계), `shared/`(공용 폴더 —
  모든 단계·모든 건이 함께 쓰고 건이 닫혀도 남는다), `state/`(장부·스위치·감사의 자리), `serve.json`(인스턴스가 떠 있는 동안).
- 흐름의 정의 판정·갈 곳·그림은 `definition` — 부수효과가 없어 보드·엔진·인스턴스가 함께 import 한다.
  `flow`(엔진)는 import 하는 순간 흐름을 읽으므로 보드는 불러오지 않는다.
- 감사(`audit`)는 사람의 결정 뒤에 기록을 읽혀 고친 정의를 프리셋으로 쓴다 — 인스턴스가 돌린다.
- 방의 환경 이름은 `agent_board.flow_env` (보드와 함께 쓴다).
"""
