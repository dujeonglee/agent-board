// 흐름 화면의 새 일 폼 (v1.71.0) — `Files from` 에서 고른 것의 한 줄과, 이 컴퓨터의 폴더에서 시작하기.
// 규칙 하나: 일은 글의 폴더에서 시작한다. 폴더를 적으면 보드가 먼저 보통 글을 만들어 복사하고(POST /api/posts 의
// `clone_folder`), 다 복사되면 그 글을 고른 폼을 보낸다 — 복사에 실패하면 일은 생기지 않는다.
// 적은 폴더가 git 저장소면 고르는 칸이 나온다(v1.75.0): 함께 쓰기를 고르면 복사 없이 폼을 그대로 보낸다.
// 기본 서버·모델은 새 흐름 화면과 같은 FlowPick.def().
(function () {
  "use strict";
  const choice = document.querySelector("select[name=from]");
  const form = choice.form;
  const task = form.querySelector("textarea");
  const add = form.querySelector("button.primary");
  const path = document.getElementById("from-path");
  const how = document.getElementById("from-how");
  const line = document.getElementById("from-size");
  const NOTHING = line.innerHTML; // 아무것도 고르지 않은 줄은 서버가 그렸다
  const FOLDER = "folder"; // 항목의 값 — 글의 id 에는 `l`·`o` 가 없다
  let turn = 0; // 고른 것이 바뀔 때마다 오른다 — 늦게 온 답을 버린다
  let timer = null;
  let name = ""; // 폴더의 이름 — 새 글의 제목
  let models = null;

  function say(text, bad) {
    line.className = bad ? "err" : "mute";
    line.textContent = text;
  }

  // 답의 JSON, 거절이면 그 까닭으로 던진다
  async function ask(url, options) {
    const r = await fetch(url, options);
    const b = await r.json().catch(() => ({}));
    if (r.ok) return b;
    const why = new Error((b.detail && b.detail.message) || b.detail || "HTTP " + r.status);
    why.status = r.status;
    throw why;
  }

  function amount(f) {
    const units = ["B", "KB", "MB", "GB"];
    let size = f.bytes;
    let u = 0;
    while (size >= 1024 && u < 3) {
      size /= 1024;
      u += 1;
    }
    return (
      `${f.files.toLocaleString("en-US")} ${f.files === 1 ? "file" : "files"}, ` +
      `${size < 10 && u ? size.toFixed(1) : Math.round(size)} ${units[u]}.`
    );
  }

  const shares = () => choice.value === FOLDER && !how.hidden && form.elements.how.value === "share";

  // 저장소를 함께 쓰기의 줄 — 보드가 커밋을 읽지 못했으면 고를 수 없다
  function sayShared({ branch, commit }) {
    add.disabled = !commit;
    if (!commit) {
      const why = "The board could not find this repository's current commit, so rooms cannot share it.";
      return say(`${why} It may have no commits yet.`, true);
    }
    const from = branch ? `${branch} (${commit.slice(0, 7)})` : `commit ${commit.slice(0, 7)}`;
    say(
      `Nothing is copied. Each room adds its own worktree and its own branch, cut from ${from}. ` +
        "Files you have not committed are not there. Commits land in this repository on branches named " +
        `flow/${how.dataset.flow}-<task>-<step>-<model>. Your own checkout is not touched.`
    );
  }

  // 고른 것의 줄. 폴더면 쓸 수 있다는 답이 온 동안에만 Add task 가 켜진다
  async function show(wait) {
    const mine = ++turn;
    clearTimeout(timer);
    const folder = choice.value === FOLDER;
    path.hidden = path.disabled = !folder; // 끈 칸은 보내지 않는다 — 경로는 폴더에서 시작한 일에만 간다
    if (!folder || wait) how.hidden = true; // 다시 적는 동안에는 앞 폴더의 것이다
    add.disabled = folder;
    if (!choice.value) {
      line.className = "mute";
      line.innerHTML = NOTHING;
      return;
    }
    if (folder && !path.value.trim()) return say("Type the folder's full path.");
    say("Counting files…");
    if (wait) {
      timer = setTimeout(show, 400);
      return;
    }
    const url = folder
      ? "/api/folder?path=" + encodeURIComponent(path.value)
      : "/api/posts/" + encodeURIComponent(choice.value) + "/files";
    let got = null;
    let why = "Could not count its files.";
    try {
      got = await ask(url);
    } catch (e) {
      if (folder && e.status === 409) why = e.message;
    }
    if (mine !== turn) return;
    how.hidden = !(got && got.repo);
    if (!got) return say(why, folder);
    if (!folder) return say(`${amount(got)} Each step's room starts from a copy. The post itself is not changed.`);
    if (shares()) return sayShared(got.repo);
    name = got.name;
    add.disabled = false;
    say(
      `${amount(got)} The board copies this folder into a new post named ${name}, and the task starts from it. ` +
        "The folder itself is not changed."
    );
  }

  function lock(on) {
    how.inert = on;
    choice.disabled = path.disabled = add.disabled = task.readOnly = on;
  }

  // 폴더를 새 글로 복사하고 다 될 때까지 기다린다 → 그 글의 id. 못 하면 사람이 읽을 문장으로 던진다
  async function copied() {
    const failed = (why) => new Error(`Could not copy the folder: ${why}. No task was added.`);
    let id;
    try {
      models = models || window.FlowPick.load();
      await models;
      const { endpoint, model } = window.FlowPick.def();
      const body = { topic: name, endpoint, knobs: { model }, clone_folder: path.value };
      const post = await ask("/api/posts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      id = post.post_id;
    } catch (e) {
      throw failed(e.message.replace(/\.$/, ""));
    }
    for (;;) {
      let job = null;
      try {
        job = await ask(`/api/posts/${id}/clone`);
      } catch (e) {
        if (e.status === 404) {
          throw new Error(`The board restarted during the copy. Delete the post ${name} on the board and try again.`);
        } // 그 밖에는 보드가 잠깐 답하지 않은 것이다 — 다시 묻는다
      }
      if (job && job.state === "failed") throw failed(job.error);
      if (job && job.state === "done") return id;
      if (job) say(`Copying files… ${job.bytes_total ? Math.floor((100 * job.bytes_done) / job.bytes_total) : 0}%`);
      await new Promise((r) => setTimeout(r, 500));
    }
  }

  form.addEventListener("submit", async (e) => {
    if (choice.value !== FOLDER) return;
    e.preventDefault();
    if (add.disabled) return;
    if (!task.value.trim()) return say("Write the task first.", true);
    if (shares()) return form.submit();
    say("Copying files… 0%");
    lock(true);
    try {
      const id = await copied();
      lock(false);
      choice.add(new Option(name, id, true, true));
      form.submit();
    } catch (err) {
      lock(false);
      say(err.message, true);
    }
  });
  choice.addEventListener("change", () => show());
  path.addEventListener("input", () => show(true));
  how.addEventListener("change", () => show());
  if (path.hidden) {
    show(); // 뒤로 가기로 돌아오면 고른 것이 남아 있다
  } else {
    // 서버가 앞선 일의 폴더로 채워 그렸다. 화면은 몇 초마다 다시 그려지므로, 파일을 세는 일은 폼에 손을 댈 때 한 번만 한다
    say("Filled in from the last task.");
    form.addEventListener("focusin", () => show(), { once: true });
  }
})();
