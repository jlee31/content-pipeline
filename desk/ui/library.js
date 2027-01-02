// Stories and LeetCode: the same numbered steps as a clip project.
"use strict";

const LEVEL = ["Good", "Check", "Fix"];
const pick = (kind, items, key) => items.find((x) => key(x) === S.picked[kind]) || items[0];
ON.pick = (t) => {
  pauseMedia();
  S.picked[t.dataset.kind] = t.dataset.v;
};
const pickItem = (kind, o) => listItem({ ...o, a: "pick" }).replace('data-a="pick"', `data-a="pick" data-kind="${kind}"`);
// the first step with something to do
const stepOf = (tab, list) => (S.steps[tab] && list.some(([id]) => id === S.steps[tab]) ? S.steps[tab] : (list.filter(([id]) => id !== "posted").reverse().find(([, , n]) => n) || list[0])[0]);

// ---------- Stories ----------
SCREENS.stories = () => {
  const all = S.data.stories.slice().sort((a, b) => b.modified - a.modified);
  const by = { new: all.filter((s) => s.status === "new"), script: all.filter((s) => s.status === "scripted" || s.status === "stale"), post: all.filter((s) => s.status === "rendered"), posted: all.filter((s) => s.status === "posted") };
  const list = [["new", "New", by.new.length], ["script", "Script", by.script.length], ["post", "Post", by.post.length], ["posted", "Posted", by.posted.length]];
  const step = stepOf("stories", list), items = by[step], making = busy("batch", "auto");
  const actions = more("stories", [
    ["Get new stories from Reddit", "act", "fetch", { off: busy("fetch") }],
    by.new.length > 0 && [`Write a script for ${by.new.length === 1 ? "the new story" : `all ${by.new.length} new stories`}`, "act", "writeall"],
    ["Make every video that has a script", "act", "batch", { off: making }],
    by.new.length > 0 && ["Write and make everything", "act", "auto", { off: making }],
    by.post.length > 1 && ["Mark every finished video as posted", "postedAll", ""],
  ]);
  const running = S.data.jobs.filter((j) => j.running && ["fetch", "batch", "auto"].includes(j.kind));
  return title("Stories", actions) + steps(list, step, "step") + running.map((j) => `<div class="panel pad"><b>${esc(jobName(j))}</b><span class="sub">${left(j)}</span>${bar(j)}${btn("Stop", "stop", { v: j.id })}</div>`).join("") +
    { new: storyNew, script: storyScript, post: storyPost, posted: () => postedGrid(items.map((s) => poster("story", s)), empty("Nothing posted yet", "Once a video is on YouTube, TikTok and Instagram, its views show up here.")) }[step](items);
};

function storyList(items, cur, head) {
  return `<section class="col-list"><h2>${head}</h2><ul class="items">${items.map((s) => {
    const job = liveJob(s.key), bad = s.checks.filter((c) => c.level > 0).length;
    return pickItem("stories", { k: s.key, v: s.key, on: s.key === cur.key, img: s.thumb ? file(s.thumb, s.modified) : undefined, tall: !!s.thumb, name: s.hook || s.key,
      sub: job ? `Working on it, ${percent(job)}%` : s.status === "new" ? count(s.words, "word") : `${s.rendered ? hms(s.rendered) : "About " + hms(s.estimate)}${bad ? `, ${bad} to fix` : ""}` });
  }).join("")}</ul></section>`;
}
const storyText = (s) => `<div class="story">${s.hook ? `<p class="lead">${esc(s.hook)}</p>` : ""}${(s.body || []).map((p) => `<p>${esc(p)}</p>`).join("")}</div>`;
function storyJob(s) {
  const job = liveJob(s.key), last = jobsFor(s.key)[0];
  if (job) return `<div class="panel pad"><b>${esc(jobName(job))}</b><span class="sub">${left(job)}</span>${bar(job)}<div class="row">${btn("Stop", "stop", { v: job.id })}${btn("Show details", "log", { cls: "link", v: job.id })}</div></div>`;
  return last && !last.ok && !last.canceled && last.kind !== "upload" ? `<div class="panel pad bad" role="alert"><b>That didn't work</b><span>${esc(trouble(last).why)}</span><div class="row">${trouble(last).fix}${btn("Show details", "log", { cls: "link", v: last.id })}</div></div>` : "";
}
const storyAct = (label, what, s, o = {}) => btn(label, "act", { v: what, ...o }).replace('data-a="act"', `data-a="act" data-key="${esc(s.key)}"`);
const storyMenu = (s) => more("story", [["Open in your text editor", "storyEdit", s.key], s.video && ["Show in Finder", "reveal", s.video]]);
ON.storyEdit = (t) => act({ do: "edit", key: t.dataset.v }, "Opened in your text editor");

