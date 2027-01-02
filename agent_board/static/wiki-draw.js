// wiki 의 문서를 그린다 (v1.87.0) — 마크다운 글 → DOM 조각. 모델이 쓴 글이라 마크다운만 그리고, 글 속의 HTML 은 글자로 보인다.
// 그림(mermaid)은 원문마다 한 번 그려 기억한다 — 화면을 다시 그려도 같은 글이면 그린 것을 곧바로 끼운다.
window.WikiDraw = (function () {
  "use strict";
  const { esc } = window.FlowPick;
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const pictures = new Map(); // 그림의 원문 → 그린 SVG, 그릴 수 없으면 ""
  const drawing = new Set(); // 그리는 중인 원문
  let library = null; // mermaid.min.js — 그림이 있는 문서를 처음 펼칠 때 한 번 불러온다
  let number = 0;

  marked.use({ renderer: { html: (t) => esc(t.text), image: (t) => esc(t.text) } });

  // 링크 — 이 wiki 의 문서면 `data-to`, 웹 주소면 새 탭, 나머지는 글만. 없는 문서를 가리키면 점선 밑줄
  function link(a, files) {
    const href = a.getAttribute("href") || "";
    if (/^https?:\/\//i.test(href)) {
      a.target = "_blank";
      a.rel = "noopener";
      return;
    }
    const target = href.split("#")[0];
    const file = files.find((f) => encodeURI(f) === target);
    if (file) {
      a.dataset.to = file;
      a.href = location.hash || "#"; // 새 탭으로 열어도 이 wiki 다
      return;
    }
    const words = document.createElement("span");
    if (target.endsWith(".md")) words.className = "dead";
    words.append(...a.childNodes);
    a.replaceWith(words);
  }

  function load() {
    library ||= new Promise((done, failed) => {
      const s = document.createElement("script");
      s.src = "/static/vendor/mermaid.min.js";
      s.onload = done;
      s.onerror = failed;
      document.head.append(s);
    });
    return library;
  }

  async function draw(source, again) {
    if (drawing.has(source)) return;
    drawing.add(source);
    const theme = dark.matches ? "dark" : "default";
    let svg = "";
    try {
      await load();
      mermaid.initialize({ startOnLoad: false, securityLevel: "strict", suppressErrorRendering: true, theme });
      svg = (await mermaid.render("diagram-" + ++number, source)).svg;
    } catch {
      // 그릴 수 없는 글 — 원문이 그대로 보인다
    }
    drawing.delete(source);
    if (theme === (dark.matches ? "dark" : "default")) pictures.set(source, svg);
    again();
  }

  function picture(code, again) {
    const source = code.textContent;
    const svg = pictures.get(source);
    if (svg === undefined) return void draw(source, again);
    const box = document.createElement("div");
    if (svg) {
      box.className = "diagram";
      box.innerHTML = svg;
      code.parentNode.replaceWith(box);
    } else {
      box.className = "mute";
      box.textContent = "This diagram could not be drawn.";
      code.parentNode.after(box);
    }
  }

  // `files` 는 이 wiki 의 문서들, `again` 은 그림이 다 그려졌을 때 부를 것
  function body(text, files, again) {
    const out = DOMPurify.sanitize(marked.parse(text), { RETURN_DOM_FRAGMENT: true });
    out.querySelectorAll("a").forEach((a) => link(a, files));
    out.querySelectorAll("code.language-mermaid").forEach((code) => picture(code, again));
    return out;
  }

  // 밝음/어두움이 바뀌면 그림을 새 색으로 다시 그린다
  function onTheme(again) {
    dark.addEventListener("change", () => {
      pictures.clear();
      again();
    });
  }

  return { body, onTheme };
})();
