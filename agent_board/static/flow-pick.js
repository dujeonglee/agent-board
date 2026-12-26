// 흐름의 모델 단계가 쓰는 모델 줄(`models`)의 칸 — 새 흐름 화면(flow-new.js)과 흐름 고치기 화면(flow-modify.js)이 함께 쓴다.
// 줄마다 서버·모델·사고, 줄이 둘 이상이면 참가자 이름(자리 순서 A·B…)·빼기와 끝내는 법(`ends` — 머지면 줄마다 관점 `angle`, 투표면 바퀴의 상한 `rounds`)이
// 붙는다. 흐름의 `ask`, 감사 모델(`auditor`), 서버마다 동시에 일하는 방의 수(`at_once`)의 칸도 여기 있다.
// 고를 수 있는 것은 서버마다 방언이 정해진 모델(새 방 폼과 같은 출처 /api/endpoints·/api/models), 기본은 보드의 기본
// 서버의 기본 모델(새 일 폼 flow-task.js 도 폴더로 만드는 글에 그것을 쓴다).
window.FlowPick = (function () {
  "use strict";
  const CHOICES = []; // [{endpoint, model}]
  let DEFAULT = { endpoint: "", model: "" };

  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  }

  // 서버·모델 목록을 한 번 읽는다
  async function load() {
    const servers = await fetch("/api/endpoints")
      .then((r) => (r.ok ? r.json() : { default: null, servers: [] }))
      .catch(() => ({ default: null, servers: [] }));
    for (const sv of servers.servers) {
      const models = await fetch("/api/models?endpoint=" + encodeURIComponent(sv.name))
        .then((r) => (r.ok ? r.json() : []))
        .catch(() => []);
      models.filter((m) => m.dialect).forEach((m) => CHOICES.push({ endpoint: sv.name, model: m.id }));
    }
    const home = servers.servers.find((sv) => sv.name === servers.default);
    const mine = CHOICES.filter((c) => c.endpoint === servers.default);
    DEFAULT = mine.find((c) => home && c.model === home.default_model) || mine[0] || CHOICES[0] || DEFAULT;
  }

  // 고를 수 있는 서버·모델 — 저장된 값이 목록에 없으면(서버가 지워졌다) 그것을 맨 앞에 둔다(몰래 바꾸지 않는다)
  function pickList(s) {
    const here = CHOICES.some((c) => c.endpoint === s.endpoint && c.model === s.model);
    return here || !s.model ? CHOICES : [{ endpoint: s.endpoint, model: s.model }].concat(CHOICES);
  }
  function options(s) {
    const opts = pickList(s).map(
      (c, k) =>
        `<option value="${k}"${c.endpoint === s.endpoint && c.model === s.model ? " selected" : ""}>${esc(c.endpoint + " · " + c.model)}</option>`
    );
    if (!opts.length) opts.push('<option value="">No model — set one in ⚙ admin</option>');
    return opts.join("");
  }
  const entrant = (k) => String.fromCharCode(65 + k); // definition.entrants 와 같은 이름

  const ROUNDS = 10; // definition.ROUNDS — 바퀴의 상한이자 기본값
  function ends(s, i, value, label) {
    return `<label><input type="radio" name="ends-${i}" data-ends data-step="${i}" value="${value}"${s.ends === value ? " checked" : ""}>${label}</label>`;
  }

  // 단계 i 의 모델 줄들과 `+ Add model`
  function picker(s, i) {
    const several = s.models.length > 1;
    const at = (k) => `data-step="${i}" data-line="${k}"`;
    const lines = s.models.map(
      (m, k) =>
        `<div data-model-line="${k}" style="display:flex;flex-wrap:wrap;gap:6px;align-items:center">` +
        (several ? `<span class="num">${entrant(k)}</span>` : "") +
        '<label class="mute" style="flex:1 1 200px;min-width:0;font-size:12px;display:flex;flex-wrap:wrap;gap:6px;align-items:center">Server · model' +
        `<select data-pick="${i}" ${at(k)} style="width:auto;flex:1 1 200px;min-width:0">${options(m)}</select>` +
        `<span style="display:flex;gap:4px;align-items:center"><input type="checkbox" data-think="${i}" ${at(k)}${m.thinking === "on" ? " checked" : ""}>Thinking</span></label>` +
        (several
          ? `<button data-model-del ${at(k)} aria-label="Remove model ${entrant(k)}">✕</button>`
          : "") +
        (s.ends === "merge"
          ? `<input type="text" data-angle ${at(k)} style="flex:1 1 100%" value="${esc(m.angle || "")}" aria-label="Angle for ${entrant(k)}" placeholder="Angle — what ${entrant(k)} looks for">`
          : "") +
        "</div>"
    );
    return (
      lines.join("") +
      `<div class="btns"><button data-model-add data-step="${i}"${s.models.length >= 26 ? " disabled" : ""}>+ Add model</button>` +
      (several
        ? `<span style="font-size:13px">Ends by: ${ends(s, i, "merge", "Merge")} ${ends(s, i, "vote", "Vote")}</span>` +
          (s.ends === "vote"
            ? `<label style="font-size:13px">Rounds <input type="number" data-rounds data-step="${i}" min="1" max="${ROUNDS}" value="${esc(s.rounds ?? ROUNDS)}" style="width:56px"></label>` +
              '<span class="mute" style="font-size:12px">Each round runs every model twice.</span>' +
              '<span class="mute" style="font-size:12px">In a round every model sends its result, then votes; when every vote is for the same result, that one goes on.</span>'
            : '<span class="mute" style="font-size:12px">Each model sends its own text; when every one has sent, all of it goes on together.</span>')
        : "") +
      "</div>"
    );
  }

  // 모델 줄의 칸 하나(input·change·click 의 대상 ``t``)의 고침을 ``steps`` 에 옮긴다 — 다시 그리는 것은 부르는 쪽
  function edit(steps, t) {
    const s = steps[+t.dataset.step];
    const m = s.models[+t.dataset.line];
    if (t.dataset.angle !== undefined) {
      m.angle = t.value;
    } else if (t.dataset.pick) {
      const c = pickList(m)[+t.value];
      if (c) Object.assign(m, { endpoint: c.endpoint, model: c.model });
    } else if (t.dataset.think) {
      m.thinking = t.checked ? "on" : "off";
    } else if (t.dataset.modelAdd !== undefined) {
      const { endpoint, model, thinking } = s.models[s.models.length - 1] || { ...DEFAULT, thinking: "off" };
      s.models.push({ endpoint, model, thinking });
    } else if (t.dataset.modelDel !== undefined) {
      s.models.splice(+t.dataset.line, 1);
    } else if (t.dataset.ends !== undefined) {
      s.ends = t.value;
    } else if (t.dataset.rounds !== undefined) {
      s.rounds = Number(t.value);
    }
    // 모델이 하나면 끝내는 법이 없다. 관점은 머지에만, 바퀴는 투표에만 있다
    if (s.models.length > 1) s.ends = s.ends || "merge";
    else delete s.ends;
    if (s.ends !== "merge") s.models.forEach((x) => delete x.angle);
    if (s.ends !== "vote") delete s.rounds;
  }

  // 흐름 F 의 방이 사람에게 물을 수 있는가 — 끄면 정의에 열쇠가 없다
  function askBox(F) {
    return (
      `<section><label style="display:flex;gap:6px;align-items:center"><input type="checkbox" data-ask${F.ask ? " checked" : ""}>Rooms may ask you questions</label>` +
      '<p class="mute" style="margin:8px 0 0;font-size:13px">Off: a room cannot ask you; it picks a reasonable default, goes on, and says what it assumed.</p></section>'
    );
  }

  // 그 칸(change 의 대상 ``t``)이면 고침을 F 에 옮긴다 → 그 칸이었는가
  function editAsk(F, t) {
    if (t.dataset.ask === undefined) return false;
    if (t.checked) F.ask = true;
    else delete F.ask;
    return true;
  }

  // 흐름 F 의 감사 모델 — 고르지 않으면 정의에 열쇠가 없다
  function auditorPicker(F, name) {
    const a = F.auditor;
    return (
      '<section><h2>Auditor</h2><div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center">' +
      `<select data-auditor aria-label="Auditor" style="width:auto;flex:1 1 200px;min-width:0"><option value="">No auditor</option>${a || CHOICES.length ? options(a || {}) : ""}</select>` +
      `<label style="display:flex;gap:4px;align-items:center;font-size:12px"><input type="checkbox" data-auditor-think${a ? "" : " disabled"}${a && a.thinking === "on" ? " checked" : ""}>Thinking</label></div>` +
      '<p class="mute" style="margin:8px 0 0;font-size:13px">After each of your decisions the auditor reads the records and writes a better version of this flow as the preset ' +
      `${esc(name || "<name>")}-audit. The flow itself does not change.</p></section>`
    );
  }

  // 감사 모델의 칸(change 의 대상 ``t``)이면 그 고침을 F 에 옮긴다 → 그 칸이었는가
  function editAuditor(F, t) {
    if (t.dataset.auditor !== undefined) {
      const c = t.value === "" ? null : pickList(F.auditor || {})[+t.value];
      if (c) F.auditor = { endpoint: c.endpoint, model: c.model, thinking: (F.auditor || {}).thinking || "off" };
      else delete F.auditor;
    } else if (t.dataset.auditorThink !== undefined) {
      F.auditor.thinking = t.checked ? "on" : "off";
    } else return false;
    return true;
  }

  // 흐름 F 의 방과 감사가 쓰는 서버마다 `at_once` — 1 이면 정의에 없고, 하나도 없으면 열쇠가 없다
  const atOnce = (F, server) => (F.at_once || {})[server] ?? 1;
  function atOnceBox(F) {
    const lines = F.steps.filter((s) => s.by !== "human").flatMap((s) => s.models);
    const servers = new Set([...lines, F.auditor].map((m) => m && m.endpoint).filter(Boolean));
    const row = (sv) =>
      `<label style="display:flex;gap:6px;align-items:center;font-size:13px">${esc(sv)}` +
      `<input type="number" data-at-once="${esc(sv)}" aria-label="Rooms at once on ${esc(sv)}" min="1" value="${esc(atOnce(F, sv))}" style="width:56px"></label>`;
    return (
      `<section><h2>Rooms at once</h2><div style="display:flex;flex-wrap:wrap;gap:6px 16px">${[...servers].map(row).join("")}</div>` +
      '<p class="mute" style="margin:8px 0 0;font-size:13px">How many rooms of this flow may work on a server at the same time. The auditor counts as one. ' +
      "This matters when a step has several models or the flow has an auditor; the flow still does one task at a time. " +
      "Raise it only if the server can run that many models at once.</p></section>"
    );
  }

  // 그 칸(input 의 대상 ``t``)이면 고침을 F 에 옮긴다 → 그 칸이었는가
  function editAtOnce(F, t) {
    const server = t.dataset.atOnce;
    if (server === undefined) return false;
    const { [server]: _was, ...rest } = F.at_once || {};
    if (Number(t.value) !== 1) rest[server] = Number(t.value);
    if (Object.keys(rest).length) F.at_once = rest;
    else delete F.at_once;
    return true;
  }

  return { esc, load, askBox, editAsk, auditorPicker, editAuditor, atOnce, atOnceBox, editAtOnce, pickList, options, picker, edit, entrant, def: () => DEFAULT };
})();
