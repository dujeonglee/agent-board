// agent-board — vanilla JS client.
// Lists posts, creates new ones, opens (→ spawn-or-attach + redirect),
// toggles force-active, deletes. All over /api/posts*.
(function () {
  const $posts = document.getElementById("posts");
  const $flows = document.getElementById("flows");
  const $topic = document.getElementById("new-topic");
  const $model = document.getElementById("new-model");
  const $endpoint = document.getElementById("new-endpoint");
  const $noServer = document.getElementById("new-no-server");
  const $create = document.getElementById("new-create");
  const $newAdv = document.getElementById("new-adv");
  const $newKnobs = document.getElementById("new-knobs");
  const $sameTab = document.getElementById("same-tab");
  const $newFlow = document.getElementById("new-flow");

  // "open in current page" preference persists across reloads (default: new tab)
  $sameTab.checked = localStorage.getItem("agentboard_same_tab") === "1";
  $sameTab.addEventListener("change", () =>
    localStorage.setItem("agentboard_same_tab", $sameTab.checked ? "1" : "0")
  );

  // 모델 서버 (v1.48.0) — 저장된 서버들(`/api/endpoints`: 이름·호스트·기본·기본 모델). 방은
  // 생성 폼에서 서버를 하나 고르고 그 이름을 기억한다. 모델 선택지는 그 서버의 것이다.
  let SERVERS = { default: null, servers: [] };
  // 서버 이름 → 방언(dialect) 바인딩이 있는 모델들 — 방 쪽 선택지는 이것뿐이다 (v1.33.0,
  // agent-cli v10.3.0 짝: 바인딩 없는 모델은 agent-cli 가 부트에서 거부한다).
  // 어드민(⚙)은 설정하는 곳이라 전부 보여 준다.
  const BOUND_BY_SERVER = new Map();
  const adminLink = (server, mid) =>
    `<a href="/admin#server=${encodeURIComponent(server || "")}&model=${encodeURIComponent(mid)}" title="Set this model's dialect in admin">⚙ Set up</a>`;
  // 서버 게이트의 거절(detail {reason, …, message}) → 사람 문장. 문장은 보드(app.refusal_detail)가 만든다 —
  // 흐름의 문장도 같은 것을 쓴다. 400(생성·변경)/409(열기·재실행) 공용.
  function modelProblemText(detail) {
    return detail && typeof detail === "object" && detail.message ? detail.message : null;
  }

  // ── 노브 (v1.36.0, agent-cli ≥ 10.45.0 `agent-cli knobs --json`) ─────────
  // 보드는 노브 이름·플래그를 모른다: 표(SPEC)가 폼의 컨트롤·카드의 라벨·단위를
  // 준다. 입력은 **새 글/복제 폼 한 번**뿐 — 만든 뒤에는 방 안의 칩에서 바꾸고,
  // 보드는 방이 보고한 값(status.json knobs)을 거울처럼 보여 주기만 한다.
  let SPEC = { full: false, knobs: [] };
  const knobLabel = (k) => ((k.ui && k.ui.icon) ? k.ui.icon + " " : "") + k.label;
  const knobChoiceLabel = (k, v) =>
    (k.ui && k.ui.choice_labels && k.ui.choice_labels[v]) || v;
  const formKnobs = () => SPEC.knobs.filter((k) => k.name !== "model");

  async function loadSpec() {
    try {
      const d = await fetch("/api/knobs/spec").then((r) => (r.ok ? r.json() : null));
      if (d && Array.isArray(d.knobs)) SPEC = d;
    } catch (_e) {
      /* 구버전 보드/agent-cli — 폼 없음 */
    }
  }

  // 폼 한 벌 — 새 글·복제가 같은 함수로 그린다. 값 비움 = agent-cli 기본값.
  function knobForm(container, values) {
    container.innerHTML = "";
    values = values || {};
    formKnobs().forEach((k) => {
      const row = document.createElement("label");
      row.className = "kf-row";
      row.title = k.help || "";
      const name = document.createElement("span");
      name.className = "kf-name";
      name.textContent = knobLabel(k);
      row.appendChild(name);
      let ctl;
      if (k.kind === "choice" || k.kind === "bool") {
        ctl = document.createElement("select");
        const opts = k.kind === "bool" ? ["on", "off"] : k.choices || [];
        const def = document.createElement("option");
        def.value = "";
        def.textContent = k.default === null || k.default === undefined
          ? "(default)"
          : `(default — ${k.kind === "bool" ? (k.default ? "on" : "off") : knobChoiceLabel(k, k.default)})`;
        ctl.appendChild(def);
        opts.forEach((v) => {
          const o = document.createElement("option");
          o.value = v;
          o.textContent = k.kind === "bool" ? (v === "on" ? "on" : "off") : knobChoiceLabel(k, v);
          ctl.appendChild(o);
        });
        const cur = values[k.name];
        ctl.value = cur === undefined || cur === null ? "" : k.kind === "bool" ? (cur ? "on" : "off") : String(cur);
      } else {
        ctl = document.createElement("input");
        ctl.type = "text";
        ctl.placeholder = k.default === null || k.default === undefined ? "(default)" : String(k.default);
        const cur = values[k.name];
        ctl.value = cur === undefined || cur === null ? "" : String(cur);
        if (k.name === "wiki") ctl.setAttribute("list", "wiki-names");
      }
      ctl.dataset.knob = k.name;
      ctl.dataset.kind = k.kind;
      row.appendChild(ctl);
      if (k.ui && k.ui.unit) {
        const u = document.createElement("span");
        u.className = "kf-unit";
        u.textContent = k.ui.unit;
        row.appendChild(u);
      }
      container.appendChild(row);
    });
  }

  function readKnobForm(container) {
    const out = {};
    container.querySelectorAll("[data-knob]").forEach((ctl) => {
      const v = ctl.value.trim();
      if (!v) return;
      out[ctl.dataset.knob] = ctl.dataset.kind === "bool" ? v === "on" : v;
    });
    return out;
  }

  // 새 글 폼의 시작값 — 기본값에, 마지막에 만든 글의 wiki (v1.77.0). 비우고 만들었으면 다음에도 비어 있다.
  const WIKI_KEY = "agentboard_wiki";
  function newKnobs() {
    const wiki = localStorage.getItem(WIKI_KEY);
    return wiki ? { wiki } : {};
  }

  function wireAdvToggle(btn, panel) {
    btn.addEventListener("click", () => {
      panel.hidden = !panel.hidden;
      btn.setAttribute("aria-expanded", String(!panel.hidden));
    });
  }

  // 카드: 🤖 모델 칩 + 기본과 다른 노브 칩. 값은 방이 보고한 것(저장값과 같다).
  function knobChips(p) {
    const knobs = p.knobs || {};
    const parts = [];
    SPEC.knobs.forEach((k) => {
      if (k.name === "model") return;
      const v = knobs[k.name];
      if (v === undefined || v === null || v === k.default) return;
      const shown =
        k.kind === "bool" ? (v ? "on" : "off") : k.kind === "list" ? `${v.split(",").length} off` : knobChoiceLabel(k, String(v));
      const icon = (k.ui && k.ui.icon) || "⚙";
      parts.push(
        `<span class="knob-chip" title="${esc(k.label)}: ${esc(k.kind === "list" ? `${v.split(",").join(", ")} off` : String(shown))}">${icon} ${esc(String(shown))}</span>`
      );
    });
    return parts.join("");
  }

  const openPanels = new Set(); // SSE 재렌더에도 펼쳐 둔 패널을 기억

  // 읽기 전용 패널 — 표의 모든 노브와 지금 값("(기본)" = 저장 안 됨).
  function knobPanel(p) {
    if (!SPEC.full) return "";
    const knobs = p.knobs || {};
    const up = p.status === "running" || p.status === "working";
    const rows = SPEC.knobs.map((k) => {
      const v = knobs[k.name];
      const shown =
        v === undefined || v === null || (v === "" && k.kind === "text")
          ? "(default)"
          : k.kind === "bool"
            ? (v ? "on" : "off")
            : k.kind === "list"
              ? v ? `off: ${v.split(",").join(", ")}` : "none off"
              : knobChoiceLabel(k, String(v));
      return `<div class="kp-row"><span class="kp-name" title="${esc(k.help || "")}">${esc(knobLabel(k))}</span><span class="kp-val">${esc(String(shown))}</span><span class="kp-unit">${esc((k.ui && k.ui.unit) || "")}</span></div>`;
    });
    const note = up
      ? "Values reported by the room — change them from the chips inside."
      : "Values for the next open — open the room and change them from the chips.";
    return `<div class="knob-panel"${openPanels.has(p.post_id) ? "" : " hidden"}><div class="kp-head"><span>⚙ Knobs</span><span class="kp-note">${note}</span></div>${rows.join("")}</div>`;
  }

  // 헤더 버전 표시 — board 자신 + board 가 spawn 하는 agent-cli 바이너리.
  // cli 부재/미인식이면 board 만. 서버 값은 x.y.z 정규식으로 뽑은 것이라
  // textContent 로만 넣는다(마크업 주입 없음).
  fetch("/api/version")
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => {
      const el = document.getElementById("version");
      if (!d || !el) return;
      el.textContent = "v" + d.board + (d.cli ? "  ·  cli " + d.cli : "");
    })
    .catch(() => {});

  // ── 같은 주소의 탭들 (BroadcastChannel) ─────────────────
  // 방 탭(agent-cli)과 보드 탭이 한 채널에서 두 가지를 말한다: 탭이 열렸다(`open` — 숨어 있던 보드 탭은 스트림을
  // 놓는다, 아래 connectEvents 뒤)와, 어느 방이 떠 있나(`ping` → 방 탭의 `pong`, path).
  const TAB_CHANNEL = "agentcli_tab_presence";
  // pong 을 기다리는 시간. window.open 앞에서 도는 지연이라 작게 둔다 — 같은 브라우저 안의 전달이라 유휴 탭은
  // ~5ms 에 답한다.
  const PONG_WAIT_MS = 100;

  // 지금 떠 있는 방 탭들의 path — "이 글의 탭이 이미 있나" 판정용. 살아 있는 탭만 답한다.
  function openRoomPaths() {
    return new Promise((resolve) => {
      if (typeof BroadcastChannel === "undefined") {
        resolve([]);
        return;
      }
      const ch = new BroadcastChannel(TAB_CHANNEL);
      const nonce = String(Date.now()) + Math.random();
      const paths = [];
      ch.addEventListener("message", (e) => {
        const d = e.data || {};
        if (d.type === "pong" && d.nonce === nonce) paths.push(d.path || "");
      });
      ch.postMessage({ type: "ping", nonce });
      setTimeout(() => {
        ch.close();
        resolve(paths);
      }, PONG_WAIT_MS);
    });
  }

  // 새 글·복제 폼의 서버 <select> — 기본 서버가 먼저 골라진다. 서버가 없으면 안내 + 비활성.
  function fillServerPicker(sel, preferred) {
    sel.innerHTML = "";
    if (!SERVERS.servers.length) {
      const o = document.createElement("option");
      o.value = "";
      o.textContent = "⚠ No server";
      sel.appendChild(o);
      sel.disabled = true;
      return;
    }
    sel.disabled = false;
    SERVERS.servers.forEach((sv) => {
      const o = document.createElement("option");
      o.value = sv.name;
      o.textContent = sv.name + (sv.default ? " (default)" : "");
      o.title = sv.host;
      sel.appendChild(o);
    });
    const names = SERVERS.servers.map((sv) => sv.name);
    sel.value = names.includes(preferred) ? preferred : SERVERS.default || names[0];
  }

  // 그 서버의 바인딩 있는 모델들 — 한 번 읽어 둔다(load() 가 비운다).
  async function boundModels(server) {
    if (!server) return [];
    if (!BOUND_BY_SERVER.has(server)) {
      const models = await fetch("/api/models?endpoint=" + encodeURIComponent(server))
        .then((r) => (r.ok ? r.json() : []))
        .catch(() => []);
      BOUND_BY_SERVER.set(server, models.filter((m) => m.dialect));
    }
    return BOUND_BY_SERVER.get(server);
  }

  // 새 글·복제 폼의 모델 <select> 채우기 — 그 서버의 바인딩 있는 모델만, "(기본)" 없음.
  // 고른 값이 없으면 그 서버의 기본 모델을 미리 고른다(하나뿐이면 그것). 없으면 안내 + 비활성.
  async function fillModelPicker(sel, server, preferred) {
    const bound = await boundModels(server);
    sel.innerHTML = "";
    if (!bound.length) {
      const o = document.createElement("option");
      o.value = "";
      o.textContent = server
        ? "⚠ No model on this server has a dialect — set one in ⚙ admin"
        : "⚠ No model server — add one in ⚙ admin";
      sel.appendChild(o);
      sel.disabled = true;
      return;
    }
    sel.disabled = false;
    if (bound.length > 1) {
      const o = document.createElement("option");
      o.value = "";
      o.textContent = "— pick a model —";
      sel.appendChild(o);
    }
    bound.forEach((m) => {
      const o = document.createElement("option");
      o.value = m.id;
      o.textContent = m.provider ? `${m.id} (${m.provider})` : m.id;
      sel.appendChild(o);
    });
    const sv = SERVERS.servers.find((x) => x.name === server);
    const has = (id) => id && bound.some((m) => m.id === id);
    sel.value = has(preferred)
      ? preferred
      : has(sv && sv.default_model)
        ? sv.default_model
        : bound.length === 1
          ? bound[0].id
          : "";
  }

  async function loadModels() {
    const [servers, wikis] = await Promise.all([
      fetch("/api/endpoints").then((r) => (r.ok ? r.json() : { default: null, servers: [] })),
      fetch("/api/wikis").then((r) => (r.ok ? r.json() : [])),
      loadSpec(),
    ]);
    SERVERS = servers;
    BOUND_BY_SERVER.clear();
    fillServerPicker($endpoint, $endpoint.value);
    await fillModelPicker($model, $endpoint.value, $model.value);
    $noServer.hidden = SERVERS.servers.length > 0;
    $create.disabled = $model.disabled;
    $newAdv.hidden = !SPEC.full; // 구버전 agent-cli 는 표가 없다 → 폼 숨김
    document.getElementById("wiki-names").innerHTML = wikis.map((w) => `<option value="${esc(w.name)}">`).join("");
    knobForm($newKnobs, $newKnobs.childElementCount ? readKnobForm($newKnobs) : newKnobs());
  }

  // 서버를 바꾸면 모델 선택지가 그 서버의 것으로 바뀌고, 그 서버의 기본 모델이 골라진다.
  $endpoint.addEventListener("change", async () => {
    await fillModelPicker($model, $endpoint.value, "");
    $create.disabled = $model.disabled;
  });

  const esc = (s) =>
    (s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  // 카드 경고 줄 — 모델 없음 / 서버 없음 / 방언 미설정 (model_bound=false 일 때만).
  function modelWarning(p) {
    if (p.model_bound) return "";
    const why = (p.problem && p.problem.reason) || "";
    if (!p.model || why === "model_required")
      return `<div class="model-warn">⚠ This room has no model — 📋 clone it, pick a model and continue in the new room.</div>`;
    if (why === "no_server")
      return `<div class="model-warn">⚠ No model server is set up, so the room cannot open — <a href="/admin">add one in ⚙ admin</a>.</div>`;
    if (why === "endpoint_missing")
      return (
        `<div class="model-warn">⚠ Server '${esc(p.endpoint)}' is not in the settings, so the room cannot open — ` +
        `add a server named '${esc(p.endpoint)}' again in <a href="/admin">⚙ admin</a>, or 📋 clone the room to another server.</div>`
      );
    return (
      `<div class="model-warn">⚠ Model '${esc(p.model)}' has no dialect binding on server '${esc(p.endpoint)}', so the room cannot open — ` +
      adminLink(p.endpoint, p.model) +
      " or 📋 clone it and continue with another model" +
      `</div>`
    );
  }

  // ISO → "MM-DD HH:MM" local (empty for missing)
  function fmtDate(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d)) return "";
    const p = (n) => String(n).padStart(2, "0");
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  async function load() {
    const [flows, posts, draft] = await Promise.all([
      fetch("/api/flows").then((r) => r.json()),
      fetch("/api/posts").then((r) => r.json()),
      fetch("/api/draft").then((r) => r.json()),
    ]);
    renderFlows(flows);
    renderDraft(draft);
    $flows.querySelectorAll(".flow-room-list").forEach((box) => (box.innerHTML = ""));
    $posts.innerHTML = "";
    // 흐름의 방은 그 흐름의 줄 아래로 — 건 번호·단계·참가자 순
    const byCase = (a, b) =>
      a.flow.case - b.flow.case || `${a.flow.step} ${a.flow.entrant}`.localeCompare(`${b.flow.step} ${b.flow.entrant}`);
    posts.filter((p) => !roomBox(p)).forEach((p) => $posts.appendChild(card(p)));
    posts
      .filter((p) => roomBox(p))
      .sort(byCase)
      .forEach((p) => roomBox(p).appendChild(card(p)));
    countRooms();
    if (!$posts.querySelector(".post")) {
      $posts.innerHTML = '<div class="empty">No posts yet. Create one.</div>';
    }
    const ids = new Set(posts.map((p) => p.post_id));
    [...rows.keys()].filter((id) => !ids.has(id)).forEach(forgetRow);
    posts.forEach(seeRow);
  }

  // ── 알림 (v1.64.0) — 행이 어디서 왔든(스트림의 한 줄, load() 의 목록) 그린 뒤 여기로 온다. 사건은 직전 행과의
  // 차이에서만 나온다: 처음 본 글은 기준만 잡는다.
  const FINISHED_AFTER_MS = 5000; // 이만큼 조용해야 끝난 것이다 — 런 사이의 짧은 틈에 울리지 않게
  const rows = new Map(); // post_id → { p: 직전 행, worked: 일했고 아직 "끝남"을 내지 않았다, timer }

  function seeRow(p) {
    const row = rows.get(p.post_id) || { p: p, worked: false, timer: null };
    rows.set(p.post_id, row);
    if (p.awaiting_input && !row.p.awaiting_input) notify(p, "reply", "Needs your reply");
    // 새 요청 = 런이 시작했다(요청은 런의 머리에 적힌다). 두 번 읽는 사이에 시작하고 끝난 런은 이것으로만 보인다.
    const asked = !!p.last_query_at && p.last_query_at !== row.p.last_query_at;
    row.p = p;
    // 아직 끝나지 않음 = 카드가 진행 중인 것을 보인다: Responding·Waiting(status), Checking result(auditing),
    // Agents working·칩의 ⏸(agents).
    const unfinished =
      p.status === "working" || !!p.auditing || (!!p.agents && (p.agents.working > 0 || p.agents.waiting > 0));
    if (unfinished || asked) row.worked = true;
    if (unfinished || p.awaiting_input) {
      clearTimeout(row.timer);
      row.timer = null;
    } else if (row.worked && !row.timer) {
      row.timer = setTimeout(() => {
        row.timer = null;
        row.worked = false;
        // 백그라운드 작업(카드의 🧵 칩)은 끝남을 미루지 않는다 — 남아 있으면 본문이 말한다
        const jobs = row.p.jobs ? row.p.jobs.count : 0;
        const still = jobs ? ` · ${jobs} ${jobs === 1 ? "job" : "jobs"} still running` : "";
        notify(row.p, "finished", "Finished" + still);
      }, FINISHED_AFTER_MS);
    }
    showTitle();
  }

  function forgetRow(id) {
    if (rows.has(id)) clearTimeout(rows.get(id).timer);
    rows.delete(id);
    showTitle();
  }

  // 탭 제목의 숫자 — 답을 기다리는 방의 수. 언제나 켜져 있다.
  function showTitle() {
    const n = [...rows.values()].filter((row) => row.p.awaiting_input).length;
    document.title = (n ? `(${n}) ` : "") + "agent-board";
  }

  // 🔔 알림 — 켠 사용자에게만. 사건 하나에 하나다: 이 탭을 보고 있으면 토스트, 아니면 브라우저 알림. 평문 LAN 주소에서는
  // 브라우저가 허락하지 않아 켤 수 없다.
  const $notify = document.getElementById("notify-btn");
  let canNotify = window.isSecureContext && typeof Notification !== "undefined";
  const notifyOn = () =>
    canNotify &&
    Notification.permission === "granted" &&
    localStorage.getItem("agentboard_notify") === "1";

  function showNotify() {
    const on = notifyOn();
    $notify.disabled = !canNotify;
    $notify.setAttribute("aria-pressed", String(on));
    $notify.textContent = on ? "🔔" : "🔕";
    $notify.title = !canNotify
      ? "Browser notifications need HTTPS or localhost — the tab title still shows how many rooms need you"
      : on
        ? "Notifications on — click to turn off"
        : Notification.permission === "denied"
          ? "Notifications are blocked for this site in the browser"
          : "Notify me when a room finishes or needs a reply";
  }
  $notify.addEventListener("click", async () => {
    const turnOn = !notifyOn();
    if (turnOn) await Notification.requestPermission();
    localStorage.setItem("agentboard_notify", turnOn && Notification.permission === "granted" ? "1" : "0");
    showNotify();
  });
  showNotify();

  // tag 가 같은 알림은 브라우저가 하나로 겹친다 — 보드 탭이 여럿이어도 사건 하나에 하나다.
  function notify(p, kind, body) {
    if (!notifyOn()) return;
    if (document.visibilityState === "visible" && document.hasFocus()) {
      toast(`${body}: ${p.topic}`);
      return;
    }
    try {
      const n = new Notification(p.topic, { body: body, tag: `${p.post_id}:${kind}` });
      n.onclick = () => window.focus();
    } catch {
      canNotify = false; // 권한은 주면서 만들 때 던지는 브라우저(Android Chrome) — 알림을 못 쓰는 곳과 같다
      showNotify();
    }
  }

  // ── 흐름 (v1.53.0, 실험 기능) — 보드는 흐름의 거울이다: 흐름마다 한 줄(이름·사람을 기다리는 건·상태·
  // Start/Stop, 단계 이름들, 바퀴의 한 문장·열린 건). 일을 넣고 결정하는 것은 흐름 화면(`/f/<이름>/`)에서.
  // 그 흐름의 방(글의 `flow.name`)은 일반 목록에서 빠지고 줄 아래에 접혀 있다. 줄은 그 자리에서 고쳐
  // 써서 펼쳐 둔 방 목록이 다시 그릴 때 닫히지 않는다.
  function flowRow(name) {
    let row = $flows.querySelector(`.flow[data-flow="${CSS.escape(name)}"]`);
    if (row) return row;
    row = document.createElement("div");
    row.className = "flow";
    row.dataset.flow = name;
    row.innerHTML =
      `<div class="flow-top"></div><div class="flow-steps"></div><div class="flow-sub"></div><div class="flow-err"></div>` +
      `<details class="flow-rooms"><summary></summary><div class="flow-room-list"></div></details>`;
    $flows.appendChild(row);
    return row;
  }

  function renderFlows(flows) {
    const names = new Set(flows.map((f) => f.name));
    $flows.querySelectorAll(".flow[data-flow]").forEach((row) => {
      if (!names.has(row.dataset.flow)) row.remove();
    });
    flows.forEach((f) => {
      const row = flowRow(f.name);
      const st = f.problem
        ? { cls: "stop", label: "Not running" }
        : f.running
          ? { cls: "run", label: "Running" }
          : { cls: "stop", label: "Stopped" };
      // 시안의 줄: 🔁 이름(→ 흐름 화면) · [N need you] [Running/Stopped] [Start/Stop], 그 아래 단계 이름들
      // Start·Stop 은 흐름 화면의 버튼과 같은 요청(POST /f/<이름>/start·stop) — 스위치 하나, 자리 둘
      const act = f.running ? "stop" : "start";
      row.querySelector(".flow-top").innerHTML =
        `<span class="flow-icon" aria-hidden="true">🔁</span>` +
        `<a class="flow-name" href="${esc(f.url)}"${$sameTab.checked ? "" : ' target="_blank"'}>${esc(f.name)}</a>` +
        `<span class="flow-spacer"></span>` +
        (f.need_you ? `<span class="flow-chip you">${f.need_you} need you</span>` : "") +
        `<span class="flow-chip ${st.cls}">${st.label}</span>` +
        `<button class="flow-switch btn-ghost" type="button" data-act="${act}">${act === "stop" ? "Stop" : "Start"}</button>`;
      row.querySelector(".flow-steps").textContent = (f.steps || []).join(" → ");
      // 바퀴의 한 문장 — 멈춰 있으면 칩과 같은 말이라 감춘다(멈춤 메모가 붙은 문장은 보인다, 흐름 화면과 같다)
      const said = f.sentence === "Stopped" ? "" : `${f.sentence} · `;
      row.querySelector(".flow-sub").textContent = f.problem ? f.problem : `${said}${f.open} open`;
    });
    countRooms();
  }

  // ── 흐름의 초안 (v1.58.0) — 하나뿐인 초안의 줄(점선): 이름(없으면 "(unnamed flow)") · Draft · Open · Discard,
  // 아래에 검사의 한 문장. 초안 화면(/flows/new)이 저장한 파일에서 그린다.
  function renderDraft(d) {
    $flows.querySelectorAll(".flow[data-draft]").forEach((row) => row.remove());
    if (!d.flow) return;
    const row = document.createElement("div");
    row.className = "flow draft";
    row.dataset.draft = "1";
    row.innerHTML =
      `<div class="flow-top"><span class="flow-icon" aria-hidden="true">📝</span>` +
      `<span class="flow-name">${esc(d.flow.name || "(unnamed flow)")}</span>` +
      `<span class="flow-chip stop">Draft</span><span class="flow-spacer"></span>` +
      `<button class="flow-open btn-ghost" type="button">Open</button>` +
      `<button class="flow-discard btn-ghost" type="button">Discard</button></div>` +
      `<div class="flow-sub"></div>`;
    row.querySelector(".flow-sub").textContent = d.check || "Ready to create.";
    $flows.appendChild(row);
  }

  function openDraft() {
    if ($sameTab.checked) location.href = "/flows/new";
    else window.open("/flows/new", "_blank");
  }

  function roomBox(p) {
    if (!p.flow) return null;
    const row = $flows.querySelector(`.flow[data-flow="${CSS.escape(p.flow.name)}"]`);
    return row ? row.querySelector(".flow-room-list") : null;
  }

  function countRooms() {
    $flows.querySelectorAll(".flow[data-flow]").forEach((row) => {
      const n = row.querySelectorAll(".flow-room-list > .post").length;
      row.querySelector("summary").textContent = `${n} room${n === 1 ? "" : "s"} of this flow`;
    });
  }

  // 흐름의 줄은 목록의 갱신 신호(/api/events)와 같은 주기로 다시 그린다 — 한 번에 하나, 도는 중에 또
  // 불리면 끝난 뒤 한 번 더(Start·Stop 직후의 새 상태를 놓치지 않게)
  let flowsPending = false;
  let flowsAgain = false;
  function refreshFlows() {
    if (flowsPending) {
      flowsAgain = true;
      return;
    }
    flowsPending = true;
    fetch("/api/flows")
      .then((r) => r.json())
      .then(renderFlows)
      .catch(() => {})
      .finally(() => {
        flowsPending = false;
        if (flowsAgain) {
          flowsAgain = false;
          refreshFlows();
        }
      });
  }

  // 줄의 Start·Stop — 흐름 화면의 폼과 같은 요청을 보드의 길(/f/<이름>/)로 보낸다. 거절은 줄에 한 문장으로
  async function refusalText(r) {
    try {
      const body = await r.json();
      if (body && body.detail) return String(body.detail);
    } catch {
      /* JSON 이 아니다 — 흐름 화면의 거절 페이지 */
    }
    return `HTTP ${r.status}`;
  }
  $flows.addEventListener("click", async (e) => {
    if (e.target.closest(".flow-open")) return openDraft();
    if (e.target.closest(".flow-discard")) {
      const r = await fetch("/api/draft", { method: "DELETE" });
      if (!r.ok) toast("Discard failed: " + (await refusalText(r)), true);
      return load();
    }
    const btn = e.target.closest(".flow-switch");
    if (!btn) return;
    const row = btn.closest(".flow");
    btn.disabled = true;
    let why = "";
    try {
      const r = await fetch(`/f/${encodeURIComponent(row.dataset.flow)}/${btn.dataset.act}`, {
        method: "POST",
      });
      if (!r.ok) why = await refusalText(r);
    } catch (err) {
      why = String(err);
    }
    row.querySelector(".flow-err").textContent = why ? `Not switched — ${why}` : "";
    btn.disabled = false;
    refreshFlows();
  });

  // status → {dot css class, label}. working = main 의 작업 구간이 도는 중(모델 호출·도구, 제자리 대기도 —
  // 그것은 `p.waiting` 이 가른다), running = 떠 있고 한가, idle = 꺼짐
  const STATUS = {
    working: { cls: "busy", label: "Responding" },
    running: { cls: "on", label: "Idle" },
    idle: { cls: "off", label: "Off" },
  };
  // main 이 한가하거나 제자리 대기(v1.49.0) + 상주 에이전트 작업 중 (v1.17.0) — 같은 원형 dot, 색만
  // 구분(보라). "응답 중"과 합치지 않는 이유: main 은 모델 일을 하지 않아 지금
  // 말 걸어도 되는 상태라는 정보가 사라짐.
  const AGENTS_BUSY = { cls: "agents-busy", label: "Agents working" };
  // main 유휴 + 세션 감사 런 진행 중 (v1.35.0, agent-cli ≥ 10.42.0 `auditing`) —
  // 하니스가 방금 끝난 런의 결과를 확인하는 중. 감사자는 팀원이 아니라 🤖 칩에
  // 없고, 이 상태 한 줄이 그 자리다. 우선순위: 응답 필요 > 응답 중 > 결과 확인 중
  // > 에이전트 작업 중 > 제자리 대기(Waiting) > 한가(Idle).
  const AUDITING = { cls: "auditing", label: "Checking result" };
  // main 이 제자리에서 기다리는 중 (v1.49.0, agent-cli ≥ 10.165.0 `waiting`) — 작업 구간 안이지만 모델 일을
  // 하지 않는다(작업·질문·에이전트 회신을 기다림). 일하는 에이전트가 있으면 그쪽(Agents working)이 앞선다.
  const WAITING = { cls: "waiting", label: "Waiting" };

  function agentsChip(p) {
    const a = p.agents;
    if (!a || !a.alive) return "";
    const detail = (a.list || [])
      .map((x) => {
        const who = x.name ? `${x.profile} · ${x.name}` : x.profile || x.key;
        return `${who}: ${x.waiting ? "waiting" : x.state}`;
      })
      .join("\n");
    // ⏸ N (v1.49.0) — 받아들여진 `wait` 로 기다리는 에이전트(agent-cli ≥ 10.165.0 `agents.waiting`; `working` 에 들지 않는다)
    const paused = a.waiting ? ` · ⏸ ${a.waiting}` : "";
    return `<span class="agents-chip" title="${esc(detail)}">🤖 ${a.working}/${a.alive}${paused}</span>`;
  }

  // 📋 열린 항목 칩 (v1.44.0, agent-cli ≥ 10.119.0 `open_items`) — 모델이 아직
  // 갚아야 할 항목(u- 요청 · n- 메일 · r- 회신 빚 · q- 질문)의 수. 보드는 수만
  // 보이고 title 에 id 를 열린 순서로 잇는다. 상세는 방의 📋 띠. 되묻기 예산이
  // 바닥나면(budget_left 0) 경고색. 필드가 없거나 0 이면 그리지 않는다.
  function openItemsChip(p) {
    const oi = p.open_items;
    if (!oi || !oi.count) return "";
    const warn = oi.budget_left === 0 ? " oi-warn" : "";
    const ids = (oi.ids || []).join(" · ");
    return ` <span class="badge oi${warn}" title="${esc(ids)}">📋 ${oi.count}</span>`;
  }

  // 🔁 제자리 배지 (v1.45.0, agent-cli ≥ 10.120.0 `stuck`) — 방의 main 런이 새
  // 결과 없이 turns 턴째 돌고 있다. asking 이면 방이 멈춰 사람에게 Continue/Stop
  // 을 묻는 중 → 경고색(stuck-ask). 필드가 없거나 turns 가 0 이면 그리지 않는다.
  function stuckBadge(p) {
    const s = p.stuck;
    if (!s || !s.turns) return "";
    const ask = s.asking ? " stuck-ask" : "";
    const title =
      `No new results for ${s.turns} turns` +
      (s.asking ? " — waiting for your answer in the room" : "");
    return ` <span class="badge stuck${ask}" title="${esc(title)}">🔁 ${s.turns} turns</span>`;
  }

  // 🧵 백그라운드 작업 칩 (v1.46.0, agent-cli ≥ 10.121.0 `jobs`) — 방에서 돌고 있는
  // 작업의 수. "뷰어 0 인데 안 꺼지는 방" 의 이유가 이것이다. title 은 작업마다
  // `#N cmd — started HH:MM`(경과가 아니라 시작 시각 — 툴팁은 다시 그려질 때까지
  // 낡는다). 멈추는 곳은 방의 🧵 칩 ■ — 보드는 거울이다. 필드가 없거나 0 이면 없음.
  function jobsChip(p) {
    const jb = p.jobs;
    if (!jb || !jb.count) return "";
    const lines = (jb.list || []).map((j) => {
      const at = j.started_at
        ? new Date(j.started_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
        : "";
      return `#${j.id} ${j.command || ""}` + (at ? ` — started ${at}` : "");
    });
    const title = ["Background jobs running — stop them from the 🧵 chips in the room", ...lines].join("\n");
    return ` <span class="badge jobs" title="${esc(title)}">🧵 ${jb.count}</span>`;
  }

  function card(p) {
    const el = document.createElement("div");
    el.dataset.id = p.post_id; // for in-place live updates over SSE
    el.className = "post" + (p.awaiting_input ? " needs-input" : "");
    // 상태 한 줄 — 위에서부터 처음 맞는 것. main 이 모델 일을 하는 중 = 작업 구간이 돌고 제자리 대기가 아님,
    // 말을 받을 수 있는 중 = 한가하거나 제자리 대기. `waiting` 이 없는 옛 방은 종전 판정 그대로다.
    const agentsWorking = p.agents && p.agents.working > 0;
    const mainBusy = p.status === "working" && !p.waiting;
    const mainFree = p.status === "running" || (p.status === "working" && !!p.waiting);
    const st = p.awaiting_input
      ? { cls: "await", label: "❗ Needs your reply" }
      : mainBusy
        ? STATUS.working
        : mainFree && p.auditing
          ? AUDITING
          : mainFree && agentsWorking
            ? AGENTS_BUSY
            : p.status === "working"
              ? WAITING
              : STATUS[p.status] || STATUS.idle;
    const up = p.status === "running" || p.status === "working";
    // 📋 복제 중 (v1.42.0) — 상태 자리에 진행, Open·🔄·📋 Clone 은 숨긴다(서버 409 와
    // 같은 판정). 폴러가 이 글을 맡아 끝나면 목록을 다시 그린다.
    const cl = p.cloning;
    if (cl) watchClone(p.post_id);
    el.innerHTML =
      `<div class="post-main">` +
      `<div class="post-topic">${esc(p.topic)}</div>` +
      `<div class="post-last">${esc(p.last_query) || "<span class='muted'>— no request yet</span>"}</div>` +
      // 워크스페이스 id — 디스크의 `<workspaces_root>/<id>` 와 이 카드를 잇는
      // 유일한 표식이라 반드시 보여야 한다(짧은 랜덤 id 는 그 자체로는 어떤
      // 글인지 말해주지 않는다). 클릭하면 복사 → 터미널에 바로 붙여넣기.
      `<div class="post-meta">` +
      `<button type="button" class="ws-id" data-id="${esc(p.post_id)}" title="workspace id — click to copy">${esc(p.post_id)}</button>` +
      ` · created ${fmtDate(p.created_at)}` +
      (p.last_query_at ? ` · last ${fmtDate(p.last_query_at)}` : "") +
      `</div>` +
      `</div>` +
      `<div class="post-side">` +
      (cl
        ? `<span class="st cloning"><span class="clone-label">${esc(cloneLabel(cl))}</span>` +
          ` <progress class="clone-card-bar" max="100" value="${clonePct(cl)}"></progress>`
        : `<span class="st ${p.awaiting_input ? "await" : ""}"><span class="dot ${st.cls}"></span>${st.label}`) +
      stuckBadge(p) +
      openItemsChip(p) +
      jobsChip(p) +
      (up ? ` <span class="viewers" title="viewers">👁 ${p.viewers}</span>` : "") +
      (up ? agentsChip(p) : "") +
      // 📐 문법 제약이 실리는 세션 — 인스턴스의 칩과 같은 값(status.json)
      (up && p.grammar ? ` <span class="grammar-chip" title="Decoding grammar on — the server enforces the tool-call shape">📐</span>` : "") +
      `</span>` +
      // 🤖 모델 칩 (v1.36.0): 드롭다운이 아니다 — 방이 보고한 현재 모델. 바꾸는
      // 곳은 방 안의 🤖 칩이고 보드는 그 값을 기록해 다음 재시작에 넘긴다.
      // 🖥 서버 칩 (v1.48.0): 방의 서버 이름 — 뜬 뒤엔 바뀌지 않는다(다른 서버는 📋 복제).
      `<span class="server-chip" title="Model server — fixed for this room; 📋 clone the room to use another server">🖥 ${esc(p.endpoint) || "⚠ none"}</span>` +
      `<span class="model-chip" title="Model — change it from the 🤖 chip inside the room">🤖 ${esc(p.model) || "⚠ none"}</span>` +
      knobChips(p) +
      (SPEC.full
        ? `<button class="knobs btn-ghost" type="button" aria-expanded="${openPanels.has(p.post_id)}" title="View knobs (read-only)">⚙</button>`
        : "") +
      `<label class="fa" title="force-active: keep the room alive with no viewers">` +
      `<input type="checkbox" class="fa-cb" ${p.force_active ? "checked" : ""}> Keep</label>` +
      // 🔄 restart only when the instance is up — a down room's "열기" already
      // spawns fresh, so restart is the ONLY way to force-replace a running
      // process (e.g. to pick up an agent-cli update).
      (up && !cl
        ? `<button class="restart btn-ghost" type="button" title="Restart — restarts the process (picks up a newly installed agent-cli). The session continues.">🔄</button>`
        : "") +
      // ⏰ 예약 배지 — 예약은 그 방(agent-cli 세션)의 것이다(v1.34.0). 보드는
      // 개수만 보여 주고, 목록·추가·답하기는 방 화면의 ⏰ 서랍에서 한다.
      (p.schedules && p.schedules.count
        ? `<button class="sched btn-ghost" type="button" title="${p.schedules.count} schedule(s) — open the room and manage them under ⏰">⏰<span class="scnt">${p.schedules.count}</span></button>`
        : "") +
      `<button class="clone btn-ghost" type="button" title="Copy this post's files and conversation into a new post"${cl ? " hidden" : ""}>📋 Clone</button>` +
      // 모델이 없거나 방언 미설정이면 열 수 없다 — 서버(409)와 같은 판정을
      // 버튼에 먼저 반영하고, 아래 경고 줄이 사유와 ⚙ 링크를 보여 준다.
      `<button class="open btn-primary" type="button"${cl ? " hidden" : ""}${p.model_bound ? "" : ' disabled title="Cannot open until a model and dialect are set"'}>Open</button>` +
      `<button class="del btn-danger" type="button" title="Delete (permanent)">🗑</button>` +
      `</div>` +
      modelWarning(p) +
      knobPanel(p) +
      missedBanner(p);

    wireSchedule(el, p);
    const wsId = el.querySelector(".ws-id");
    if (wsId)
      wsId.addEventListener("click", () => {
        // navigator.clipboard 는 secure context 전용 → LAN http 에선 미정의라
        // execCommand 폴백이 필수 (agent-cli 쪽 copyToClipboard 와 같은 이유).
        const done = () => {
          const orig = wsId.dataset.id;
          wsId.textContent = "✓ copied";
          setTimeout(() => (wsId.textContent = orig), 1200);
        };
        // execCommand 폴백은 clipboard API 가 *없을* 때뿐 아니라 **거부될 때**도
        // 필요하다: 권한이 없으면 writeText 는 존재하지만 reject 하므로,
        // 거부를 무시하면 클릭이 조용히 아무 일도 안 한 것처럼 보인다.
        const fallback = () => {
          const ta = document.createElement("textarea");
          ta.value = p.post_id;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          try {
            document.execCommand("copy");
            done();
          } catch (e) {
            /* no-op */
          }
          document.body.removeChild(ta);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(p.post_id).then(done, fallback);
        } else {
          fallback();
        }
      });
    el.querySelector(".open").addEventListener("click", () => open(p.post_id));
    el.querySelector(".clone").addEventListener("click", () =>
      openCloneDialog(p)
    );
    el.querySelector(".del").addEventListener("click", () => del(p));
    const restartBtn = el.querySelector(".restart");
    if (restartBtn)
      restartBtn.addEventListener("click", () =>
        restart(p.post_id, restartBtn, p.topic)
      );
    el.querySelector(".fa-cb").addEventListener("change", (e) =>
      forceActive(p.post_id, e.target.checked)
    );
    const knobsBtn = el.querySelector(".knobs");
    if (knobsBtn)
      knobsBtn.addEventListener("click", () => {
        const panel = el.querySelector(".knob-panel");
        if (!panel) return;
        panel.hidden = !panel.hidden;
        if (panel.hidden) openPanels.delete(p.post_id);
        else openPanels.add(p.post_id);
        knobsBtn.setAttribute("aria-expanded", String(!panel.hidden));
      });
    return el;
  }

  // ── ⏰ 예약 (v1.34.0) ─────────────────────────────────────
  // 예약은 agent-cli 세션의 것이다 — 그 방의 프로세스가 발화하고, 목록·추가·
  // "지금 실행/건너뛰기" 는 방 화면의 ⏰ 서랍에서 한다. 보드는 세션 폴더의
  // 파일을 읽어 개수 배지와 놓친 예약 안내만 그린다.
  function missedBanner(p) {
    const missed = (p.schedules && p.schedules.missed) || [];
    if (!missed.length) return "";
    return missed
      .map(
        (m) =>
          `<div class="sched-missed">` +
          `<span class="lbl">⏰ Missed schedule: ${esc(m.label)}</span>` +
          `<span class="why">due ${fmtDate(m.missed_at)} — did not run</span>` +
          `<span class="acts">` +
          `<button class="m-open btn-primary" type="button"${p.model_bound ? "" : " disabled"}>Answer in the room</button>` +
          `</span></div>`
      )
      .join("");
  }

  function wireSchedule(el, p) {
    const btn = el.querySelector(".sched");
    if (btn) btn.addEventListener("click", () => open(p.post_id));
    el.querySelectorAll(".sched-missed .m-open").forEach((b) =>
      b.addEventListener("click", () => open(p.post_id))
    );
  }

  async function open(post_id) {
    const sameTab = $sameTab.checked;
    // 이 글의 룸을 **실제로 띄우고 있는 탭**이 있는지 — presence pong(살아있는
    // agent-cli 탭만 자기 path 로 답한다)이 유일한 진실원. 탭 타깃을 정한다(아래).
    let reusing = false;
    // 탭 찾기·POST 를 먼저 끝내고, 완성된 방 URL 로 새 탭을 **바로** 연다.
    // ★예전엔 클릭 제스처 안에서 빈 탭(window.open(""))을 먼저 열고 나중에
    // win.location 으로 navigate 했는데, 그 about:blank→실URL 전환이
    // 재열기를 ~1초 굼뜨게 하는 주범이었다 — 직접 URL 붙여넣기·현재 탭
    // 열기(둘 다 실 URL 로 바로 이동)가 빠른 것과 대비되어 실측 확정.
    // window.open 을 await(탭 찾기~100ms + fetch~15ms) 뒤에 호출해도
    // Chrome 의 transient user activation(클릭 후 ~5초)이 살아 있어 팝업
    // 차단 없이 열린다(실측 확인) — 차단 시엔 현재 탭 이동으로 폴백.
    if (!sameTab) {
      const paths = await openRoomPaths();
      reusing = paths.some((p) => p.startsWith(`/s/${post_id}/`));
    }
    const r = await fetch(`/api/posts/${post_id}/open`, { method: "POST" });
    if (!r.ok) {
      // 409 = 모델/방언 게이트, 502 = 인스턴스 부트 실패(사유 = instance.log 꼬리)
      const d = (await r.json().catch(() => ({}))).detail;
      toast("Open failed: " + (modelProblemText(d) || (typeof d === "string" ? d : r.status)), true);
      load();
      return;
    }
    const url = (await r.json()).url; // → /s/<post_id>/
    if (sameTab) {
      location.href = url;
    } else {
      // 탭 타깃은 **presence 로 판정**한다 (v1.29.0):
      //   · 이 글의 룸을 띄운 탭이 살아있다 → named target 으로 그 탭 재사용
      //   · 없다 → "_blank" 로 **새 탭**. 종전엔 항상 named target 이었는데,
      //     ``window.name`` 은 사용자가 그 탭을 딴 주소로 옮겨도 남아 있어서
      //     (같은 origin 이면 유지) **사용자가 다른 용도로 쓰던 탭을 빼앗아**
      //     갔다. 브라우저는 "이름표만" 볼 뿐 그 안에 룸이 떠 있는지 모른다.
      //     반면 presence pong 은 살아있는 룸 탭만 답하므로 정확하다.
      // 새 탭에도 이름을 붙여 다음 재열기의 재사용 대상이 되게 한다(보드와
      // 룸은 같은 origin 이라 win.name 접근 가능). 팝업 차단(null)이면 현재
      // 탭 이동으로 폴백 — 종전과 동일.
      const winName = "agentcli-" + post_id;
      const win = window.open(url, reusing ? winName : "_blank");
      if (win) {
        try {
          win.name = winName;
        } catch (e) {
          /* 크로스 오리진 배치 등 — 이름 없이도 열기는 성공 */
        }
        win.focus();
      } else location.href = url;
    }
  }

  // Transient bottom-center notice — the board had no feedback channel, so a
  // one-off toast confirms actions (currently: restart) that otherwise leave no
  // visible trace. Reuses one #toast node; each call resets its 2.6s timer.
  let toastTimer = null;
  function toast(msg, isError) {
    let el = document.getElementById("toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "toast";
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.className = "show" + (isError ? " err" : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.className = "";
    }, 2600);
  }

  async function restart(post_id, btn, topic) {
    // Force-restart (always allowed — no busy/viewer gate). The reused token
    // means anyone already in the room reconnects on their own; here we just
    // refresh the board so the status reflects the respawn.
    //
    // The button POST alone gave NO feedback — a fast respawn leaves the status
    // already "running", so the user couldn't tell the click even registered.
    // Spin+disable the button for the duration (the backend awaits stop+respawn
    // before returning, so this covers the real work), then a toast confirms it
    // actually restarted.
    if (btn) {
      btn.disabled = true;
      btn.classList.add("spinning");
    }
    try {
      const r = await fetch(`/api/posts/${post_id}/restart`, { method: "POST" });
      if (!r.ok) {
        const d = (await r.json().catch(() => ({}))).detail;
        toast("Restart failed: " + (modelProblemText(d) || (typeof d === "string" ? d : r.status)), true);
        return;
      }
      toast("🔄 Restarted" + (topic ? " — " + topic : ""));
      load(); // re-render: the row's status reflects the fresh process
    } catch (e) {
      toast("Restart failed: network error", true);
    } finally {
      // load() may already have replaced this button node — harmless no-op then.
      if (btn) {
        btn.disabled = false;
        btn.classList.remove("spinning");
      }
    }
  }

  async function forceActive(post_id, enabled) {
    await fetch(`/api/posts/${post_id}/force_active`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: enabled }),
    });
  }

  async function del(p) {
    if (!confirm(`Delete? (permanent — the workspace is deleted too)\n${p.topic}`)) return;
    await fetch(`/api/posts/${p.post_id}`, { method: "DELETE" });
    load();
  }

  // 같은 제목의 글이 **둘** 생기던 버그 (사용자 제보). 두 경로가 겹쳤다:
  //   ① IME — 한글 조합을 Enter 로 확정하면 `keydown` 이 한 번
  //      (`isComposing=true`), 실제 제출로 또 한 번. 둘 다 같은 제목을 읽는다.
  //   ② 가드 부재 — 입력을 `await` **뒤에** 비워서, 그 사이 두 번째 호출이
  //      같은 값을 그대로 통과시킨다. 더블클릭·Enter+클릭도 같다.
  // 막는 것은 **둘**: 조합 중 Enter 무시(아래 keydown) + 진행 중 가드.
  //
  // 한때 "요청 전에 입력 비우기"도 같이 뒀는데 뺐다 — 증상은 같이 막지만
  // 두 방어가 **서로를 가려** 어느 쪽도 사보타주에 안 걸렸다(둘 중 하나를
  // 없애도 나머지가 통과시킨다). 기계가 하나면 그게 무엇을 지키는지도
  // 테스트가 말할 수 있다. 입력은 **성공한 뒤에만** 비운다 — 실패하면
  // 사용자가 친 제목이 남아 다시 칠 필요가 없다.
  let creating = false;
  async function create() {
    if (creating) return;
    const topic = $topic.value.trim();
    if (!topic) {
      $topic.focus();
      return;
    }
    if (!$endpoint.value) {
      toast("No model server is set up — add one in ⚙ admin", true);
      return;
    }
    if (!$model.value) {
      toast($model.disabled ? "No model on this server has a dialect — set one in ⚙ admin" : "Pick a model", true);
      $model.focus();
      return;
    }
    creating = true;
    $create.disabled = true;
    const knobs = Object.assign({ model: $model.value }, readKnobForm($newKnobs));
    try {
      const r = await fetch("/api/posts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic: topic,
          endpoint: $endpoint.value,
          knobs,
        }),
      });
      if (!r.ok) {
        const d = (await r.json().catch(() => ({}))).detail;
        toast("Create failed: " + (modelProblemText(d) || r.status), true);
        $topic.focus();
        return;
      }
    } catch (_e) {
      $topic.focus();
      return;
    } finally {
      creating = false;
      $create.disabled = false;
    }
    $topic.value = "";
    localStorage.setItem(WIKI_KEY, knobs.wiki || "");
    knobForm($newKnobs, newKnobs());
    load();
  }

  $create.addEventListener("click", create);
  $newFlow.addEventListener("click", openDraft);
  wireAdvToggle($newAdv, $newKnobs);

  // ── 대화방 복제 모달 (v1.21.0) ─────────────────────────
  // 각 글 카드의 '복제' 버튼이 그 글을 원본으로 이 모달을 연다. 한 창에서
  // 주제·모델·복사 항목을 다 설정하고 [복제 생성]. 닫기(✕/취소/Esc) = 중단
  // — 바깥 클릭으로는 닫히지 않는다(v1.42.0, 사용자 요청: 명시적으로만 닫힌다).
  // 복제는 서버의 백그라운드 작업이고 모달은 진행바로 그 진행을 보여 준다;
  // 복제 중 닫기(Close)는 모달만 닫고 카드가 진행을 이어 보여 준다. dir 체크 = 통째 복사(하위는 백엔드 copytree), 조상이
  // 체크되면 자식 rel 은 안 보냄(dedupe). .agent-cli/sessions/… 포함 시
  // 대화까지 이어받음.
  const $cloneDlg = document.getElementById("clone-dlg");
  const $cloneTopic = document.getElementById("clone-topic");
  const $cloneModel = document.getElementById("clone-model");
  const $cloneEndpoint = document.getElementById("clone-endpoint");
  $cloneEndpoint.addEventListener("change", () =>
    fillModelPicker($cloneModel, $cloneEndpoint.value, $cloneModel.value)
  );
  const $cloneAdv = document.getElementById("clone-adv");
  const $cloneKnobs = document.getElementById("clone-knobs");
  wireAdvToggle($cloneAdv, $cloneKnobs);
  const $cloneSrcLabel = document.getElementById("clone-src-label");
  const $cloneTree = document.getElementById("clone-tree");
  const $cloneMsg = document.getElementById("clone-msg");
  const $cloneGo = document.getElementById("clone-go");
  const $cloneBar = document.getElementById("clone-bar");
  const $cloneCancel = document.getElementById("clone-cancel");
  const cloneChecked = new Set(); // 체크된 rel 들
  let cloneFrom = null;

  async function openCloneDialog(p) {
    cloneFrom = p.post_id;
    cloneChecked.clear();
    $cloneSrcLabel.textContent = "Source: " + p.topic;
    $cloneTopic.value = p.topic + " (clone)";
    $cloneMsg.textContent = "";
    $cloneGo.disabled = false;
    setCloneControls(false);
    $cloneBar.hidden = true;
    $cloneCancel.textContent = "Cancel";
    clonePost = null;
    // 서버는 원본의 것으로(복제가 서버를 복제한다), 모델은 그 서버의 바인딩 있는 모델만
    fillServerPicker($cloneEndpoint, p.endpoint);
    await fillModelPicker($cloneModel, $cloneEndpoint.value, p.model);
    // 노브는 원본 값으로 채운다 — 복제는 설정까지 이어받는다 (비우면 기본값)
    knobForm($cloneKnobs, p.knobs || {});
    $cloneAdv.hidden = !SPEC.full;
    $cloneKnobs.hidden = true;
    $cloneAdv.setAttribute("aria-expanded", "false");
    $cloneDlg.showModal();
    // 트리 로드
    $cloneTree.textContent = "Loading…";
    const res = await fetchTree("");
    $cloneTree.textContent = "";
    if (!res.ok) {
      $cloneTree.innerHTML =
        '<div class="clone-empty">Could not load the file list (HTTP ' +
        res.status +
        "). The board process may be an old version — <b>restart</b> it and try again.</div>";
      return;
    }
    if (!res.nodes.length) {
      $cloneTree.innerHTML =
        '<div class="clone-empty">This room has no files to copy yet ' +
        "(never opened, or an empty workspace).</div>";
      return;
    }
    res.nodes.forEach((n) => $cloneTree.appendChild(cloneNode(n)));
  }

  function closeCloneDialog() {
    if ($cloneDlg.open) $cloneDlg.close();
    cloneFrom = null;
    cloneChecked.clear();
    $cloneTree.innerHTML = "";
    // 복제 중이면 모달만 닫는다 — 서버 작업은 계속되고 폴러가 카드로 넘어간다
    clonePost = null;
  }

  // ── 복제 진행 (v1.42.0) ────────────────────────────────
  // 글 하나당 폴러 하나(`cloneWatch`). 모달이 그 글을 보여 주는 동안 250 ms,
  // 아니면(카드만) 1 s. 끝나면 목록을 다시 그린다. 폴링 404 = 작업이 이미 버려짐
  // = 끝난 것으로 본다.
  let clonePost = null; // 모달이 진행을 보여 주는 글
  const cloneWatch = new Map(); // post_id → timer

  function clonePct(c) {
    if (!c.bytes_total) return c.state === "running" ? 0 : 100;
    return Math.min(100, Math.floor((c.bytes_done * 100) / c.bytes_total));
  }

  function cloneLabel(c) {
    return `Cloning… ${c.bytes_total ? clonePct(c) : 100}%`;
  }

  function cloneLine(c) {
    return (
      `Cloning… ${fmtSize(c.bytes_done)} / ${fmtSize(c.bytes_total)}` +
      ` · ${c.files_done} / ${c.files_total} files` +
      (c.current ? ` · ${c.current}` : "")
    );
  }

  function setCloneControls(disabled) {
    [$cloneTopic, $cloneEndpoint, $cloneModel, $cloneAdv, $cloneGo].forEach((el) => (el.disabled = disabled));
    $cloneKnobs
      .querySelectorAll("input, select, textarea, button")
      .forEach((el) => (el.disabled = disabled));
    $cloneTree.querySelectorAll("input").forEach((el) => (el.disabled = disabled));
  }

  function showCloneInModal(c) {
    $cloneBar.hidden = false;
    $cloneBar.value = c.bytes_total ? clonePct(c) : 100;
    $cloneMsg.textContent = cloneLine(c);
  }

  function showCloneOnCard(id, c) {
    const el = document.querySelector(`.post[data-id="${id}"]`);
    if (!el) return;
    const label = el.querySelector(".clone-label");
    const bar = el.querySelector(".clone-card-bar");
    if (label) label.textContent = cloneLabel(c);
    if (bar) bar.value = clonePct(c);
  }

  function watchClone(id) {
    if (cloneWatch.has(id)) return;
    const tick = async () => {
      let c = null;
      try {
        const r = await fetch(`/api/posts/${id}/clone`);
        c = r.status === 404 ? { state: "done" } : await r.json();
      } catch (_e) {
        c = null; // 잠깐의 네트워크 오류 — 다음 차례에 다시
      }
      if (c && c.state !== "running") {
        cloneWatch.delete(id);
        if (clonePost !== id && c.state === "failed") {
          // 모달을 닫은 뒤(또는 페이지를 새로 열어 카드만 보던 중) 실패 — 카드는
          // 롤백으로 사라지니 사유를 토스트로 (v1.43.0). 모달이 그 글을 보여 주는
          // 중이면 아래처럼 모달에만(두 번 보이지 않게).
          toast("Clone failed: " + (c.error || "clone failed"), true);
        }
        if (clonePost === id) {
          if (c.state === "done") {
            closeCloneDialog();
          } else {
            // 실패 — 작업이 방을 롤백했다. 모달은 다시 고칠 수 있게 연다.
            clonePost = null;
            $cloneBar.hidden = true;
            $cloneMsg.textContent = "Failed: " + (c.error || "clone failed");
            $cloneCancel.textContent = "Cancel";
            setCloneControls(false);
          }
        }
        load();
        return;
      }
      if (c) {
        if (clonePost === id) showCloneInModal(c);
        showCloneOnCard(id, c);
      }
      cloneWatch.set(id, setTimeout(tick, clonePost === id ? 250 : 1000));
    };
    cloneWatch.set(id, setTimeout(tick, clonePost === id ? 250 : 1000));
  }

  function cloneSelection() {
    const all = [...cloneChecked];
    // 조상이 이미 체크된 rel 은 제거 (dir 통째 복사가 커버).
    return all.filter(
      (r) => !all.some((a) => a !== r && r.startsWith(a + "/"))
    );
  }

  let cloning = false;
  async function submitClone() {
    // `$cloneGo.disabled` 는 **버튼 클릭만** 막는다 — Enter 경로는 그대로
    // 들어오므로 플래그가 따로 있어야 한다 (create 와 같은 사고).
    if (cloning) return;
    const topic = $cloneTopic.value.trim();
    if (!topic) {
      $cloneTopic.focus();
      return;
    }
    if (!$cloneModel.value) {
      $cloneMsg.textContent = $cloneModel.disabled
        ? "No model on this server has a dialect — set one in ⚙ admin"
        : "Pick a model";
      $cloneModel.focus();
      return;
    }
    cloning = true;
    setCloneControls(true);
    $cloneMsg.textContent = "Cloning…";
    const r = await fetch("/api/posts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        topic: topic,
        endpoint: $cloneEndpoint.value,
        knobs: Object.assign({ model: $cloneModel.value }, readKnobForm($cloneKnobs)),
        clone_from: cloneFrom,
        clone_paths: cloneSelection(),
      }),
    });
    if (!r.ok) {
      const detail = await r.json().catch(() => ({}));
      $cloneMsg.textContent = "Failed: " + (modelProblemText(detail.detail) || detail.detail || r.status);
      setCloneControls(false);
      cloning = false;
      return;
    }
    const post = await r.json();
    if (!post.cloning) {
      // 복사할 것이 없었다(선택 없음) — 종전처럼 바로 끝
      cloning = false;
      closeCloneDialog();
      load();
      return;
    }
    // 서버 작업이 돈다 — 모달은 진행을 보여 주고, 닫기는 이제 모달만 닫는다.
    // 중복 제출 막기(`cloning`)는 POST 까지만 — 작업 중엔 컨트롤이 꺼져 있고, 모달을
    // 닫은 뒤 다른 복제를 막으면 안 된다.
    cloning = false;
    clonePost = post.post_id;
    $cloneCancel.textContent = "Close";
    showCloneInModal(post.cloning);
    load(); // 카드가 Cloning… 으로 나타난다
    watchClone(post.post_id);
  }

  // {ok, status, nodes} — 부재/에러(404 등)를 빈 디렉토리와 구분한다.
  async function fetchTree(rel) {
    try {
      const resp = await fetch(
        `/api/posts/${cloneFrom}/tree?path=${encodeURIComponent(rel)}`
      );
      if (!resp.ok) return { ok: false, status: resp.status, nodes: [] };
      return { ok: true, status: 200, nodes: await resp.json() };
    } catch (e) {
      return { ok: false, status: 0, nodes: [] };
    }
  }

  async function renderCloneTree(container, rel) {
    const res = await fetchTree(rel);
    res.nodes.forEach((n) => container.appendChild(cloneNode(n)));
  }

  function cloneNode(n) {
    const row = document.createElement("div");
    row.className = "clone-node";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.addEventListener("change", () => {
      if (cb.checked) cloneChecked.add(n.rel);
      else cloneChecked.delete(n.rel);
    });
    const label = document.createElement("span");
    label.className = "clone-name";
    if (n.type === "link") {
      // 🔗 링크는 링크로 복사된다(v1.43.0, 내용은 따라가지 않는다) — 고를 수는 있고
      // 펼칠 수는 없다(밖을 가리키는 rel 은 트리 엔드포인트가 400).
      label.textContent = "🔗 " + n.name;
      label.title = "symlink → " + n.target;
      row.appendChild(cb);
      row.appendChild(label);
      return row;
    }
    label.textContent =
      (n.type === "dir" ? "📁 " : "📄 ") + n.name + " (" + fmtSize(n.size) + ")";
    row.appendChild(cb);
    row.appendChild(label);
    if (n.type === "dir") {
      const kids = document.createElement("div");
      kids.className = "clone-kids";
      kids.hidden = true;
      let loaded = false;
      label.style.cursor = "pointer";
      label.addEventListener("click", async () => {
        kids.hidden = !kids.hidden;
        if (!loaded) {
          loaded = true;
          await renderCloneTree(kids, n.rel);
        }
      });
      row.appendChild(kids);
    }
    return row;
  }

  function fmtSize(b) {
    if (b < 1024) return b + "B";
    if (b < 1024 * 1024) return (b / 1024).toFixed(0) + "K";
    return (b / 1024 / 1024).toFixed(1) + "M";
  }

  document.getElementById("clone-go").addEventListener("click", submitClone);
  document
    .getElementById("clone-cancel")
    .addEventListener("click", closeCloneDialog);
  document.getElementById("clone-x").addEventListener("click", closeCloneDialog);
  // 바깥 클릭으로는 닫히지 않는다 (v1.42.0 — 종전의 backdrop 클릭 닫기를 지웠다).
  // Esc(native cancel) 로 닫을 때도 상태 정리 — 복제 중이면 모달만 닫힌다
  $cloneDlg.addEventListener("close", () => {
    cloneFrom = null;
    cloneChecked.clear();
    clonePost = null;
  });
  // `isComposing` — 한글/일어 입력에서 조합 확정 Enter 와 제출 Enter 가
  // **각각** keydown 을 낸다. 확정 쪽을 걸러야 한 번만 제출된다.
  $cloneTopic.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) submitClone();
  });
  $topic.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) create();
  });

  // ── Live push over SSE (replaces the old 5s /api/posts poll) ──────────
  // The board scans each post's on-disk signature and pushes changed rows.
  // A ``ping`` every 15s feeds a watchdog: if nothing arrives for 30s the
  // connection is treated as half-open (sleep/wake, flaky net) and force-
  // reconnected. On every (re)connect we full-reload, so a gap loses nothing.
  let evtSource = null;
  let watchdog = null;

  function upsertCard(p) {
    const existing = document.querySelector(`.post[data-id="${p.post_id}"]`);
    const fresh = card(p);
    if (existing) {
      existing.replaceWith(fresh);
    } else if (roomBox(p)) {
      roomBox(p).appendChild(fresh); // 흐름의 새 방 — 그 흐름의 줄 아래
      countRooms();
    } else {
      const empty = $posts.querySelector(".empty");
      if (empty) empty.remove();
      $posts.appendChild(fresh);
    }
    seeRow(p);
  }

  function removeCard(postId) {
    const el = document.querySelector(`.post[data-id="${postId}"]`);
    if (el) el.remove();
    forgetRow(postId);
    countRooms();
    if (!$posts.querySelector(".post")) {
      $posts.innerHTML =
        '<div class="empty">No posts yet. Create one.</div>';
    }
  }

  function petWatchdog() {
    if (watchdog) clearTimeout(watchdog);
    // no message (not even a ping) for 30s → connection is dead-but-silent
    watchdog = setTimeout(() => {
      if (evtSource) evtSource.close();
      connectEvents(); // reconnect → onopen reloads the full list
    }, 30000);
  }

  function connectEvents() {
    evtSource = new EventSource("/api/events");
    evtSource.onopen = () => {
      petWatchdog();
      load(); // catch up on anything missed before/while (re)connecting
    };
    evtSource.onmessage = (e) => {
      petWatchdog();
      let msg;
      try {
        msg = JSON.parse(e.data);
      } catch {
        return;
      }
      if (msg.type === "post_update") upsertCard(msg.post);
      else if (msg.type === "post_removed") removeCard(msg.post_id);
      // type === "ping" → watchdog already fed above
      refreshFlows();
    };
    // onerror: EventSource auto-reconnects; the watchdog covers half-open.
  }

  loadModels();
  load();
  connectEvents();

  // 탭과 스트림 (v1.62.0) — 브라우저는 HTTP/1.1 에서 한 주소에 6개까지만 연결하고, board-proxy 에서는 보드와 모든 방이
  // 한 주소다. 탭마다 스트림 하나를 잡아 합이 6이면 그 주소의 요청이 모두 멈춘다. 보드 탭의
  // 규칙: 탭이 열리면 다른 탭에 알리고, 그때 숨어 있던 보드 탭은 스트림을 닫았다가 다시 보일 때 붙는다. 보드 탭은 세지
  // 않는다. 붙을 때 목록을 다시 읽으므로 놓은 동안의 변화를 잃지 않는다. 방 탭의 규칙은 agent-cli 의 presence.js 에
  // 있다(v10.192.0 부터 `open` 을 듣지 않고, 방 스트림이 4개를 넘을 때만 숨어 있는 방 탭이 놓는다).
  // 놓은 동안에는 목록을 주기적으로 받아 온다(v1.64.0) — 제목의 숫자와 알림이 그 행에서 나온다. 브라우저가 숨은 탭의
  // 타이머를 늦추면 그만큼 늦는다.
  const RELEASED_LOAD_MS = 15000;
  if (typeof BroadcastChannel !== "undefined") {
    const tabs = new BroadcastChannel(TAB_CHANNEL);
    let released = null; // 스트림을 놓은 동안 목록을 받아 오는 타이머
    tabs.addEventListener("message", (e) => {
      if ((e.data || {}).type === "open" && document.visibilityState === "hidden" && !released) {
        clearTimeout(watchdog); // 놓은 동안 워치독이 다시 붙이지 않는다
        evtSource.close();
        released = setInterval(load, RELEASED_LOAD_MS);
      }
    });
    document.addEventListener("visibilitychange", () => {
      if (released && document.visibilityState === "visible") {
        clearInterval(released);
        released = null;
        connectEvents();
      }
    });
    tabs.postMessage({ type: "open" });
  }
})();

