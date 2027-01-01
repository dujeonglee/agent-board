// 흐름의 모델 단계가 쓰는 모델 줄(`models`)의 칸 — 새 흐름 화면(flow-new.js)과 흐름 고치기 화면(flow-modify.js)이 함께 쓴다.
// 줄마다 서버·모델·사고, 줄이 둘 이상이면 참가자 이름(자리 순서 A·B…)·빼기와 끝내는 법(`ends` — 머지면 줄마다 관점 `angle`, 투표면 바퀴의 상한 `rounds`)이
// 붙는다. 그 단계의 방에서 꺼 두는 도구(`tools_off`), 흐름의 감사 모델(`auditor`), 서버마다 동시에 일하는 방의 수(`at_once`), 방들이 읽고 메모를 남기는 `wiki`, 다음 일을 스스로 만드는 목표(`goal`)의 칸도 여기 있다.
// 고를 수 있는 것은 서버마다 방언이 정해진 모델(새 방 폼과 같은 출처 /api/endpoints·/api/models), 기본은 보드의 기본
// 서버의 기본 모델. 폴더를 적는 칸(`folderField`)은 새 일 폼(flow-task.js)도 쓴다.
window.FlowPick = (function () {
  "use strict";
  const CHOICES = []; // [{endpoint, model}]
  let DEFAULT = { endpoint: "", model: "" };
  let WIKIS = []; // 있는 wiki 의 이름
  let TOOLS = null; // agent-cli 의 노브 표에서 tools_off 의 행 — 끌 수 있는 이름 choices, 화면의 묶음 choice_groups

  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  }

  // 서버·모델 목록, 도구 목록, wiki 의 이름을 한 번 읽는다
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
    const spec = await fetch("/api/knobs/spec")
      .then((r) => (r.ok ? r.json() : { knobs: [] }))
      .catch(() => ({ knobs: [] }));
    TOOLS = spec.knobs.find((k) => k.name === "tools_off") || null;
    WIKIS = await fetch("/api/wikis")
      .then((r) => (r.ok ? r.json() : []))
      .catch(() => []);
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
    } else if (t.dataset.openTools !== undefined) {
      if (!opened.delete(s)) opened.add(s);
    } else if (t.dataset.tool) {
      const off = (s.tools_off || []).filter((n) => n !== t.dataset.tool);
      if (!t.checked) off.push(t.dataset.tool);
      if (off.length) s.tools_off = off;
      else delete s.tools_off;
    }
    // 모델이 하나면 끝내는 법이 없다. 관점은 머지에만, 바퀴는 투표에만 있다
    if (s.models.length > 1) s.ends = s.ends || "merge";
    else delete s.ends;
    if (s.ends !== "merge") s.models.forEach((x) => delete x.angle);
    if (s.ends !== "vote") delete s.rounds;
  }

  const opened = new Set(); // 도구 칸을 펼친 단계(객체) — 다시 그려도 펼친 채로 둔다
  // 단계 i 의 방에서 꺼 두는 도구 — 한 줄과, 펼치면 묶음마다 체크박스(체크 = 켜짐). 표가 모르는 이름은 `Other` 에 꺼진 채로
  function tools(s, i) {
    const off = s.tools_off || [];
    const small = (text) => `<div class="mute" style="font-size:12px">${text}</div>`;
    let h =
      '<div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:13px">' +
      `<span>Tools off: ${off.length ? off.map((n) => `<code>${esc(n)}</code>`).join(", ") : "none"}</span>` +
      `<button data-open-tools data-step="${i}"${TOOLS ? "" : " disabled"}>${opened.has(s) ? "Close" : "Edit…"}</button></div>`;
    if (off.includes("write_file") || off.includes("edit_file")) {
      h += small("With shell on, this room can still change files by commands.");
    }
    if (!TOOLS) return h + small("The tool list needs agent-cli 10.197.0 or newer. Restart the board after upgrading it.");
    if (!opened.has(s)) return h;
    const box = (n) => {
      const on = !off.includes(n);
      const kept = n === "shell" && on; // 끌 수 없다 — 방이 이것으로 건을 보낸다(definition.problem)
      return (
        `<label style="display:flex;gap:4px;align-items:center"><input type="checkbox" data-tool="${esc(n)}" data-step="${i}"${on ? " checked" : ""}${kept ? " disabled" : ""}>` +
        `<code>${esc(n)}</code>${kept ? '<span class="mute">needed to send the task on</span>' : ""}</label>`
      );
    };
    const groups = Object.entries(TOOLS.choice_groups).map(([title, names]) => [title, names.filter((n) => TOOLS.choices.includes(n))]);
    groups.push(["Other", off.filter((n) => !TOOLS.choices.includes(n))]);
    h += small("Uncheck a tool to switch it off in this step's rooms.");
    for (const [title, names] of groups) {
      if (names.length) {
        h += `<div style="display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;font-size:13px"><b style="flex:0 0 130px">${esc(title)}</b>${names.map(box).join("")}</div>`;
      }
    }
    if (off.includes("ask")) h += small("With ask off, a room does not ask you; it picks a reasonable default and says what it assumed.");
    return `<div data-tools="${i}" style="display:flex;flex-direction:column;gap:6px">${h}</div>`;
  }

  // 흐름 F 의 wiki 와 자동 정리 — 이름을 비우면 두 열쇠가 다 없고, 켜 둔 정리는 적지 않는다
  function wikiBox(F) {
    return (
      '<section><h2>Wiki</h2><div style="display:flex;flex-wrap:wrap;gap:6px 16px;align-items:center">' +
      `<input type="text" data-wiki list="wikis" aria-label="Wiki" placeholder="No wiki" style="width:auto;flex:0 1 240px" value="${esc(F.wiki || "")}">` +
      `<datalist id="wikis">${WIKIS.map((w) => `<option value="${esc(w.name)}">`).join("")}</datalist>` +
      `<label style="display:flex;gap:4px;align-items:center;font-size:13px"><input type="checkbox" data-tidy${F.wiki ? "" : " disabled"}${tidies(F) ? " checked" : ""}>Tidy it when a task closes</label></div>` +
      '<p class="mute" style="margin:8px 0 0;font-size:13px">The rooms of this flow read this wiki and leave notes for it. Pick a name or type a new one.</p></section>'
    );
  }
  const tidies = (F) => Boolean(F.wiki) && F.tidy !== false;

  // 그 칸(input 의 대상 ``t``)이면 고침을 F 에 옮긴다 → 그 칸이었는가. 다시 그리지 않는다 — 적던 칸의 커서를 빼앗지 않게
  function editWiki(F, t) {
    if (t.dataset.wiki !== undefined) {
      F.wiki = t.value.trim();
      if (!F.wiki) {
        delete F.wiki;
        delete F.tidy;
      }
      const box = document.querySelector("[data-tidy]");
      box.disabled = !F.wiki;
      box.checked = tidies(F);
    } else if (t.dataset.tidy !== undefined) {
      if (t.checked) delete F.tidy;
      else F.tidy = false;
    } else return false;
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

  // ── 써 주기 ── 사람이 한두 줄로 적은 글을 `Prompt writer` 가 다 쓴 글로(POST /api/write-text). 모델 단계의 프롬프트와 목표에 있다.
  // 쓰는 모델은 흐름의 것이 아니다 — 새 흐름 화면은 초안에, 고치기 화면은 그 화면에만 둔다
  function writerPicker(w) {
    return (
      '<label>Prompt writer<span style="display:flex;gap:6px;align-items:center">' +
      `<select data-writer style="width:auto;flex:1 1 200px;min-width:0">${options(w)}</select>` +
      `<span style="display:flex;gap:4px;align-items:center"><input type="checkbox" data-writer-think${w.thinking === "on" ? " checked" : ""}>Thinking</span>` +
      "</span></label>"
    );
  }

  // 그 줄의 칸(change 의 대상 ``t``)이면 고침을 w 에 옮긴다 → 그 칸이었는가
  function editWriter(w, t) {
    if (t.dataset.writer !== undefined) {
      const c = pickList(w)[+t.value];
      if (c) Object.assign(w, { endpoint: c.endpoint, model: c.model });
    } else if (t.dataset.writerThink !== undefined) {
      w.thinking = t.checked ? "on" : "off";
    } else return false;
    return true;
  }

  // 글마다의 기억 — 열쇠는 단계 객체, 목표면 정의(목표 객체는 글을 고칠 때마다 새것이다). 저장하지 않는다
  const before = new Map(); // 쓰기 전의 글(Undo 한 번)
  const writing = new Set();
  const failed = new Map(); // 쓰지 못한 까닭의 한 문장
  // 정의 F 의 글 하나 — target 은 모델 단계의 번호, 또는 "goal"
  function textAt(F, target) {
    if (target === "goal") return { key: F, get: () => (F.goal || {}).text || "", put: (text) => setGoalText(F, text) };
    const s = F.steps[target];
    return { key: s, get: () => s.prompt || "", put: (text) => (s.prompt = text) };
  }

  // 글 칸 아래의 버튼과 한 문장
  function writeBox(F, target) {
    const { key, get } = textAt(F, target);
    const [what, whose] = target === "goal" ? ["goal", "the goal"] : ["prompt", "what the step should do"];
    const busy = writing.has(key);
    return (
      '<div class="btns">' +
      (busy
        ? "<button disabled>Writing…</button>"
        : `<button data-gen="${target}"${get().trim() ? "" : " disabled"}>Write the ${what} from this</button>`) +
      (before.has(key) && !busy ? `<button data-undo="${target}">Undo</button>` : "") +
      (failed.has(key)
        ? `<span class="err">${esc(failed.get(key))}</span>`
        : `<span class="mute" style="font-size:12px">Write ${whose} in a line or two; the prompt writer turns it into a full ${what} you can edit.</span>`) +
      "</div>"
    );
  }

  // 글 칸에 적었다 — 빈 글이면 버튼이 꺼진다
  function typed(target, text) {
    const button = document.querySelector(`[data-gen="${target}"]`);
    if (button) button.disabled = !text.trim();
  }

  // 누른 것 ``t`` 가 써 주기나 Undo 면 한다 → 그 버튼이었는가. ``draw(changed)`` 는 화면을 다시 그린다 — 글이 바뀌었으면 참이다.
  // ``still()`` 이 거짓이면 그 사이 정의를 버렸다: 답도 버린다
  function clickWrite(F, t, writer, still, draw) {
    const value = t.dataset.gen ?? t.dataset.undo;
    if (value === undefined) return false;
    const target = value === "goal" ? value : +value;
    if (t.dataset.gen !== undefined) write(F, target, writer, still, draw);
    else {
      const { key, put } = textAt(F, target);
      put(before.get(key));
      before.delete(key);
      draw(true);
    }
    return true;
  }

  async function write(F, target, writer, still, draw) {
    const { key, get, put } = textAt(F, target);
    writing.add(key);
    failed.delete(key);
    draw(false);
    let got = null;
    try {
      const r = await fetch("/api/write-text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ flow: F, target, writer }),
      });
      const b = await r.json().catch(() => ({}));
      if (r.ok) got = b.text;
      else failed.set(key, String(b.detail || "HTTP " + r.status));
    } catch (e) {
      failed.set(key, String(e));
    }
    writing.delete(key);
    if (!still() || !(key === F || F.steps.includes(key))) return; // 단계를 지웠어도 버린다
    if (got !== null) {
      before.set(key, get());
      put(got);
    }
    draw(got !== null);
  }

  // 흐름 F 의 목표 — 글이 비면 정의에 열쇠가 없다. 나머지 칸은 글을 적은 뒤에 켜진다
  const GOAL_TASKS = 10; // definition.GOAL_TASKS
  const goalTasks = (g) => g.tasks ?? GOAL_TASKS;
  let kept = null; // 글을 지운 목표 — 다시 적으면 화면에 남아 있는 나머지 칸의 값에서 이어 간다
  function goalBox(F) {
    const g = F.goal || {};
    const off = F.goal ? "" : " disabled";
    if (!F.goal) kept = null; // 나머지 칸도 처음 값으로 그린다
    if (g.folder) lookSoon(F);
    return (
      `<section><h2>Goal</h2><textarea data-goal="text" aria-label="Goal" placeholder="No goal">${esc(g.text || "")}</textarea>` +
      writeBox(F, "goal") +
      '<div style="display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;margin-top:6px;font-size:13px">' +
      `<select data-goal-model${off} aria-label="Model that writes the next task" style="width:auto;flex:1 1 200px;min-width:0">${options(F.goal || DEFAULT)}</select>` +
      `<label style="display:flex;gap:4px;align-items:center"><input type="checkbox" data-goal-think${off}${g.thinking === "on" ? " checked" : ""}>Thinking</label>` +
      `<label style="display:flex;gap:6px;align-items:center">Tasks per Start<input type="number" data-goal="tasks"${off} min="1" value="${esc(goalTasks(g))}" style="width:64px"></label></div>` +
      `<label style="display:block;margin-top:6px;font-size:13px">Its tasks start from<input type="text" data-goal="folder"${off} placeholder="An empty room" style="width:100%" value="${esc(g.folder || "")}"></label>` +
      '<div id="goal-folder" class="mute" style="font-size:13px"></div>' +
      '<p class="mute" style="margin:8px 0 0;font-size:13px">With a goal, this flow writes its own tasks: when no task is open, the model reads the records and what the rooms see, and adds the next task — ' +
      "until it finds the goal reached or has made this many tasks since Start; then the flow stops. Each task starts from the result of the last accepted one.</p></section>"
    );
  }

  // 적은 폴더를 보드가 어떻게 보는가의 한 줄 — 새 일 칸과 같은 판정(/api/folder)
  let looking = null;
  function lookSoon(F) {
    clearTimeout(looking);
    looking = setTimeout(async () => {
      const path = (F.goal || {}).folder;
      let got = null;
      let why = "";
      if (path) {
        try {
          const r = await fetch("/api/folder?path=" + encodeURIComponent(path));
          const b = await r.json();
          if (r.ok) got = b;
          else why = String(b.detail || "HTTP " + r.status);
        } catch (e) {
          why = String(e);
        }
      }
      const line = document.getElementById("goal-folder");
      if (!line || path !== (F.goal || {}).folder) return; // 그 사이 더 적었거나 화면이 바뀌었다
      line.className = why ? "err" : "mute";
      line.textContent = why || (got ? folderSaid(got.repo) : "");
    }, 400);
  }

  function folderSaid(repo) {
    if (!repo) return "A folder. The flow works in its own copy of its files, kept in git; this folder is not changed.";
    const what = repo.branch ? `A git repository on ${repo.branch}.` : "A git repository.";
    return `${what} The flow works in its own copy of what is committed; this folder is not changed.`;
  }

  // 폴더를 적는 칸 — 새 일 칸이 쓴다. `at` 은 선택자 셋: 경로 칸 `path`, git 저장소일 때만 보이는 브랜치 칸 `branch`(`<label>` 안),
  // 그 아래 한 줄 `line`. `empty` 는 아무것도 적지 않았을 때의 줄(HTML). 폴더의 판정은 보드의 것이다(/api/folder)
  function folderField(at, empty = "") {
    const el = (what) => document.querySelector(at[what]);
    let turn = 0; // 물을 때마다 오른다 — 늦게 온 답을 버린다
    let asked = Promise.resolve(); // 마지막으로 물은 것이 답한 때
    let got = null;

    // 한 줄 — `bad` 면 빨강이고, 폴더의 잘못이면 경로 칸의 테두리도
    function say(text, bad = false, folder = bad) {
      el("line").className = bad ? "err" : "mute";
      el("line").textContent = text;
      el("path").classList.toggle("bad", folder);
    }

    // 브랜치 칸 — 고를 것이 없으면 감춘다
    function fill(rows) {
      const pick = el("branch");
      pick.parentElement.hidden = pick.disabled = !rows.length;
      pick.innerHTML = rows.map(([value, text, chosen]) => `<option value="${esc(value)}"${chosen ? " selected" : ""}>${esc(text)}</option>`).join("") || "<option></option>";
    }

    // 고른 브랜치의 한 줄
    function said() {
      const branch = el("branch").value;
      if (branch && !got.repo.branches.includes(branch)) return say(`The branch ${branch} is not in ${got.path} now. Choose another.`, true);
      const from = branch ? `on ${branch}` : `at ${got.repo.commit.slice(0, 7)}`;
      say(`A git repository. The flow works in its own copy of what is committed ${from}; this folder is not changed.`);
    }

    async function ask(path) {
      try {
        const r = await fetch("/api/folder?path=" + encodeURIComponent(path));
        const b = await r.json();
        return r.ok ? b : String(b.detail || "HTTP " + r.status);
      } catch (e) {
        return String(e);
      }
    }

    // 적힌 폴더를 `wait` 뒤에 묻고 그린다. `want` 는 고를 브랜치, 없으면 지금 checkout 한 것 — 없어진 이름도 남긴다(몰래 바꾸지 않는다)
    async function draw(want, wait, mine) {
      const path = el("path").value.trim();
      if (wait || !path) fill([]);
      say("");
      if (!path) {
        el("line").innerHTML = empty;
        return;
      }
      if (wait) await new Promise((r) => setTimeout(r, wait));
      if (mine !== turn) return;
      const found = await ask(path);
      if (mine !== turn || !el("line")) return;
      const repo = found.repo;
      if (!repo) fill([]);
      if (typeof found === "string") return say(found, true);
      if (!repo) return say("A folder. The flow works in its own copy of its files, kept in git; this folder is not changed.");
      got = found;
      const chosen = want || repo.branch;
      const rows = repo.branches.map((b) => [b, b === repo.branch ? `${b} (checked out)` : b, b === chosen]);
      if (!repo.branch) rows.unshift(["", `${repo.commit.slice(0, 7)} (checked out)`, !chosen]);
      if (chosen && !repo.branches.includes(chosen)) rows.unshift([chosen, `${chosen} (not there now)`, true]);
      fill(rows);
      said();
      if (chosen !== want) el("branch").dispatchEvent(new Event("input", { bubbles: true })); // 보이는 것이 적히는 것이다
    }
    const look = (want = "", wait = 0) => (asked = draw(want, wait, ++turn));

    return { say, said, look, answered: () => asked };
  }

  function setGoalText(F, text) {
    if (text.trim()) F.goal = { ...(F.goal || kept || { ...DEFAULT, thinking: "off" }), text };
    else if (F.goal) {
      kept = F.goal;
      delete F.goal;
    }
  }

  // 그 칸(input·change 의 대상 ``t``)이면 고침을 F 에 옮긴다 → 그 칸이었는가. 글자 칸(`data-goal`)은 다시 그리지 않는다 — 커서를 빼앗지 않게
  function editGoal(F, t) {
    const key = t.dataset.goal;
    if (key === "text") {
      setGoalText(F, t.value);
      typed("goal", t.value);
      document.querySelectorAll("[data-goal-model],[data-goal-think],[data-goal=tasks],[data-goal=folder]").forEach((el) => {
        el.disabled = !F.goal;
      });
    } else if (key === "tasks") {
      F.goal.tasks = Number(t.value);
    } else if (key === "folder") {
      const folder = t.value.trim();
      if (folder) F.goal.folder = folder;
      else delete F.goal.folder;
      lookSoon(F);
    } else if (t.dataset.goalModel !== undefined) {
      const c = pickList(F.goal)[+t.value];
      if (c) Object.assign(F.goal, { endpoint: c.endpoint, model: c.model });
    } else if (t.dataset.goalThink !== undefined) {
      F.goal.thinking = t.checked ? "on" : "off";
    } else return false;
    return true;
  }

  // 흐름 F 의 방과 감사와 목표가 쓰는 서버마다 `at_once` — 1 이면 정의에 없고, 하나도 없으면 열쇠가 없다
  const atOnce = (F, server) => (F.at_once || {})[server] ?? 1;
  function atOnceBox(F) {
    const lines = F.steps.filter((s) => s.by !== "human").flatMap((s) => s.models);
    const servers = new Set([...lines, F.auditor, F.goal].map((m) => m && m.endpoint).filter(Boolean));
    const row = (sv) =>
      `<label style="display:flex;gap:6px;align-items:center;font-size:13px">${esc(sv)}` +
      `<input type="number" data-at-once="${esc(sv)}" aria-label="Rooms at once on ${esc(sv)}" min="1" value="${esc(atOnce(F, sv))}" style="width:56px"></label>`;
    return (
      `<section><h2>Rooms at once</h2><div style="display:flex;flex-wrap:wrap;gap:6px 16px">${[...servers].map(row).join("")}</div>` +
      '<p class="mute" style="margin:8px 0 0;font-size:13px">How many rooms of this flow may work on a server at the same time. The auditor, the wiki tidy and the model of the goal count as one each. ' +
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

  return { esc, load, tools, wikiBox, editWiki, tidies, auditorPicker, editAuditor, atOnce, atOnceBox, editAtOnce, goalBox, editGoal, goalTasks, folderField, writerPicker, editWriter, writeBox, typed, clickWrite, pickList, options, picker, edit, entrant, def: () => DEFAULT };
})();
