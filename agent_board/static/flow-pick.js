// 흐름의 모델 단계가 쓰는 서버·모델 고르기 — 새 흐름 화면(flow-new.js)과 흐름 고치기 화면(flow-modify.js)이 함께 쓴다.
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
  function picker(s, i) {
    return (
      '<label class="mute" style="font-size:12px;display:flex;flex-wrap:wrap;gap:6px;align-items:center">Server · model' +
      `<select data-pick="${i}" style="width:auto;flex:1 1 200px;min-width:0">${options(s)}</select>` +
      `<span style="display:flex;gap:4px;align-items:center"><input type="checkbox" data-think="${i}"${s.thinking === "on" ? " checked" : ""}>Thinking</span></label>`
    );
  }

  return { esc, load, pickList, options, picker, def: () => DEFAULT };
})();