// ── 테마 피커 (🎨) — agent-cli 와 동일 5테마·localStorage 'agentcli_theme'
// 공유 (board 프록시로 여는 방들과 같은 origin 이라 테마가 함께 움직인다).
(function () {
  "use strict";
  var root = document.documentElement;
  var THEMES = [
    { id: "amber", name: "Amber", bg: "#18140f", accent: "#e0a458" },
    { id: "slate", name: "Slate", bg: "#15171c", accent: "#7e8db0" },
    { id: "midnight", name: "Midnight", bg: "#111725", accent: "#4d8eff" },
    { id: "terminal", name: "Terminal", bg: "#101413", accent: "#2dd4bf" },
    { id: "light", name: "Light", bg: "#ffffff", accent: "#6366f1" },
  ];
  var $btn = document.getElementById("theme-btn");
  var $menu = document.getElementById("theme-menu");
  if (!$btn || !$menu) return;
  function current() {
    var t = root.getAttribute("data-theme");
    return THEMES.some(function (x) { return x.id === t; }) ? t : "amber";
  }
  function render() {
    var cur = current();
    $menu.innerHTML = "";
    THEMES.forEach(function (t) {
      var item = document.createElement("button");
      item.type = "button";
      item.className = "theme-item" + (t.id === cur ? " active" : "");
      item.setAttribute("role", "menuitem");
      var sw = document.createElement("span");
      sw.className = "theme-swatch";
      sw.style.background = "linear-gradient(135deg, " + t.bg + " 55%, " + t.accent + " 55%)";
      item.appendChild(sw);
      item.appendChild(document.createTextNode(t.name));
      if (t.id === cur) {
        var chk = document.createElement("span");
        chk.className = "theme-check";
        chk.textContent = "✓";
        item.appendChild(chk);
      }
      item.addEventListener("click", function () {
        root.setAttribute("data-theme", t.id);
        try { localStorage.setItem("agentcli_theme", t.id); } catch (e) { /* private mode */ }
        close();
      });
      $menu.appendChild(item);
    });
  }
  function open() { render(); $menu.hidden = false; $btn.setAttribute("aria-expanded", "true"); }
  function close() { $menu.hidden = true; $btn.setAttribute("aria-expanded", "false"); }
  $btn.addEventListener("click", function (e) {
    e.stopPropagation();
    if ($menu.hidden) open(); else close();
  });
  document.addEventListener("click", function (e) {
    if (!$menu.hidden && !$menu.contains(e.target)) close();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !$menu.hidden) close();
  });
})();
