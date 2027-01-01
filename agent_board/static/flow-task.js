// 흐름 화면의 새 일 폼 — 폴더의 칸(FlowPick.folderField)과 보내기. 폴더를 적은 일은 흐름이 그 폴더를 가져온 뒤에 답한다. 거절이면 그 까닭을
// 폴더의 줄에 보이고, 적던 글은 그대로 둔다.
(function () {
  "use strict";
  const path = document.getElementById("from-path");
  const branch = document.getElementById("from-branch");
  const form = path.form;
  const task = form.querySelector("textarea");
  const add = form.querySelector("button.primary");
  const line = document.getElementById("from-line"); // 비었을 때의 줄은 서버가 그렸다
  const field = window.FlowPick.folderField({ path: "#from-path", branch: "#from-branch", line: "#from-line" }, line.innerHTML);

  // 보낸다 → 거절의 까닭, 받아들였으면 ""
  async function send() {
    const body = new URLSearchParams(new FormData(form));
    try {
      const r = await fetch(form.action, { method: "POST", body, redirect: "manual" });
      if (r.type === "opaqueredirect") return "";
      const b = await r.json().catch(() => ({}));
      return String((b.detail && b.detail.message) || b.detail || "HTTP " + r.status);
    } catch (e) {
      return String(e);
    }
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!task.value.trim()) return field.say("Write the task first.", true, false);
    const folder = !!path.value.trim();
    form.inert = add.disabled = true;
    await field.answered(); // 브랜치 칸이 그려진 뒤에 보낸다
    if (folder) field.say("Copying the folder…");
    const why = await send();
    if (!why) return location.assign(new URL(".", form.action));
    form.inert = add.disabled = false;
    field.say(why, true, folder);
  });

  path.addEventListener("input", () => field.look("", 400));
  branch.addEventListener("input", field.said);
  if (!path.value || path.value !== path.defaultValue) {
    field.look(); // 뒤로 가기로 돌아오면 적은 것이 남아 있다
  } else {
    // 서버가 앞선 일의 폴더로 채워 그렸다. 화면은 몇 초마다 다시 그려지므로, 폴더는 폼에 손을 댈 때 한 번만 본다
    field.say("Filled in from the last task.");
    let seen = false;
    const look = () => {
      if (!seen) field.look(branch.value);
      seen = true;
    };
    form.addEventListener("focusin", look);
    branch.addEventListener("pointerenter", look); // 목록을 펼치기 전에
  }
})();