function storyNew(items) {
  if (!items.length) return empty("No new stories", "Get the top posts from Reddit, or add one to the stories folder yourself.", btn("Get new stories", "act", { cls: "primary", v: "fetch", off: busy("fetch") }) + btn("Show the folder", "reveal", { v: "content/reddit/stories" }));
  const s = pick("stories", items, (x) => x.key);
  return `<div class="cols edit">${storyList(items, s, "New stories")}<section class="col-wide">${storyText(s)}</section>
    <section class="col">${storyJob(s)}<div class="row">${storyAct("Write the script", "write", s, { cls: "primary grow", off: !!liveJob(s.key) })}${storyMenu(s)}</div>
    <p class="sub">The AI turns the post into a script of about a minute. You can change it before making the video.</p></section></div>`;
}

const storyAsk = (s, words, hint) => `<div class="field"><label class="label" for="story-notes">${words}</label><textarea id="story-notes" data-k="n-${esc(s.key)}" rows="2" data-enter="storyRevise" placeholder="${hint}"></textarea></div>
  ${btn("Ask the AI", "storyRevise", { v: s.key, off: !!liveJob(s.key) })}`;
ON.storyRevise = async (t) => {
  const text = $("#story-notes").value.trim();
  if (!text) return $("#story-notes").focus();
  if (await act({ do: "revise", key: t.dataset.v, text }, "The AI is changing it") && $("#story-notes")) $("#story-notes").value = "";
};
function storyScript(items) {
  if (!items.length) return empty("No scripts waiting", "Pick a new story and the AI writes one.", btn("Go to New", "step", { cls: "primary", v: "new" }));
  const s = pick("stories", items, (x) => x.key), off = !!liveJob(s.key), bad = s.checks.filter((c) => c.level > 0);
  return `<div class="cols edit">${storyList(items, s, "Scripts")}<section class="col-wide">${s.video ? `<p class="sub">You changed this script after its video was made.</p>` : ""}${storyText(s)}</section>
    <section class="col">${storyJob(s)}<div class="row">${storyAct(s.video ? "Make the video again" : "Make the video", "rerender", s, { cls: "primary grow", off })}${storyMenu(s)}</div>
      ${bad.length ? `<div class="row"><h2 class="grow">${count(bad.length, "thing")} to fix</h2>${storyAct("Let the AI fix it", "fix", s, { off })}</div>` : "<h2>Ready to make</h2>"}
      <ul class="checks">${bad.map((c) => `<li class="l${c.level}"><b>${LEVEL[c.level]}</b><span>${esc(sentence(c.label.replace(" (bg: gta6)", "")))}</span></li>`).join("")}</ul>
      ${s.checks.length > bad.length ? `<details class="fold"><summary>${count(s.checks.length - bad.length, "check")} passed</summary><ul class="checks">${s.checks.filter((c) => !c.level).map((c) => `<li><span>${esc(sentence(c.label))}</span></li>`).join("")}</ul></details>` : ""}
      ${storyAsk(s, "Or ask the AI to change it", "Punchier first line, cut the gym backstory")}
      ${s.status === "stale" ? `<details class="fold"><summary>Post the old video anyway</summary><div class="row">${Object.keys(PLATFORMS).map((p) => btn(PLATFORMS[p].name, "uploadStale", { v: p, off })).join("")}</div></details>` : ""}</section></div>`;
}
ON.uploadStale = (t) => {
  posting = poster("story", pick("stories", S.data.stories.filter((s) => ["scripted", "stale"].includes(s.status)).sort((a, b) => b.modified - a.modified), (x) => x.key));
  return ON.upload(t);
};
function storyPost(items) {
  if (!items.length) return empty("Nothing to post yet", "Finished videos show up here.", btn("Go to Script", "step", { cls: "primary", v: "script" }));
  const list = items.map((s) => poster("story", s)), cur = pickedPost(list), s = cur.source;
  const bad = s.rendered && (s.rendered < s.lo || s.rendered > s.hi);
  return postView(list, cur, { menu: [["Open the script in your text editor", "storyEdit", s.key], ["Show in Finder", "reveal", s.video]],
    below: `${bad ? `<p class="warn">This video is ${Math.round(s.rendered)} seconds. The target is ${s.lo} to ${s.hi}.</p>` : ""}${storyJob(s)}${storyAsk(s, "Ask the AI to change it", "The ending drags, cut the last two paragraphs")}
      <details class="fold"><summary>Read the script</summary>${storyText(s)}</details>` });
}

