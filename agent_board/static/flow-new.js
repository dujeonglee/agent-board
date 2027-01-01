// 흐름의 초안 화면 (v1.58.0) — 시안(flow-prompt-only-prototype.html)의 newflow 를 옮긴 것.
// 초안은 하나, 파일 하나(`flows/.draft/flow.json`). 고칠 때마다 0.4 초 묶어 통째로 저장하고(PUT /api/draft),
// 검사의 한 문장과 그림은 저장의 답으로만 바뀐다 — 판정과 그림은 서버 하나(`drafts.check`, `definition.picture`).
(function () {
  "use strict";
  const $root = document.getElementById("draft");
  // 초안 — flow.json 의 모양 그대로 {name, rules, steps: [{name, by, models: [{endpoint, model, thinking,
  // angle}], ends, rounds, tools_off, prompt, to}]} 에
  // 고르면 auditor(감사 모델 {endpoint, model, thinking}), 1 이 아닌 서버가 있으면 at_once({서버: 수}), 적었으면 wiki(이름)와 껐으면 tidy(false), goal(목표), 그리고
  // 초안에만 있는 writer(프롬프트를 쓰는 모델 {endpoint, model, thinking}) 하나 — Create 가 흐름에 옮기지 않는다
  let D = null;
  // 서버·모델 고르기는 흐름 고치기 화면과 함께 쓴다(flow-pick.js) — 기본 서버·모델은 FlowPick.def()
  const { esc, picker, edit, tools, wikiBox, editWiki, auditorPicker, editAuditor, atOnceBox, editAtOnce, goalBox, editGoal, writerPicker, editWriter, writeBox, typed, clickWrite } = window.FlowPick;
  let saved = { check: null, picture: "" };

  // ── 저장 ──
  let timer = null;
  let saving = Promise.resolve();
  function body() {
    // 사람 단계에는 모델 줄·프롬프트가 없다(`ends` 는 모델이 여럿일 때, `rounds` 는 투표일 때만 있다)
    return {
      name: D.name,
      rules: D.rules,
      writer: D.writer,
      auditor: D.auditor,
      at_once: D.at_once,
      wiki: D.wiki,
      tidy: D.tidy,
      goal: D.goal,
      steps: D.steps.map((s) =>
        s.by === "human"
          ? { name: s.name, by: "human", to: s.to }
          : { name: s.name, by: "model", models: s.models, ends: s.ends, rounds: s.rounds, tools_off: s.tools_off, prompt: s.prompt, to: s.to }
      ),
    };
  }
  function saveSoon() {
    clearTimeout(timer);
    timer = setTimeout(saveNow, 400);
  }
  function saveNow() {
    clearTimeout(timer);
    timer = null;
    const sent = JSON.stringify(body());
    saving = saving.then(() =>
      fetch("/api/draft", { method: "PUT", headers: { "Content-Type": "application/json" }, body: sent })
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error("HTTP " + r.status))))
        .then((got) => {
          saved = got;
          showSaved();
        })
        .catch((e) => {
          saved = { check: "The draft was not saved: " + e.message, picture: saved.picture };
          showSaved();
        })
    );
    return saving;
  }
  function flush() {
    return timer ? saveNow() : saving;
  }

  function showSaved() {
    const pic = document.getElementById("pic");
    if (pic) pic.innerHTML = saved.picture || "";
    const el = document.getElementById("check");
    if (!el) return;
    el.className = saved.check ? "err" : "okline";
    el.textContent = saved.check || "Ready to create. The flow starts stopped and empty; you give it tasks on its screen.";
    document.getElementById("create").disabled = !!saved.check;
  }

  // ── 그리기 ──
  // 건을 닫는 모델 단계인가 — 마지막 단계이고 모델이 한다(definition.closes). 마지막 카드의 `You close the task` 가 정하고,
  // 따로 저장하는 값은 없다: 마지막 단계의 `by` 가 그 스위치다
  const closes = (i) => i === D.steps.length - 1 && D.steps[i].by === "model";
  // 옮기고 더할 수 있는 마지막 자리 — 사람이 닫으면 그 카드는 언제나 끝이라 그 앞까지
  const end = () => D.steps.length - (closes(D.steps.length - 1) ? 1 : 2);
  function dests(i) {
    const s = D.steps[i];
    const last = i === D.steps.length - 1;
    const cands = D.steps.filter((p, j) => j !== i && p.name);
    if (!cands.length) return "";
    const below = !last && D.steps[i + 1].name;
    const n = s.to.length;
    const say = closes(i)
      ? n
        ? "— or it closes the task."
        : "— nothing chosen: it can only close the task."
      : s.by === "human"
        ? n
          ? "— one button for each."
          : last
            ? ""
            : "— nothing chosen: one button, on to " + esc(below || "the step below") + "."
        : n === 0
          ? "— nothing chosen: when done, on to " + esc(below || "the step below") + "."
          : n === 1
            ? "— when done, always there."
            : "— this step chooses one and writes why.";
    return (
      `<div class="backs"><span class="mute">${last ? "Can send back to:" : "Sends the task to:"}</span>` +
      cands
        .map(
          (p) =>
            `<label><input type="checkbox" data-to="${i}" value="${esc(p.name)}"${s.to.includes(p.name) ? " checked" : ""}>${esc(p.name)}</label>`
        )
        .join("") +
      `<span class="mute">${say}</span></div>`
    );
  }

  function render() {
    const last = D.steps.length - 1;
    let h =
      '<div class="bar"><h1>New flow</h1></div>' +
      (note ? `<p class="mute">${esc(note)}</p>` : "") +
      `<section><div class="fields"><label>Name<input type="text" data-f="name" value="${esc(D.name)}" placeholder="write-up"></label>` +
      writerPicker(D.writer) +
      "</div></section>" +
      goalBox(D) +
      '<section><h2>Picture</h2><div id="pic"></div></section>' +
      '<section><h2>Steps</h2><p class="mute" style="margin:0 0 8px">A task goes through the steps from top to bottom. Each model step gets its own room and reads what the steps before it wrote.</p><div class="steps">';
    D.steps.forEach((s, i) => {
      const you = s.by === "human";
      const fixed = i === last && you; // 건을 닫는 사람 카드 — 옮기거나 지우지 않는다
      h +=
        `<div class="step${you ? " you" : ""}"><div class="head"><span class="num">${i + 1}</span>` +
        `<input type="text" data-s="${i}" data-k="name" value="${esc(s.name)}" placeholder="step name">` +
        (i === last
          ? `<span class="chip${you ? " you" : ""}">${you ? "You · last" : "closes the task"}</span>` +
            `<label style="display:flex;gap:4px;align-items:center;font-size:13px"><input type="checkbox" data-you-close${you ? " checked" : ""}>You close the task</label>`
          : `<span class="seg"><button data-who="${i}" data-v="model" class="${you ? "" : "on"}">Model</button>` +
            `<button data-who="${i}" data-v="human" class="${you ? "on" : ""}"${i === 0 ? " disabled" : ""}>You</button></span>`) +
        (fixed
          ? ""
          : `<button data-mv="${i}" data-d="-1"${i === 0 ? " disabled" : ""} aria-label="Move up">↑</button>` +
            `<button data-mv="${i}" data-d="1"${i >= end() ? " disabled" : ""} aria-label="Move down">↓</button>` +
            `<button data-rm="${i}"${last < 2 ? " disabled" : ""} aria-label="Remove step">✕</button>`) +
        "</div>" +
        (you ? "" : picker(s, i) + tools(s, i)) +
        (you
          ? `<div class="mute" style="font-size:13px">${
              fixed
                ? "You read what the steps wrote and press Accept, which ends the task, or send it back with a reason."
                : "You read what the steps wrote and send the task on with a button."
            }</div>`
          : `<textarea data-s="${i}" data-k="prompt" placeholder="What this step does, in your own words. You can tell it to clone a repository, write and run scripts, search the web — anything a room can do.">${esc(s.prompt)}</textarea>` +
            writeBox(D, i)) +
        `<div data-dests="${i}">${dests(i)}</div>` +
        (closes(i) ? '<div class="mute" style="font-size:13px">You can still drop a task on its page.</div>' : "") +
        "</div>";
      if (i === end()) h += '<div class="down"><button data-act="add">+ Add step</button></div>';
      else if (i < last) h += '<div class="down">↓</div>';
    });
    h +=
      "</div></section>" +
      `<section><details${D.rules ? " open" : ""}><summary>Rules for every step (optional)</summary>` +
      `<textarea data-f="rules" placeholder="Added to every step's prompt. For example: answer in Korean; never push to main.">${esc(D.rules)}</textarea></details></section>` +
      wikiBox(D) +
      auditorPicker(D, "") +
      atOnceBox(D) +
      '<section><div id="check"></div><div id="confirm"></div><div id="actions"><div class="btns" style="margin-top:8px">' +
      '<button class="primary" id="create" data-act="create">Create flow</button>' +
      '<button data-act="board">Back to the board</button>' +
      '<button data-act="discard">Discard</button>' +
      '<span class="mute" style="font-size:13px">The draft is saved as you type.</span></div>' +
      '<div class="mute" style="font-size:13px;margin-top:6px">To start from a preset instead, discard this draft.</div></div></section>';
    $root.innerHTML = h;
    showSaved();
  }

  // 갈 곳에서 없어진 이름·자기 자신을 뺀다(이름을 바꾸거나 단계를 지우거나 옮긴 뒤)
  function fixBacks() {
    const ok = D.steps.map((p) => p.name);
    D.steps.forEach((s) => {
      s.to = s.to.filter((b) => b !== s.name && ok.includes(b));
    });
  }

  // 새 모델 단계의 시작값 — 모델 줄은 위 단계의 첫 줄(관점은 빼고), 첫 단계면 기본. 도구는 ask 만 꺼 둔다(definition.NEW_STEP_OFF)
  function inherit(i) {
    const s = D.steps[i];
    if (s.models.length) return;
    const above = D.steps.slice(0, i).reverse().find((p) => p.by === "model" && p.models.length);
    const from = above ? above.models[0] : { ...window.FlowPick.def(), thinking: "off" };
    s.models = [{ endpoint: from.endpoint, model: from.model, thinking: from.thinking || "off" }];
    s.tools_off = ["ask"];
  }

  function newStep(i) {
    const s = { name: "", by: "model", models: [], prompt: "", to: [] };
    D.steps.splice(i, 0, s);
    inherit(i);
  }

  // 건을 닫는 사람 단계 — 빈 초안의 끝과, `You close the task` 를 켤 때
  const youStep = () => ({ name: "decide", by: "human", models: [], to: [] });

  // ── 고침 ──
  document.addEventListener("input", (e) => {
    const t = e.target;
    if (t.dataset.words !== undefined) {
      words = t.value;
      return;
    }
    if (t.dataset.angle !== undefined || t.dataset.rounds !== undefined) {
      edit(D.steps, t);
    } else if (editAtOnce(D, t) || editWiki(D, t) || (t.dataset.goal && editGoal(D, t))) {
      // 아래에서 저장한다
    } else if (t.dataset.f) {
      D[t.dataset.f] = t.value;
    } else if (t.dataset.k) {
      const s = D.steps[+t.dataset.s];
      const old = s.name;
      s[t.dataset.k] = t.value;
      if (t.dataset.k === "prompt") typed(t.dataset.s, t.value);
      if (t.dataset.k === "name") {
        D.steps.forEach((x) => {
          const j = x.to.indexOf(old);
          if (j >= 0) x.to[j] = t.value;
        });
      }
    } else return;
    saveSoon();
  });

  document.addEventListener("change", (e) => {
    const t = e.target;
    if (!D) return void editWriter(who, t); // 시작 화면
    if (t.dataset.to) {
      const s = D.steps[+t.dataset.to];
      const j = s.to.indexOf(t.value);
      if (t.checked && j < 0) s.to.push(t.value);
      if (!t.checked && j >= 0) s.to.splice(j, 1);
    } else if (t.dataset.pick || t.dataset.think || t.dataset.tool || t.dataset.ends !== undefined) {
      edit(D.steps, t);
    } else if (t.dataset.youClose !== undefined) {
      if (t.checked) D.steps.push(youStep());
      else D.steps.pop();
      fixBacks();
    } else if (editWriter(D.writer, t) || editAuditor(D, t) || (!t.dataset.goal && editGoal(D, t))) {
      // 아래에서 다시 그리고 저장한다
    } else if (t.dataset.k === "name") {
      // 이름이 바뀌면 갈 곳 체크만 다시 그린다 — 전체를 다시 그리면 사용자가 옮겨 간 칸의 커서를 빼앗는다
      fixBacks();
      $root.querySelectorAll("[data-dests]").forEach((el) => {
        el.innerHTML = dests(+el.dataset.dests);
      });
      saveSoon();
      return;
    } else return;
    render();
    saveSoon();
  });

  document.addEventListener("click", async (e) => {
    const t = e.target.closest("[data-act],[data-who],[data-mv],[data-rm],[data-gen],[data-undo],[data-model-add],[data-model-del],[data-open-tools]");
    if (!t || !$root.contains(t)) return;
    const a = t.dataset.act;
    // 시작 화면의 버튼 — 초안이 아직 없다(D 가 없다)
    if (a === "blank") return startBlank();
    if (a === "preset") {
      const p = PRESETS[+t.dataset.i];
      return begin(p.name, p.flow);
    }
    if (a === "write-flow") return writeFlow();
    if (a === "stop-flow") return asking.abort();
    if (a === "delete-preset") {
      const r = await fetch("/api/presets/" + encodeURIComponent(PRESETS[+t.dataset.i].name), {
        method: "DELETE",
      });
      if (!r.ok) {
        const b = await r.json().catch(() => ({}));
        document.getElementById("preset-err").textContent = String(b.detail || "HTTP " + r.status);
        return;
      }
      return showPresets();
    }
    const draft = D;
    if (clickWrite(D, t, D.writer, () => D === draft, drawn)) return;
    if (t.dataset.step) {
      edit(D.steps, t);
    } else if (t.dataset.who) {
      const i = +t.dataset.who;
      D.steps[i].by = t.dataset.v;
      if (t.dataset.v === "model") inherit(i);
      fixBacks();
    } else if (t.dataset.mv) {
      const i = +t.dataset.mv;
      const j = i + +t.dataset.d;
      [D.steps[i], D.steps[j]] = [D.steps[j], D.steps[i]];
      if (D.steps[0].by !== "model") {
        D.steps[0].by = "model";
        inherit(0);
      }
      fixBacks();
    } else if (t.dataset.rm) {
      D.steps.splice(+t.dataset.rm, 1);
      if (D.steps[0].by !== "model") {
        D.steps[0].by = "model";
        inherit(0);
      }
      fixBacks();
    } else if (a === "add") {
      newStep(end() + 1);
    } else if (a === "board") {
      await flush();
      location.href = "/";
      return;
    } else if (a === "discard") {
      askDiscard(true);
      return;
    } else if (a === "keep") {
      askDiscard(false);
      return;
    } else if (a === "discard-yes") {
      await discard();
      return;
    } else if (a === "create") {
      await create();
      return;
    } else return;
    render();
    saveSoon();
  });

  function drawn(changed) {
    render();
    if (changed) saveSoon();
  }

  async function create() {
    await flush();
    if (saved.check) return;
    const r = await fetch("/api/draft/create", { method: "POST" });
    const b = await r.json().catch(() => ({}));
    if (r.ok) {
      location.href = b.url;
      return;
    }
    saved = { check: String(b.detail || "HTTP " + r.status), picture: saved.picture };
    showSaved();
  }

  // Discard 의 확인 — 화면 안에서 한 번 묻는다
  function askDiscard(on) {
    document.getElementById("actions").style.display = on ? "none" : "";
    document.getElementById("confirm").innerHTML = on
      ? '<div class="decide" style="margin-top:8px"><div>Discard this draft? What you typed here is removed.</div><div class="btns">' +
        '<button class="primary" data-act="discard-yes">Discard the draft</button>' +
        '<button data-act="keep">Keep editing</button></div></div>'
      : "";
  }

  // 초안을 버리고 시작 화면으로. 저장을 먼저 끝낸다 — 버린 뒤에 닿으면 초안이 되살아난다
  async function discard() {
    const draft = D;
    const kept = flush();
    D = null;
    $root.inert = true;
    await kept;
    let why = "";
    try {
      const r = await fetch("/api/draft", { method: "DELETE" });
      if (!r.ok) why = String((await r.json().catch(() => ({}))).detail || "HTTP " + r.status);
    } catch (err) {
      why = String(err);
    }
    $root.inert = false;
    if (!why) {
      note = "";
      who = null;
      saved = { check: null, picture: "" };
      await showPresets();
      return;
    }
    D = draft;
    saved = { check: "The draft was not discarded: " + why, picture: saved.picture };
    askDiscard(false);
    showSaved();
  }

  // ── 시작 ── 서버·모델 목록(새 방 폼과 같은 출처) → 초안(없으면 빈 것을 만들어 저장)
  async function start() {
    await window.FlowPick.load();
    const got = await fetch("/api/draft").then((r) => r.json());
    if (got.flow) {
      D = got.flow;
      D.name = D.name || "";
      D.rules = D.rules || "";
      D.steps = Array.isArray(D.steps) ? D.steps : [];
      D.steps.forEach((s) => {
        s.to = Array.isArray(s.to) ? s.to : [];
        s.prompt = s.prompt || "";
        s.models = Array.isArray(s.models) ? s.models : [];
      });
      saved = { check: got.check, picture: got.picture };
      const fresh = !D.writer;
      D.writer = D.writer || { ...window.FlowPick.def(), thinking: "off" }; // 기본은 보드의 기본 서버·기본 모델
      render();
      if (fresh) saveNow();
    } else {
      await showPresets(); // 초안이 없다 — 무엇에서 시작할지 고른다(글, Blank, 프리셋)
    }
  }

  // ── 시작 화면 (v1.60.0) — 초안이 없을 때만. 프리셋은 초안의 시작값이다: 고르면 초안에 복사되고, 그 뒤로는 관계가 없다.
  let PRESETS = [];
  // 글로 시작하기 (v1.84.0) — 흐름이 할 일을 적으면 모델이 초안을 쓴다(POST /api/write-flow). 답은 프리셋의 모양이고, 프리셋처럼 초안이 된다
  let words = ""; // 적은 글 — 쓰지 못해도 남는다
  let who = null; // 쓰는 모델 — 초안의 writer 로 이어진다
  let asking = null; // 쓰는 동안의 AbortController — 끊으면 보드가 그 런을 끝낸다
  let refused = ""; // 쓰지 못한 까닭의 한 문장
  let note = ""; // 모델이 쓴 초안의 맨 위 한 줄 — 저장하지 않는다
  // 감사가 쓴 프리셋의 보고 글과 단계마다의 까닭 — 모델이 쓴 글이라 글자 그대로 보인다
  function auditReport(p) {
    const why = Object.entries(p.why).map(([step, text]) => `${step}: ${text}`);
    if (!p.audit && !why.length) return "";
    const text = (t) => `<div style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(t)}</div>`;
    return (
      "<details><summary>Audit report</summary>" +
      (p.audit ? text(p.audit) : "") +
      (why.length ? `<b>Why the steps changed</b>${text(why.join("\n"))}` : "") +
      "</details>"
    );
  }
  async function showPresets() {
    who = who || { ...window.FlowPick.def(), thinking: "off" };
    PRESETS = await fetch("/api/presets")
      .then((r) => (r.ok ? r.json() : []))
      .catch(() => []);
    drawStart();
  }
  async function writeFlow() {
    const mine = (asking = new AbortController());
    const by = who.model;
    refused = "";
    drawStart();
    let got = null;
    try {
      const r = await fetch("/api/write-flow", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: words, writer: who }),
        signal: mine.signal,
      });
      const b = await r.json().catch(() => ({}));
      if (r.ok) got = b;
      else refused = String(b.detail || "HTTP " + r.status);
    } catch (e) {
      if (!mine.signal.aborted) refused = String(e);
    }
    if (asking !== mine) return; // 그 사이 다른 것으로 시작했다
    asking = null;
    if (!got) return drawStart();
    note = got.preset
      ? `The preset ${got.preset} does this. The draft starts from it: its prompts are already tested.`
      : `Written from your words by ${by}. Check the steps and where each sends the task. Each step holds one or two lines: write its prompt with "Write the prompt from this", or write it yourself.`;
    begin(got.preset || "", got.flow);
  }
  function drawStart() {
    const row = (p, i) =>
      `<div class="preset${p.problem ? " off" : ""}"><div class="what"><b>${esc(p.name)}` +
      (p.yours ? ' <span class="mute">· yours</span>' : "") +
      "</b>" +
      (p.description ? `<span>${esc(p.description)}</span>` : "") +
      (p.steps.length ? `<span class="mute">${esc(p.steps.join(" → "))}</span>` : "") +
      (p.problem ? `<span class="err">${esc(p.problem)}</span>` : "") +
      auditReport(p) +
      `</div><button data-act="preset" data-i="${i}"${p.problem ? " disabled" : ""}>Start</button>` +
      (p.yours ? `<button data-act="delete-preset" data-i="${i}">Delete</button>` : "") +
      "</div>";
    $root.innerHTML =
      '<div class="bar"><h1>New flow</h1></div><section><h2>Describe the flow</h2>' +
      `<textarea data-words aria-label="Describe the flow" placeholder="What should the flow do? For example: research a topic with three models and keep the best result, write it up, check it, and I accept at the end.">${esc(words)}</textarea>` +
      `<div class="fields">${writerPicker(who, "Written by")}</div><div class="btns" style="margin-top:8px">` +
      (asking
        ? '<button data-act="stop-flow">Stop</button><span class="mute">Writing the flow…</span>'
        : '<button class="primary" data-act="write-flow">Write the flow</button>') +
      `<span class="err">${esc(refused)}</span></div>` +
      '<p class="mute" style="font-size:13px">A model writes a draft: the steps, who does each and where each sends the task. You check it and change it before you create the flow.</p></section>' +
      "<section><h2>Or start from</h2>" +
      '<div class="preset"><div class="what"><b>Blank</b><span>One model step and your step.</span></div>' +
      '<button data-act="blank">Start</button></div>' +
      PRESETS.map(row).join("") +
      '<span class="err" id="preset-err"></span></section>';
  }

  // 시작 화면을 떠난다 — 쓰던 것은 그만둔다
  function leave() {
    if (asking) asking.abort();
    asking = null;
    words = refused = "";
  }

  // 빈 초안 — 모델 단계 하나(보드 기본 서버·모델)와 사람 단계 하나
  function startBlank() {
    leave();
    D = { name: "", rules: "", writer: who, steps: [] };
    newStep(0);
    D.steps.push(youStep());
    render();
    saveNow();
  }

  // 프리셋 모양의 정의에서 — 모델 줄마다 보드의 기본 서버·모델(빈 초안의 첫 단계와 같은 규칙), 나머지는 그대로
  function begin(name, flow) {
    leave();
    const DEFAULT = window.FlowPick.def();
    D = {
      name,
      rules: flow.rules || "",
      writer: who,
      steps: flow.steps.map((s) =>
        s.by === "human"
          ? { name: s.name, by: "human", models: [], to: s.to || [] }
          : {
              name: s.name,
              by: "model",
              models: s.models.map((m) => ({ ...m, ...DEFAULT, thinking: m.thinking || "off" })),
              ends: s.ends,
              rounds: s.rounds,
              tools_off: s.tools_off,
              prompt: s.prompt || "",
              to: s.to || [],
            }
      ),
    };
    render();
    saveNow();
  }
  start();
})();
