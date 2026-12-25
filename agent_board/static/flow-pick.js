// 흐름의 모델 단계가 쓰는 모델 줄(`models`)의 칸 — 새 흐름 화면(flow-new.js)과 흐름 고치기 화면(flow-modify.js)이 함께 쓴다.
// 줄마다 서버·모델·사고, 줄이 둘 이상이면 참가자 이름(자리 순서 A·B…)·관점(angle)·빼기와 끝내는 법(`ends`)이 붙는다.
// 고를 수 있는 것은 서버마다 방언이 정해진 모델(새 방 폼과 같은 출처 /api/endpoints·/api/models), 기본은 보드의 기본
// 서버의 기본 모델.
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
          ? `<button data-model-del ${at(k)} aria-label="Remove model ${entrant(k)}">✕</button>` +
            `<input type="text" data-angle ${at(k)} style="flex:1 1 100%" value="${esc(m.angle || "")}" aria-label="Angle for ${entrant(k)}" placeholder="Angle — what ${entrant(k)} looks for">`
          : "") +
        "</div>"
    );
    return (
      lines.join("") +
      `<div class="btns"><button data-model-add data-step="${i}"${s.models.length >= 26 ? " disabled" : ""}>+ Add model</button>` +
      (several
        ? '<span style="font-size:13px">Ends by: Merge</span><span class="mute" style="font-size:12px">Each model sends its own text; when every one has sent, all of it goes on together.</span>'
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
    }
    // 모델이 하나면 끝내는 법도 관점도 없다
    if (s.models.length > 1) s.ends = "merge";
    else {
      delete s.ends;
      s.models.forEach((x) => delete x.angle);
    }
  }

  return { esc, load, pickList, options, picker, edit, entrant, def: () => DEFAULT };
})();
