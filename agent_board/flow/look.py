"""look — 흐름 화면들의 생김새 하나. 인스턴스의 흐름·건 화면과 보드의 초안 화면이 함께 쓴다(부수효과 없음).

승인된 시안(flow-prompt-only-prototype.html)의 생김새 — 흐린 바탕 위의 판(frame), 줄(bar), 칩(run·stop·you),
단계 열(사람 차례의 열은 노랗게), 결정 칸, 글 묶음(note), 초안의 단계 카드. 밝은·어두운 테마 둘 다.
"""

from __future__ import annotations

from html import escape

STYLE = """
:root { --bg:#f6f6f4; --panel:#ffffff; --fg:#1d1f23; --mute:#666c75; --line:#d8d8d2; --card:#efefeb;
  --accent:#0b62c4; --you:#fff3c9; --you-line:#c79a00; --ok:#1f7a3d; --bad:#c62828; --code:#f0efea; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#151618; --panel:#1e2023; --fg:#ecebe7; --mute:#9da3ac; --line:#383b40; --card:#26282c;
    --accent:#62a8ff; --you:#3b3100; --you-line:#e0b400; --ok:#58c27d; --bad:#ff6b63; --code:#25272b;
    color-scheme:dark; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--fg);
  font:14px/1.5 -apple-system, "Apple SD Gothic Neo", "Noto Sans KR", system-ui, sans-serif;
  padding-inline:16px; padding-block:16px 48px; }
main { max-width:1040px; margin:0 auto; display:flex; flex-direction:column; gap:14px; }
button { font:inherit; color:inherit; background:var(--panel); border:1px solid var(--line);
  border-radius:6px; padding:3px 10px; cursor:pointer; }
button:hover { border-color:var(--accent); }
button.primary { background:var(--accent); border-color:var(--accent); color:#fff; }
a { color:var(--accent); text-decoration:none; }
a:hover { text-decoration:underline; }
.mute { color:var(--mute); }
.crumbs { display:flex; flex-wrap:wrap; gap:6px; align-items:center; font-size:13px; }
.frame { background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:14px; min-width:0; }
.bar { display:flex; flex-wrap:wrap; gap:8px 12px; align-items:center; }
.bar h1 { font-size:18px; margin:0; overflow-wrap:anywhere; }
.bar form { margin:0; }
.chip { font-size:12px; border:1px solid var(--line); border-radius:10px; padding:0 7px; white-space:nowrap; }
.chip.run { color:var(--ok); border-color:var(--ok); }
.chip.stop { color:var(--mute); }
.chip.you { background:var(--you); border-color:var(--you-line); }
.sentence { margin:8px 0 0; }
.spacer { flex:1 1 auto; }
.cols { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
.col { flex:1 1 130px; min-width:0; background:var(--card); border:1px solid var(--line); border-radius:8px; padding:8px; }
.col.you { background:var(--you); border-color:var(--you-line); }
.col h2 { font-size:12px; margin:0 0 6px; display:flex; gap:6px; align-items:center; flex-wrap:wrap; }
.col ul { list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:6px; }
.col li { font-size:13px; overflow-wrap:anywhere; }
section { margin-top:16px; }
section > h2 { font-size:14px; margin:0 0 6px; }
pre { margin:6px 0; background:var(--code); border:1px solid var(--line); border-radius:6px; padding:8px;
  white-space:pre-wrap; overflow-wrap:anywhere; font:12.5px/1.5 ui-monospace, Menlo, monospace; }
.decide { display:flex; flex-direction:column; gap:8px; background:var(--you); border:1px solid var(--you-line);
  border-radius:8px; padding:10px; margin:0; }
.decide .btns { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
textarea { width:100%; min-height:58px; font:inherit; color:var(--fg); background:var(--panel);
  border:1px solid var(--line); border-radius:6px; padding:6px; }
.btns { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
input[type=text], select[name=branch] { font:inherit; color:var(--fg); background:var(--panel); border:1px solid var(--line);
  border-radius:6px; padding:3px 6px; }
input[type=text].bad { border-color:var(--bad); }
.err { color:var(--bad); font-size:13px; }
.note { border-left:3px solid var(--line); padding:2px 0 2px 10px; margin:8px 0; }
.note b { font-size:13px; }
.votes { border-collapse:collapse; margin:6px 0; font-size:13px; }
.votes th, .votes td { border-bottom:1px solid var(--line); padding:3px 14px 3px 0; text-align:left; }
details { border-top:1px solid var(--line); padding:5px 0; }
details summary { cursor:pointer; font-size:13px; }
/* 흐름 화면의 목표 — 접히면 처음 세 줄, 펼치면 전부. 글은 한 번만 싣는다 */
.goal { border:1px solid var(--line); border-radius:6px; background:var(--card); padding:6px 9px; margin-top:8px; }
.goal summary { list-style:none; display:flex; flex-direction:column; gap:2px; }
.goal summary::-webkit-details-marker { display:none; }
.goal .clip { display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:3; overflow:hidden;
  white-space:pre-wrap; overflow-wrap:anywhere; }
.goal[open] .clip { -webkit-line-clamp:none; }
.goal .more { color:var(--accent); font-size:12px; }
.goal .more span:last-child, .goal[open] .more span:first-child { display:none; }
.goal[open] .more span:last-child { display:inline; }
button:disabled { opacity:.45; cursor:default; border-color:var(--line); }
button.primary:disabled { background:var(--panel); color:var(--fg); }
button.on { border-color:var(--accent); color:var(--accent); font-weight:600; }
.okline { color:var(--ok); font-size:13px; }
/* 초안 화면(#draft) — 시안의 newflow: 칸은 폭을 채우고, 단계 카드·Model|You 버튼 묶음·갈 곳 체크 */
#draft textarea, #draft input[type=text], #draft select { width:100%; padding:6px; }
#draft textarea { min-height:84px; resize:vertical; }
#draft select { font:inherit; color:var(--fg); background:var(--panel); border:1px solid var(--line); border-radius:6px; }
/* 시작 화면(초안이 없을 때) — 줄마다 프리셋 하나, 고를 수 없는 줄은 흐리게 */
.preset { border:1px solid var(--line); border-radius:8px; padding:9px 11px; margin-top:8px; display:flex;
  flex-wrap:wrap; gap:4px 10px; align-items:center; min-width:0; }
.preset .what { flex:1 1 260px; min-width:0; display:flex; flex-direction:column; gap:2px; }
.preset .what b { overflow-wrap:anywhere; }
.preset .what span { font-size:13px; overflow-wrap:anywhere; white-space:pre-line; }
.preset.off .what { opacity:.55; }
.fields { display:flex; flex-wrap:wrap; gap:10px; }
.fields label { flex:1 1 220px; min-width:0; font-size:12px; color:var(--mute); display:flex; flex-direction:column; gap:3px; }
.steps { display:flex; flex-direction:column; gap:0; }
.step { border:1px solid var(--line); border-radius:8px; padding:10px; background:var(--card); display:flex;
  flex-direction:column; gap:8px; min-width:0; }
.step.you { background:var(--you); border-color:var(--you-line); }
.step .head { display:flex; flex-wrap:wrap; gap:6px 8px; align-items:center; }
.step .num { font-weight:600; font-variant-numeric:tabular-nums; min-width:18px; }
#draft .step .head input { flex:1 1 140px; width:auto; min-width:0; }
.seg { display:flex; }
.seg button { border-radius:0; }
.seg button:first-child { border-radius:6px 0 0 6px; }
.seg button:last-child { border-radius:0 6px 6px 0; margin-left:-1px; }
.down { align-self:center; color:var(--mute); line-height:1; padding:2px 0; }
.backs { display:flex; flex-wrap:wrap; gap:4px 12px; align-items:center; font-size:13px; }
.backs label { display:flex; gap:4px; align-items:center; white-space:nowrap; }
/* Wiki 화면(#wiki) — 왼쪽에 wiki 의 목록, 오른쪽에 고른 것 */
.wiki { display:flex; flex-wrap:wrap; gap:16px; }
.wiki > nav { flex:1 1 170px; display:flex; flex-direction:column; gap:4px; }
.wiki > div { flex:5 1 420px; min-width:0; }
.wiki .item { display:flex; justify-content:space-between; gap:8px; padding:5px 10px; color:var(--fg);
  border:1px solid var(--line); border-radius:6px; }
.wiki .item.on { border-color:var(--accent); font-weight:600; }
.wiki .item span { overflow-wrap:anywhere; }
.wiki select { font:inherit; color:var(--fg); background:var(--panel); border:1px solid var(--line);
  border-radius:6px; padding:3px 6px; max-width:100%; }
.wiki .check { list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:4px; }
.wiki .check li { border-left:3px solid var(--line); padding:3px 10px; overflow-wrap:anywhere; }
.wiki .check .fix { background:var(--you); border-color:var(--you-line); }
.md { overflow-wrap:anywhere; }
.md h1, .md h2, .md h3, .md h4 { font-size:15px; margin:12px 0 4px; }
.md h1 { font-size:17px; }
.md code { background:var(--code); border-radius:3px; padding:0 4px; font:12.5px ui-monospace, Menlo, monospace; }
.md pre code { padding:0; }
.md table { display:block; overflow-x:auto; border-collapse:collapse; }
.md th, .md td { border:1px solid var(--line); padding:3px 8px; text-align:left; }
.md .dead { color:var(--mute); text-decoration:underline dotted; }
.md .diagram { overflow-x:auto; margin:6px 0; }
"""


def page(title: str, crumbs: str, body: str, script: str) -> str:
    """시안의 판 하나 — ``script`` 는 화면마다 자기 것(흐름 화면은 몇 초마다 다시 그리기, 초안 화면은 그리는 스크립트)."""
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{STYLE}</style></head>"
        f"<body><main><div class='crumbs'>{crumbs}</div>"
        f"<div class='frame'>{body}</div></main>{script}</body></html>"
    )