// ---------- LeetCode ----------
SCREENS.leet = () => {
  if (S.newLeet) return newLeetScreen();
  const all = S.data.leets.slice().sort((a, b) => b.modified - a.modified);
  const waiting = S.data.jobs.filter((j) => j.running && j.kind === "leet" && !all.some((l) => l.slug === j.key)); // no folder yet
  const by = { make: all.filter((l) => ["new", "building", "failed"].includes(l.status)), check: all.filter((l) => l.status === "rendered"), post: all.filter((l) => l.status === "staged"), posted: all.filter((l) => l.status === "posted") };
  const list = [["make", "Making", by.make.length + waiting.length], ["check", "Check", by.check.length], ["post", "Post", by.post.length], ["posted", "Posted", by.posted.length]];
  const step = stepOf("leet", list), items = by[step];
  const add = btn("New video", "newLeet", { cls: "primary", tip: "Shortcut: N" });
  const head = title("LeetCode", items.length || waiting.length ? add : "") + steps(list, step, "step");
  if (step === "posted") return head + postedGrid(items.map((l) => poster("leet", l)), empty("Nothing posted yet", "Posted videos and their views show up here.", add));
  if (!items.length && !(step === "make" && waiting.length)) return head + empty(step === "make" ? "Nothing being made" : step === "check" ? "Nothing to check" : "Nothing to post yet", "Give the AI a LeetCode question and it writes, narrates and draws the explanation.", add);
  const l = pick("leet", items, (x) => x.slug);
  if (step === "post") {
    const posters = items.map((x) => poster("leet", x)), cur = pickedPost(posters);
    return head + postView(posters, cur, { menu: leetMenu(cur.source), below: leetAsk(cur.source) });
  }
  return head + `<div class="cols edit"><section class="col-list"><h2>${step === "make" ? "Being made" : "Finished"}</h2><ul class="items">
      ${waiting.map((j) => `<li data-k="w${j.id}"><div class="item">${picture("")}<span class="item-text"><span class="item-name">${esc(j.title.replace(/^leet: /, ""))}</span><span class="sub">${left(j)}</span></span></div></li>`).join("")}
      ${items.map((x) => pickItem("leet", { k: x.slug, v: x.slug, on: x.slug === l.slug, img: x.thumb ? file(x.thumb, x.modified) : undefined, name: x.title, sub: x.status === "failed" ? "Didn't work" : x.status === "building" || liveJob(x.slug) ? "Being made" : x.seconds ? hms(x.seconds) : "" })).join("")}</ul></section>
    ${l ? `<section class="col-wide">${l.video ? `<video id="player" class="wide" data-k="v-${esc(l.slug)}" src="${esc(file(l.video, l.modified))}" controls preload="metadata" playsinline></video>` : `<h2>${esc(l.title)}</h2>`}
      ${l.error ? `<div class="panel pad bad" role="alert"><b>The last try didn't work</b><span>${esc(l.error)}</span></div>` : ""}
      <details class="fold"${l.video ? "" : " open"}><summary>What you asked for</summary><pre class="text">${esc(l.request || "")}</pre></details>
      ${l.caption ? `<details class="fold"><summary>Words for the post</summary><pre class="text">${esc(l.caption)}</pre></details>` : ""}</section>
    <section class="col">${storyJob({ key: l.slug })}<div class="row">${l.video ? btn("Ready to post", "leetStage", { cls: "primary grow", v: l.slug, off: !!liveJob(l.slug) }) : ""}${more("leet", leetMenu(l))}</div>${leetAsk(l)}</section>` : ""}</div>`;
};
const leetMenu = (l) => [["Open its folder", "leetFolder", l.slug], l.video && ["Show in Finder", "reveal", l.video], l.status === "staged" && ["Update the video that's ready to post", "leetStage", l.slug]];
const leetAsk = (l) => `<div class="field"><label class="label" for="leet-notes">Ask the AI to change it</label><textarea id="leet-notes" data-k="n-${esc(l.slug)}" rows="3" data-enter="leetRevise" placeholder="Slow down the walkthrough, add the O(1) space follow-up"></textarea></div>
  ${btn("Ask the AI", "leetRevise", { v: l.slug, off: !!liveJob(l.slug) })}`;
ON.leetStage = (t) => act({ do: "leet-stage", key: t.dataset.v }, "Getting it ready to post");
ON.leetFolder = (t) => act({ do: "leet-folder", key: t.dataset.v }, "");
ON.leetRevise = async (t) => {
  const notes = $("#leet-notes").value.trim();
  if (!notes) return $("#leet-notes").focus();
  if (await act({ do: "leet-notes", key: t.dataset.v, notes }, "The AI is changing the video") && $("#leet-notes")) $("#leet-notes").value = "";
};

function newLeet() {
  S.newLeet = true;
  render();
  $("#leet-question")?.focus();
}
ON.newLeet = newLeet;
ON.leetCancel = () => (S.newLeet = false);
const newLeetScreen = () => title("New LeetCode video") + `<div class="form">
  <div class="field"><label class="label" for="leet-question">Question</label><textarea id="leet-question" rows="4" data-enter="leetStart" placeholder="853. Car Fleet, or paste the whole problem"></textarea><p class="sub">A title with its number is enough. Pasting the full problem and examples is better.</p></div>
  <div class="field"><label class="label" for="leet-extra">Anything it should mention</label><textarea id="leet-extra" rows="4" data-enter="leetStart" placeholder="The monotonic stack trick, what happens with duplicates, a female voice"></textarea></div>
  <p class="sub">The AI writes, draws, narrates and checks the video. It takes 10 to 30 minutes.</p>
  <div class="row">${btn("Make the video", "leetStart", { cls: "primary" })}${btn("Cancel", "leetCancel")}</div></div>`;
ON.leetStart = async () => {
  const text = $("#leet-question").value.trim();
  if (!text) return $("#leet-question").focus(), toast("Type a question first", { bad: true });
  if (await act({ do: "leet", text, notes: $("#leet-extra").value.trim() }, "The AI is making the video")) S.newLeet = false, (S.steps.leet = "make"), render();
};
