// 흐름 고치기 화면 (v1.61.0) — 멈춘 흐름의 flow.json 을 그 자리에서. 고칠 수 있는 것은 모델 단계의 모델 줄(서버·모델·
// 사고·관점, 더하고 빼기)·끝내는 법·꺼 두는 도구·프롬프트와 흐름의 rules·감사 모델(auditor)·at_once·wiki(와 tidy)·목표(goal) 뿐이고, 단계의 이름·갈 곳은 읽기만 한다(구조 칸이 없다 — 저장도 구조가 다르면 거절한다).
// Review changes → 저장 전 확인(바뀌는 것, 다시 뜰 방 — POST /api/flows/<이름>/preview, 쓰지 않는다) → Save
// (POST /f/<이름>/modify) → 멈춘 흐름 화면. 거절은 한 문장으로, 적던 내용은 칸에 남는다.
(function () {
  "use strict";
  const $root = document.getElementById("modify");
  const NAME = $root.dataset.flow;
  const { esc, picker, edit, entrant, tools, wikiBox, editWiki, tidies, auditorPicker, editAuditor, atOnce, atOnceBox, editAtOnce, goalBox, editGoal, goalTasks, writerPicker, editWriter, writeBox, typed, clickWrite } = window.FlowPick;
  let ORIG = null; // 불러온 정의 — 바뀐 것을 보이는 데만 쓴다
  let F = null; // 고치는 정의
  let W = null; // 글을 써 주는 모델(Prompt writer) — 이 화면에만 있다. 정의가 아니라 저장하지 않는다
  let RUNNING = false;

  // 단계 i 의 갈 곳 — `to`, 비면 바로 아래 단계 하나, 마지막 단계면 없음(definition.destinations 와 같은 규칙)
  function dests(i) {
    const s = F.steps[i];
    if (s.to && s.to.length) return s.to;
    return i + 1 < F.steps.length ? [F.steps[i + 1].name] : [];
  }

  // 단계의 뒤 — 갈 곳, 모델이 하는 마지막 단계면 건을 닫는 것도(흐름 화면의 serve.leads_to 와 같은 말)
  function leadsTo(i) {
    const to = dests(i).join(", ");
    if (i === F.steps.length - 1 && F.steps[i].by === "model") return to ? `sends to ${to}, or closes the task` : "closes the task";
    return to ? "sends to " + to : "the end";
  }

  function render() {
    let h =
      `<div class="bar"><h1>Modify ${esc(NAME)}</h1><span class="chip ${RUNNING ? "run" : "stop"}">${RUNNING ? "Running" : "Stopped"}</span></div>` +
      '<p class="mute" style="margin:0 0 8px">You can change each step\'s models (server, model, thinking, angle), how several models end, the tools that are off, the prompt, the rules, the auditor, the rooms at once, the wiki and the goal. ' +
      "To change the steps themselves, make a new flow.</p>" +
      `<section><div class="fields">${writerPicker(W)}</div></section>` +
      goalBox(F) +
      '<section><div class="steps">';
    F.steps.forEach((s, i) => {
      const you = s.by === "human";
      h +=
        `<div class="step${you ? " you" : ""}"><div class="head"><span class="num">${i + 1}</span><b>${esc(s.name)}</b>` +
        (you ? '<span class="chip you">you</span>' : "") +
        `<span class="mute" style="font-size:13px">${esc(leadsTo(i))}</span></div>` +
        (you
          ? '<div class="mute" style="font-size:13px">Nothing to change.</div>'
          : picker(s, i) + tools(s, i) + `<textarea data-s="${i}" data-k="prompt">${esc(s.prompt || "")}</textarea>` + writeBox(F, i)) +
        "</div>";
    });
    h +=
      "</div></section>" +
      `<section><h2>Rules</h2><textarea data-f="rules" placeholder="Added to every step's prompt.">${esc(F.rules || "")}</textarea></section>` +
      wikiBox(F) +
      auditorPicker(F, NAME) +
      atOnceBox(F) +
      '<section><div id="confirm"></div><div class="btns" id="actions" style="margin-top:8px">' +
      '<button class="primary" data-act="review">Review changes</button>' +
      `<button data-act="cancel">Cancel</button><span class="err" id="err">${RUNNING ? esc("The flow is running. Stop it to save these changes.") : ""}</span>` +
      "</div></section>";
    $root.innerHTML = h;
  }

  // 단계마다 바뀐 것 — "server a → b", "model a → b", "thinking off → on", "prompt edited"; 모델이 여럿이면 참가자의 이름을
  // 앞에 달고, 더하거나 뺀 줄은 "model C added"·"model C removed", 끝내는 법은 "ends by
  // merge → vote"·"rounds 10 → 4"; 그리고 "rules edited",
  // "tools off ask → ask, edit_file", "auditor none → 서버 · 모델 (thinking on)", "rooms at once on omlx 1 → 2",
  // "wiki none → agent-cli", "tidy when a task closes on → off", "goal added"·"goal removed"·"goal text edited",
  // "goal model 서버 · 모델 (thinking off) → …", "goal tasks per Start 10 → 3", "goal starts from an empty room → /my/project (main)"
  const toolsOff = (s) => [...(s.tools_off || [])].sort().join(", ") || "none";
  function changes() {
    const out = [];
    F.steps.forEach((s, i) => {
      if (s.by === "human") return;
      const o = ORIG.steps[i];
      const what = [];
      const several = s.models.length > 1 || o.models.length > 1;
      for (let k = 0; k < Math.max(s.models.length, o.models.length); k++) {
        const [now, was] = [s.models[k], o.models[k]];
        const who = several ? entrant(k) + " " : "";
        if (!was) what.push(`model ${who}added (${now.endpoint} · ${now.model})`);
        else if (!now) what.push(`model ${who}removed`);
        else {
          if (now.endpoint !== was.endpoint) what.push(`${who}server ${was.endpoint} → ${now.endpoint}`);
          if (now.model !== was.model) what.push(`${who}model ${was.model} → ${now.model}`);
          if ((now.thinking || "off") !== (was.thinking || "off")) what.push(`${who}thinking ${was.thinking || "off"} → ${now.thinking || "off"}`);
          if ((now.angle || "") !== (was.angle || "")) what.push(`${who}angle edited`);
        }
      }
      if (s.ends && o.ends && s.ends !== o.ends) what.push(`ends by ${o.ends} → ${s.ends}`);
      if (s.ends === "vote" && o.ends === "vote" && s.rounds !== o.rounds) what.push(`rounds ${o.rounds ?? 10} → ${s.rounds}`);
      if ((s.prompt || "") !== (o.prompt || "")) what.push("prompt edited");
      if (toolsOff(s) !== toolsOff(o)) what.push(`tools off ${toolsOff(o)} → ${toolsOff(s)}`);
      if (what.length) out.push(`${s.name}: ${what.join(", ")}`);
    });
    if ((F.rules || "") !== (ORIG.rules || "")) out.push("rules edited");
    const auditor = (x) => (x ? `${x.endpoint} · ${x.model} (thinking ${x.thinking || "off"})` : "none");
    if (auditor(F.auditor) !== auditor(ORIG.auditor)) out.push(`auditor ${auditor(ORIG.auditor)} → ${auditor(F.auditor)}`);
    for (const sv of Object.keys({ ...ORIG.at_once, ...F.at_once })) {
      if (atOnce(F, sv) !== atOnce(ORIG, sv)) out.push(`rooms at once on ${sv} ${atOnce(ORIG, sv)} → ${atOnce(F, sv)}`);
    }
    if (F.wiki !== ORIG.wiki) out.push(`wiki ${ORIG.wiki || "none"} → ${F.wiki || "none"}`);
    const tidy = (x) => (tidies(x) ? "on" : "off");
    const was = ORIG.wiki ? tidy(ORIG) : "on"; // 새로 적은 wiki 는 켜진 채로 시작한다
    if (F.wiki && tidy(F) !== was) out.push(`tidy when a task closes ${was} → ${tidy(F)}`);
    const [g, h] = [F.goal, ORIG.goal];
    if (g && !h) out.push(`goal added (${goalModel(g)}, ${goalTasks(g)} per Start, starts from ${goalFolder(g)})`);
    else if (!g && h) out.push("goal removed");
    else if (g) {
      if (g.text !== h.text) out.push("goal text edited");
      if (goalModel(g) !== goalModel(h)) out.push(`goal model ${goalModel(h)} → ${goalModel(g)}`);
      if (goalTasks(g) !== goalTasks(h)) out.push(`goal tasks per Start ${goalTasks(h)} → ${goalTasks(g)}`);
      if (goalFolder(g) !== goalFolder(h)) out.push(`goal starts from ${goalFolder(h)} → ${goalFolder(g)}`);
    }
    return out;
  }
  const goalModel = (g) => `${g.endpoint} · ${g.model} (thinking ${g.thinking || "off"})`;
  const goalFolder = (g) => (g.folder || "an empty room") + (g.branch ? ` (${g.branch})` : "");

  function say(text) {
    document.getElementById("err").textContent = text;
  }
  function hideConfirm() {
    document.getElementById("confirm").innerHTML = "";
    document.getElementById("actions").style.display = "";
  }

  async function review() {
    say("");
    const what = changes();
    if (!what.length) return say("Nothing has changed.");
    let got;
    try {
      const r = await fetch("/api/flows/" + encodeURIComponent(NAME) + "/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(F),
      });
      got = await r.json();
      if (!r.ok) return say(String(got.detail || "HTTP " + r.status));
    } catch (e) {
      return say(String(e));
    }
    if (got.problem) return say(got.problem);
    const n = got.restart.length;
    const rooms = n
      ? (n === 1
          ? "1 room will restart with the new settings and keep its conversation:"
          : `${n} rooms will restart with the new settings and keep their conversations:`) +
        `<ul>${got.restart.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>The other rooms are not touched.`
      : "No room needs to restart.";
    document.getElementById("confirm").innerHTML =
      '<div class="decide"><b>Save these changes?</b>' +
      `<ul>${what.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` +
      `<div>${rooms}</div>` +
      '<div class="btns" style="margin-top:8px"><button class="primary" data-act="save">Save</button>' +
      '<button data-act="back">Back</button></div></div>';
    document.getElementById("actions").style.display = "none";
  }

  async function save() {
    let r, b;
    try {
      r = await fetch("/f/" + encodeURIComponent(NAME) + "/modify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(F),
      });
      b = await r.json().catch(() => ({}));
    } catch (e) {
      hideConfirm();
      return say(String(e));
    }
    if (r.ok) {
      location.href = b.url;
      return;
    }
    hideConfirm();
    say(String(b.detail || "HTTP " + r.status));
  }

  // ── 고침 ── 적던 것이 바뀌면 열린 확인은 낡았다 — 닫는다
  document.addEventListener("input", (e) => {
    const t = e.target;
    if (editAtOnce(F, t) || editWiki(F, t) || (t.dataset.goal && editGoal(F, t))) return hideConfirm();
    if (t.dataset.angle !== undefined || t.dataset.rounds !== undefined) edit(F.steps, t);
    else if (t.dataset.k) {
      F.steps[+t.dataset.s][t.dataset.k] = t.value;
      typed(t.dataset.s, t.value); // 글자 칸은 프롬프트뿐이다
    }
    else if (t.dataset.f) F[t.dataset.f] = t.value;
    else return;
    hideConfirm();
  });
  document.addEventListener("change", (e) => {
    const t = e.target;
    if (editWriter(W, t)) return;
    if (editAuditor(F, t) || (!t.dataset.goal && editGoal(F, t))) return render(); // 확인도 함께 닫힌다
    if (!t.dataset.pick && !t.dataset.think && !t.dataset.tool && t.dataset.ends === undefined) return;
    edit(F.steps, t);
    if (!t.dataset.think) return render(); // 서버가 바뀌면 `Rooms at once` 의 줄도 바뀐다
    hideConfirm();
  });
  document.addEventListener("click", async (e) => {
    const t = e.target.closest("[data-act],[data-gen],[data-undo],[data-model-add],[data-model-del],[data-open-tools]");
    if (!t || !$root.contains(t)) return;
    if (clickWrite(F, t, W, () => true, render)) return;
    if (t.dataset.step) {
      edit(F.steps, t);
      return render();
    }
    const a = t.dataset.act;
    if (a === "review") await review();
    else if (a === "save") await save();
    else if (a === "back") hideConfirm();
    else if (a === "cancel") location.href = "/f/" + encodeURIComponent(NAME) + "/";
  });

  async function start() {
    await window.FlowPick.load();
    const got = await fetch("/api/flows/" + encodeURIComponent(NAME)).then((r) => r.json());
    ORIG = got.flow;
    F = JSON.parse(JSON.stringify(got.flow));
    W = { ...window.FlowPick.def(), thinking: "off" };
    RUNNING = got.running;
    render();
  }
  start();
})();
