// Wiki 화면 (v1.77.0) — agent-cli 가 쌓는 wiki 의 문서(그리는 것은 `wiki-draw.js`)·점검·기다리는 메모·정리 기록을 보이고, 정리에 쓸 모델을 고르고, 정리를 시킨다.
// 읽는 것은 /api/wikis 뿐이다. 고른 wiki 는 주소의 `#<이름>`. 정리가 도는 동안에만 2초마다 다시 읽는다 — 끝난 메모의 기록이 하나씩 나타난다.
(function () {
  "use strict";
  const $root = document.getElementById("wiki");
  const { esc, load, options, pickList } = window.FlowPick;
  const EVERY = 2000;
  let LIST = [];
  let W = null; // 고른 wiki — GET /api/wikis/<이름>
  let err = "";
  let timer = null;
  const open = new Map(); // 펼친 문서 → 그 글

  const at = (rest) => "/api/wikis/" + encodeURIComponent(W.name) + (rest || "");
  const count = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
  const section = (title, body) => `<section><h2>${title}</h2>${body}</section>`;
  const mute = (text) => `<p class="mute" style="margin:4px 0">${text}</p>`;

  function head() {
    const flows = W.flows.map((f) => `<a href="/f/${esc(f)}/">${esc(f)}</a>`);
    const uses = [
      ...(flows.length ? [`flow${flows.length === 1 ? "" : "s"} ${flows.join(", ")}`] : []),
      ...(W.posts.length ? [count(W.posts.length, "post")] : []),
    ];
    const facts = [
      count(W.pages.length, "page"),
      `${count(W.notes, "note")} waiting`,
      ...(W.held ? [`${W.held} held by open tasks`] : []),
      uses.length ? `used by ${uses.join(", ")}` : "not used by any flow or post",
    ];
    return (
      `<div class="bar"><h1>${esc(W.name)}</h1><span class="mute">${facts.join(" · ")}</span></div>` +
      (W.posts.length
        ? `<details><summary>Posts that use it</summary><ul>${W.posts.map((p) => `<li>${esc(p.topic)}</li>`).join("")}</ul></details>`
        : "")
    );
  }

  function tidy() {
    const who = W.tidy_with || {};
    return (
      '<div class="bar" style="margin-top:12px"><label class="bar">Tidy with' +
      `<select data-with>${W.tidy_with ? "" : '<option value="">Choose a model</option>'}${options(who)}</select></label>` +
      `<label><input type="checkbox" data-think${who.thinking === "on" ? " checked" : ""}${W.tidy_with ? "" : " disabled"}> Thinking</label>` +
      `<button class="primary" data-act="tidy"${W.tidying ? " disabled" : ""}>${W.tidying ? "Tidying…" : "Tidy now"}</button>` +
      `<span class="err" id="err">${esc(err)}</span></div>` +
      (W.said ? `<p class="sentence" id="said">${esc(W.said)}</p>` : "")
    );
  }

  // `agent-cli wiki check` 의 문장 그대로 — 고칠 것은 강조하고 참고는 흐리게
  function check() {
    const { problems, notes } = W.check;
    if (!problems.length && !notes.length) return mute("Nothing to fix.");
    const rows = (said, kind) => said.map((s) => `<li class="${kind}">${esc(s)}</li>`).join("");
    return `<ul class="check">${rows(problems, "fix")}${rows(notes, "mute")}</ul>`;
  }

  function pages() {
    if (!W.pages.length) return mute("No pages yet. The first tidy writes them from the notes.");
    return W.pages
      .map(
        (p) =>
          `<details data-page="${esc(p.file)}"${open.has(p.file) ? " open" : ""}><summary><b>${esc(p.file)}</b> <span class="mute">${esc(p.line)}</span></summary>` +
          '<div class="md"></div></details>'
      )
      .join("");
  }

  function log() {
    if (!W.log.length) return mute("Not tidied yet.");
    return (
      W.log.map((e) => `<pre class="entry">${esc(e.replace(/^## /, ""))}</pre>`).join("") +
      (W.older ? mute(`Older entries are in ${esc(W.folder)}/log.md.`) : "")
    );
  }

  function render() {
    if (!LIST.length) {
      $root.innerHTML = mute("No wiki yet. Give a post or a flow a wiki name; it appears here when the flow starts or with the first note.");
      return;
    }
    const row = (w) =>
      `<a href="#${esc(w.name)}" class="item${W && w.name === W.name ? " on" : ""}"><span>${esc(w.name)}</span>` +
      `<span class="mute">${w.tidying ? "Tidying…" : w.notes ? count(w.notes, "note") : ""}</span></a>`;
    $root.innerHTML =
      `<div class="wiki"><nav>${LIST.map(row).join("")}</nav><div>` +
      (W ? head() + tidy() + section("Check", check()) + section("Tidy log", log()) + section("Pages", pages()) : `<p class="err">${esc(err)}</p>`) +
      "</div></div>";
    const files = W ? W.pages.map((p) => p.file) : [];
    for (const [file, text] of open) spot(file)?.querySelector(".md").append(window.WikiDraw.body(text, files, render));
  }

  const spot = (file) => $root.querySelector(`[data-page="${CSS.escape(file)}"]`);

  // 문서를 펼친다 — 글을 읽은 뒤에. 그사이 사라졌으면 화면을 다시 읽는다
  async function unfold(file) {
    const url = at("/pages/" + encodeURIComponent(file));
    const name = W.name;
    try {
      const { text } = await ask("GET", url);
      if (!W || W.name !== name) return;
      open.set(file, text);
    } catch {
      return look();
    }
    render();
  }

  async function ask(method, url, body) {
    const r = await fetch(url, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body && JSON.stringify(body),
    });
    const got = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(String(got.detail || "HTTP " + r.status));
    return got;
  }

  // 다시 읽고, 바뀌었을 때만 다시 그린다 — 펼친 문서도 다시 읽는다(정리가 고쳤을 수 있다)
  async function look() {
    clearTimeout(timer);
    const was = JSON.stringify([LIST, W, [...open], err]);
    try {
      LIST = await ask("GET", "/api/wikis");
      const name = decodeURIComponent(location.hash.slice(1)) || (LIST[0] || {}).name;
      if (!W || W.name !== name) open.clear();
      W = name ? await ask("GET", "/api/wikis/" + encodeURIComponent(name)) : null;
      for (const file of open.keys()) {
        if (W.pages.some((p) => p.file === file)) open.set(file, (await ask("GET", at("/pages/" + encodeURIComponent(file)))).text);
        else open.delete(file);
      }
    } catch (e) {
      W = null;
      err = e.message;
    }
    if (JSON.stringify([LIST, W, [...open], err]) !== was || !$root.childElementCount) render();
    if (W && W.tidying) timer = setTimeout(look, EVERY);
  }

  // 사람이 시킨 일 하나 → 거절이면 그 문장, 그리고 다시 읽는다
  async function act(method, rest, body) {
    err = "";
    try {
      await ask(method, at(rest), body);
    } catch (e) {
      err = e.message;
    }
    await look();
    render();
  }

  $root.addEventListener("change", (e) => {
    const t = e.target;
    const who = W.tidy_with || { thinking: "off" };
    if (t.dataset.with !== undefined) {
      if (t.value === "") return;
      const c = pickList(who)[+t.value];
      act("PUT", "/tidy-with", { endpoint: c.endpoint, model: c.model, thinking: who.thinking || "off" });
    } else if (t.dataset.think !== undefined) {
      act("PUT", "/tidy-with", { endpoint: who.endpoint, model: who.model, thinking: t.checked ? "on" : "off" });
    }
  });
  $root.addEventListener("click", (e) => {
    if (e.target.closest("[data-act='tidy']")) return act("POST", "/tidy");
    const to = e.target.closest("a[data-to]");
    if (to) {
      e.preventDefault();
      const file = to.dataset.to;
      return (open.has(file) ? Promise.resolve() : unfold(file)).then(() => spot(file)?.scrollIntoView());
    }
    const page = e.target.closest("[data-page] > summary");
    if (!page) return;
    e.preventDefault(); // 글을 읽은 뒤에 펼친다
    const file = page.parentNode.dataset.page;
    if (open.delete(file)) return render();
    unfold(file);
  });
  window.addEventListener("hashchange", () => {
    err = "";
    look();
  });
  window.WikiDraw.onTheme(render);
  load().then(look);
})();
