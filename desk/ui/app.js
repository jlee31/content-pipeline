// storydesk board: polls /api/board, posts actions to /api/act. No build step, no framework.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const store = {
  get: (k, d) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch {} },
};

const S = {
  data: null,
  err: null,
  tab: store.get("tab", "stories"),
  q: "",
  open: null, // {type: "story"|"leet"|"new", key}
  armed: null, // "upload:<key>" waiting for a second click
  dock: store.get("dock", "0") === "1",
  jobOpen: new Set(),
  showAllPosted: false,
};

// ---------- api ----------
let pollSeq = 0, pollShown = 0;
async function poll() {
  const seq = ++pollSeq;
  try {
    const r = await fetch("/api/board", { cache: "no-store" });
    if (!r.ok) throw new Error(r.statusText);
    const d = await r.json();
    if (seq < pollShown) return; // a later poll already landed
    pollShown = seq;
    if (S.data) { // a job that was running last poll and isn't now: success / failure sound
      const was = new Set(S.data.jobs.filter((j) => j.running).map((j) => j.id));
      const ended = d.jobs.filter((j) => was.has(j.id) && !j.running);
      if (ended.some((j) => !j.ok)) SFX.play("fail");
      else if (ended.some((j) => !["posted", "stage"].includes(j.kind))) SFX.play("win");
    }
    if (!S.sfxLoaded) {
      S.sfxLoaded = true;
      SFX.load();
    }
    for (const j of d.jobs) j.lines ||= [];
    S.data = d;
    S.err = null;
  } catch (e) {
    S.err = e;
  }
  render();
}

const QUIET = ["edit", "meme-edit", "leet-folder", "reveal", "flags", "llm", "open-capcut"]; // actions that don't start a job

async function act(body) {
  try {
    const r = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) return SFX.play("slap"), toast(j.error || r.statusText, true), false;
    if (j.message) toast(j.message);
    if (/upload/.test(body.do)) SFX.play("boom");
    else if (!QUIET.includes(body.do)) SFX.play("shoot");
    if (!QUIET.includes(body.do)) {
      S.dock = true;
      store.set("dock", "1");
    }
    setTimeout(poll, 250);
    return true;
  } catch (e) {
    toast(String(e), true);
    return false;
  }
}

let toastT;
function toast(msg, hot) {
  const t = $("#toast");
  t.textContent = (hot ? "✕ " : "▸ ") + msg;
  t.className = "toast show" + (hot ? " hot" : "");
  clearTimeout(toastT);
  toastT = setTimeout(() => (t.className = "toast" + (hot ? " hot" : "")), hot ? 6000 : 3000);
}

// ---------- helpers ----------
function ago(iso) {
  const t = typeof iso === "number" ? iso / 1e6 : Date.parse(iso);
  if (!t || t < 0) return "";
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return Math.floor(s) + "s";
  if (s < 3600) return Math.floor(s / 60) + "m";
  if (s < 86400) return Math.floor(s / 3600) + "h";
  return Math.floor(s / 86400) + "d";
}
const secs = (n) => (n ? (n >= 60 ? `${Math.floor(n / 60)}:${String(Math.round(n % 60)).padStart(2, "0")}` : `${n.toFixed(1)}s`) : "");
// a project file's URL; the app's token goes in the query too, since <video> loads may not send cookies
const file = (p, v) => {
  const q = new URLSearchParams();
  if (window.STORYDESK_TOKEN) q.set("t", window.STORYDESK_TOKEN);
  if (v) q.set("v", v);
  return "/file/" + p.split("/").map(encodeURIComponent).join("/") + (q.size ? "?" + q : "");
};
const jobsFor = (key) => (S.data?.jobs || []).filter((j) => j.key === key);
const liveJob = (key) => jobsFor(key).find((j) => j.running);
const matches = (...parts) => !S.q || parts.join(" ").toLowerCase().includes(S.q);

const STORY_COLS = [
  { id: "new", title: "STORY", sub: "from reddit", c: "var(--info)", has: (s) => s.status === "new" },
  { id: "scripted", title: "SCRIPT", sub: "to render", c: "var(--ac)", has: (s) => s.status === "scripted" || s.status === "stale" },
  { id: "rendered", title: "REVIEW", sub: "rendered", c: "var(--ok)", has: (s) => s.status === "rendered" },
  { id: "posted", title: "POSTED", sub: "", c: "var(--muted)", has: (s) => s.status === "posted" },
];
const LEET_COLS = [
  { id: "queue", title: "PRODUCTION", sub: "claude at work", c: "var(--ac)", has: (l) => ["new", "building", "failed"].includes(l.status) },
  { id: "rendered", title: "RENDERED", sub: "not staged", c: "var(--info)", has: (l) => l.status === "rendered" },
  { id: "staged", title: "STAGED", sub: "ready to post", c: "var(--ok)", has: (l) => l.status === "staged" },
  { id: "posted", title: "POSTED", sub: "", c: "var(--muted)", has: (l) => l.status === "posted" },
];
const CLIP_COLS = [
  { id: "footage", title: "FOOTAGE", sub: "recordings", c: "var(--info)", has: (x) => x._t === "f" },
  { id: "memes", title: "MEMES", sub: "to render", c: "var(--ac)", has: (x) => x._t === "m" && (x.status === "new" || x.status === "stale") },
  { id: "rendered", title: "REVIEW", sub: "rendered", c: "var(--ok)", has: (x) => x._t === "m" && x.status === "rendered" },
  { id: "posted", title: "POSTED", sub: "", c: "var(--muted)", has: (x) => x._t === "m" && x.status === "posted" },
];
const STATUS_C = {
  scanned: "var(--ok)", unscanned: "var(--warn)",
  new: "var(--info)", scripted: "var(--ac)", stale: "var(--warn)", rendered: "var(--ok)", posted: "var(--muted)",
  building: "var(--ac)", failed: "var(--ac2)", staged: "var(--ok)",
};
const ICON = ["✓", "!", "✗"];

// ---------- render ----------
function render() {
  renderChrome();
  renderBar();
  renderBoard();
  renderDock();
  renderOverlayLive();
  reportChrome();
}

function renderChrome() {
  const d = S.data;
  const llm = $("#llm-toggle");
  if (llm && d) {
    const or = (d.llm || "").startsWith("openrouter");
    llm.textContent = or ? "✦ OPENROUTER" : "✦ CLAUDE";
    llm.classList.toggle("backup", or);
  }
  const running = (d?.jobs || []).filter((j) => j.running);
  const rec = $("#rec");
  rec.className = "rec" + (S.err ? " down" : running.length ? " on" : d ? " ok" : "");
  rec.textContent = S.err ? "NO SIGNAL" : running.length ? "REC" : "STBY";
  $("#stat").textContent = S.err
    ? "storydesk server unreachable"
    : !d
      ? "connecting…"
      : running.length
        ? running.length + " job" + (running.length > 1 ? "s" : "") + " rolling"
        : "pid " + d.pid;
  $("#n-stories").textContent = d ? d.stories.length : 0;
  $("#n-leet").textContent = d ? d.leets.length : 0;
  $("#n-clips").textContent = d ? d.memes.length : 0;
  $("#sfx-toggle").textContent = SFX.on ? "♪ SFX ON" : "♪ SFX OFF";
  for (const b of document.querySelectorAll("#tabs button")) b.classList.toggle("on", b.dataset.tab === S.tab);
}

function renderBar() {
  const d = S.data;
  const busy = (kind) => (d?.jobs || []).some((j) => j.running && j.kind === kind);
  const acts = $("#bb-actions");
  const want = S.tab === "stories" ? "stories" + busy("batch") + busy("auto") + busy("fetch") : S.tab === "clips" ? "clips" + busy("memes") : "leet";
  if (acts.dataset.v !== want) {
    acts.dataset.v = want;
    acts.innerHTML =
      S.tab === "stories"
        ? `<button class="btn" data-do="fetch" ${busy("fetch") ? "disabled" : ""}>⇣ FETCH</button>
           <button class="btn" data-do="writeall">✎ WRITE ALL</button>
           <button class="btn" data-do="batch" ${busy("batch") || busy("auto") ? "disabled" : ""}>▶ BATCH</button>
           <button class="btn primary" data-do="auto" ${busy("batch") || busy("auto") ? "disabled" : ""}>⚡ AUTO</button>`
        : S.tab === "clips"
          ? `<button class="btn primary" data-do="memes" ${busy("memes") ? "disabled" : ""}>▶ RENDER MEMES</button>`
          : `<button class="btn primary" data-new>+ NEW VIDEO <kbd>N</kbd></button>`;
  }
  if (!d) return ($("#readout").innerHTML = "");
  if (S.tab === "stories") {
    const n = d.stories.filter((s) => s.status === "new").length;
    const fix = d.stories.filter((s) => s.worst > 0 && s.status !== "posted" && s.script).length;
    const rev = d.stories.filter((s) => s.status === "rendered").length;
    $("#readout").innerHTML = statBox(d.stories.length, "stories") + statBox(n, "new") + statBox(rev, "in review", "good") + statBox(fix, "need fixes", fix ? "hot" : "");
  } else if (S.tab === "clips") {
    const moments = d.footage.reduce((a, f) => a + f.moments.length, 0);
    const rev = d.memes.filter((m) => m.status === "rendered").length;
    $("#readout").innerHTML = statBox(d.footage.length, "recordings") + statBox(moments, "moments") + statBox(d.memes.length, "memes") + statBox(rev, "in review", "good");
  } else {
    const st = d.leets.filter((l) => l.status === "staged").length;
    const mins = d.leets.reduce((a, l) => a + (l.seconds || 0), 0) / 60;
    $("#readout").innerHTML = statBox(d.leets.length, "videos") + statBox(mins.toFixed(1), "minutes") + statBox(st, "ready to post", "good");
  }
}

const statBox = (v, label, cls = "") => `<div class="stat-box ${cls}"><b>${v}</b><span>${label}</span></div>`;

// a running job as an export bar: elapsed time against how long this kind of job usually takes
const EXPECT = { scan: 600, cuts: 120, automemes: 900, memes: 120, leet: 1500, auto: 900, batch: 300, draft: 90, upload: 180, fetch: 60, stage: 20, posted: 5 };
const VERB = { scan: "SCANNING", cuts: "CUTTING", automemes: "SCOUTING", memes: "EXPORTING", leet: "RENDERING", auto: "PRODUCING", batch: "EXPORTING", draft: "WRITING", upload: "UPLOADING", fetch: "FETCHING", stage: "STAGING", posted: "FILING" };
function exportBar(job) {
  const el = Math.max(0, (Date.now() - Date.parse(job.started)) / 1000);
  const pct = Math.min(95, (el / (EXPECT[job.kind] || 120)) * 100);
  const t = `${String(Math.floor(el / 60)).padStart(2, "0")}:${String(Math.floor(el % 60)).padStart(2, "0")}`;
  return `<div class="export"><div class="export-top">${VERB[job.kind] || "WORKING"}<span class="t">${t}</span></div>
    <div class="bar"><i style="width:${pct.toFixed(1)}%"></i></div>
    <div class="line">${esc(job.lines.at(-1) || job.title)}</div></div>`;
}

function frame(img, label, dur, horizontal) {
  const holes = horizontal ? `<i class="sprockets-h top"></i><i class="sprockets-h bot"></i>` : `<i class="sprockets-v"></i>`;
  const pic = img ? `<div class="img" style="background-image:url('${img}')"></div>`
    : `<div class="nosignal${label === "NO SIGNAL" ? "" : " blank"}"></div><div class="frame-label"><span>${label}</span></div>`;
  return `<div class="frame">${holes}${pic}${dur ? `<span class="dur">${dur}</span>` : ""}</div>`;
}

function storyCard(s) {
  const job = liveJob(s.key);
  const probs = s.checks.filter((c) => c.level > 0);
  const bad = probs.filter((c) => c.level === 2).length;
  const len = s.rendered ? secs(s.rendered) : s.estimate ? "~" + s.estimate + "s" : "";
  const inRange = s.rendered ? s.rendered >= s.lo && s.rendered <= s.hi : s.estimate >= s.lo && s.estimate <= s.hi;
  const img = s.thumb ? file(s.thumb, s.modified) : "";
  const label = s.status === "new" ? "NO SCRIPT" : s.status === "posted" ? "POSTED" : "NO SIGNAL";
  return `<div class="card story${s.status === "posted" ? " dim" : ""}${job ? " live" : ""}" style="--c:${STATUS_C[s.status]}" data-open="story" data-key="${esc(s.key)}">
    ${frame(img, label, s.rendered ? secs(s.rendered) : "")}
    <div class="card-text">
      <span class="slug">${esc(s.key)}</span>
      ${s.hook ? `<div class="hook">${esc(s.hook)}</div>` : ""}
      <div class="meta">
        ${s.words ? `<span class="chip">${s.words}w</span>` : ""}
        ${len && !s.rendered ? `<span class="chip ${inRange ? "ok" : "bad"}">${len}</span>` : ""}
        ${s.rendered && !inRange ? `<span class="chip bad">${len} off-target</span>` : ""}
        ${probs.length && s.status !== "posted" ? `<span class="chip ${bad ? "bad" : "warn"}">${bad ? "✗" : "!"} ${probs.length}</span>` : ""}
        <span class="status" style="--sc:${STATUS_C[s.status]}">${s.status}</span>
      </div>
    </div>
    ${job ? exportBar(job) : ""}
  </div>`;
}

function leetCard(l) {
  const job = liveJob(l.slug);
  const img = l.thumb ? file(l.thumb, l.modified) : "";
  const label = l.status === "failed" ? "FAILED" : l.video ? "NOT STAGED" : "IN PRODUCTION";
  return `<div class="card leet${l.status === "posted" ? " dim" : ""}${job || l.status === "building" ? " live" : ""}" style="--c:${STATUS_C[l.status] || "var(--muted)"}" data-open="leet" data-key="${esc(l.slug)}">
    <div style="position:relative">${frame(img, label, l.seconds ? secs(l.seconds) : "", true)}
      <div class="over"><span class="slug">${esc(l.title)}</span></div></div>
    <div class="foot">
      <span class="chip">${esc(l.slug)}</span>
      ${l.error && l.status === "failed" ? `<span class="chip bad">✗ failed</span>` : ""}
      <span class="status" style="--sc:${STATUS_C[l.status] || "var(--muted)"}">${l.status}</span>
    </div>
    ${job ? exportBar(job) : ""}
  </div>`;
}

const hms = (n) => {
  n = Math.round(n || 0);
  const p = (v) => String(v).padStart(2, "0");
  return n >= 3600 ? `${Math.floor(n / 3600)}:${p(Math.floor(n / 60) % 60)}:${p(n % 60)}` : `${Math.floor(n / 60)}:${p(n % 60)}`;
};

function footageCard(f) {
  const job = liveJob(f.file);
  const st = f.scanned ? "scanned" : "unscanned";
  return `<div class="card leet${job ? " live" : ""}" style="--c:${STATUS_C[st]}" data-open="footage" data-key="${esc(f.file)}">
    <div style="position:relative">${frame(f.thumb ? file(f.thumb) : "", f.scanned ? "NO MOMENTS" : "NOT SCANNED", f.duration ? hms(f.duration) : "", true)}
      <div class="over"><span class="slug">${esc(f.name)}</span></div></div>
    <div class="foot">
      <span class="chip">${esc(f.game)}</span>
      ${f.scanned ? `<span class="chip ok">${f.moments.length} moments</span>` : ""}
      ${f.memes ? `<span class="chip">${f.memes} memes</span>` : ""}
      <span class="status" style="--sc:${STATUS_C[st]}">${st}</span>
    </div>
    ${job ? exportBar(job) : ""}
  </div>`;
}

function memeCard(m) {
  const job = liveJob(m.id);
  const img = m.thumb ? file(m.thumb, m.modified) : "";
  return `<div class="card story${m.status === "posted" ? " dim" : ""}${job ? " live" : ""}" style="--c:${STATUS_C[m.status]}" data-open="meme" data-key="${esc(m.id)}">
    ${frame(img, m.status === "posted" ? "POSTED" : "NO SIGNAL", m.seconds ? secs(m.seconds) : "")}
    <div class="card-text">
      <span class="slug">${esc(m.id)}</span>
      ${m.caption ? `<div class="hook">“${esc(m.caption)}”</div>` : ""}
      <div class="meta">
        ${m.beats.length ? `<span class="chip">${m.beats.length} beat${m.beats.length > 1 ? "s" : ""}</span>` : ""}
        <span class="status" style="--sc:${STATUS_C[m.status]}">${m.status}</span>
      </div>
    </div>
    ${job ? exportBar(job) : ""}
  </div>`;
}

// pending leet jobs whose folder doesn't exist yet
function pendingLeets() {
  const slugs = new Set((S.data?.leets || []).map((l) => l.slug));
  return (S.data?.jobs || []).filter((j) => j.running && j.kind === "leet" && !slugs.has(j.key));
}

function renderBoard() {
  const d = S.data;
  const board = $("#board");
  if (!d) {
    board.innerHTML = `<div class="empty" style="grid-column:1/-1">${S.err ? "can't reach the storydesk server. Is <b>storydesk serve</b> running?" : "loading…"}</div>`;
    return;
  }
  const cols = S.tab === "stories" ? STORY_COLS : S.tab === "clips" ? CLIP_COLS : LEET_COLS;
  const items = S.tab === "stories"
    ? d.stories.filter((s) => matches(s.key, s.hook, s.id))
    : S.tab === "clips"
      ? [...d.footage.map((f) => ({ ...f, _t: "f" })).filter((f) => matches(f.name, f.game)),
         ...d.memes.map((m) => ({ ...m, _t: "m" })).filter((m) => matches(m.id, m.caption, m.clip))]
      : d.leets.filter((l) => matches(l.slug, l.title, l.request));
  items.sort((a, b) => b.modified - a.modified);
  const html = cols.map((c, ci) => {
    let list = items.filter(c.has);
    const total = list.length + (S.tab === "leet" && c.id === "queue" ? pendingLeets().length : 0);
    let more = "";
    if (c.id === "posted" && !S.showAllPosted && list.length > 8) {
      more = `<button class="more" data-showall>▾ SHOW ALL ${total}</button>`;
      list = list.slice(0, 8);
    }
    const card = S.tab === "stories" ? storyCard : S.tab === "clips" ? (x) => (x._t === "f" ? footageCard(x) : memeCard(x)) : leetCard;
    let cards = list.map(card).join("");
    if (S.tab === "leet" && c.id === "queue") {
      cards = `<button class="btn-new" data-new>+ NEW VIDEO</button>` +
        pendingLeets().map((j) => `<div class="card leet live" style="--c:var(--ac)"><div style="position:relative">${frame("", "IN PRODUCTION", "", true)}
          <div class="over"><span class="slug">${esc(j.title.replace(/^leet: /, ""))}</span></div></div>${exportBar(j)}</div>`).join("") + cards;
    }
    if (!cards) cards = `<div class="empty">nothing here</div>`;
    return `<section class="col" data-col="${c.id}" style="--c:${c.c}">
      <div class="col-head"><span class="idx">0${ci + 1}</span><b>${c.title}</b>${c.sub ? `<span class="sub">${c.sub}</span>` : ""}<span class="n">${total}</span></div>
      <div class="col-cards">${cards}${more}</div></section>`;
  }).join("");
  if (board._html !== html) board.innerHTML = board._html = html; // unchanged polls leave the DOM alone
}

function jobHTML(j, open) {
  const cls = j.running ? "run" : j.ok ? "ok" : "fail";
  const mark = j.running ? `<span class="spinner"></span>` : j.ok ? "✓" : "✗";
  return `<div class="job ${cls}" data-job="${j.id}">
    <div class="job-top">${mark} <span>${esc(j.title)}</span><span class="last">${esc(j.lines.at(-1) || "")}</span><span class="when">${ago(j.running ? j.started : j.ended)}</span></div>
    ${open ? `<pre class="log">${esc(j.lines.join("\n")) || '<span class="t">no output yet</span>'}</pre>` : ""}
  </div>`;
}

function renderDock() {
  const jobs = S.data?.jobs || [];
  const running = jobs.filter((j) => j.running).length;
  const dock = $("#dock");
  dock.hidden = !jobs.length;
  dock.classList.toggle("open", S.dock);
  $("#dock-n").innerHTML = running ? `<span class="spinner"></span>${running} running` : `${jobs.length} done`;
  if (!S.dock) return;
  const body = $("#dock-body");
  const keepScroll = [...body.querySelectorAll(".log")].map((l) => [l.closest("[data-job]").dataset.job, l.scrollTop, l.scrollHeight - l.scrollTop - l.clientHeight < 8]);
  const html = jobs.map((j) => jobHTML(j, S.jobOpen.has(j.id))).join("");
  if (body._html === html) return;
  body.innerHTML = body._html = html;
  for (const [id, top, atEnd] of keepScroll) {
    const l = body.querySelector(`[data-job="${id}"] .log`);
    if (l) l.scrollTop = atEnd ? l.scrollHeight : top;
  }
}

// ---------- overlays ----------
const PANELS = { new: newPanel, story: storyPanel, leet: leetPanel, footage: footagePanel, meme: memePanel };

// what an open panel was built from, minus the live bits renderOverlayLive keeps fresh
function panelSig(type, key) {
  const d = S.data;
  const it = !d ? null : type === "story" ? d.stories.find((x) => x.key === key)
    : type === "leet" ? d.leets.find((x) => x.slug === key)
    : type === "footage" ? d.footage.find((x) => x.file === key)
    : type === "meme" ? d.memes.find((x) => x.id === key) : null;
  if (!it) return "gone";
  const { checks, status, flags, ...rest } = it; // flags: the open player owns them
  return JSON.stringify(rest);
}

function openOverlay(type, key) {
  S.open = { type, key, sig: panelSig(type, key) };
  if (type === "footage") {
    S.flags = (S.data?.footage.find((x) => x.file === key)?.flags || []).map((f) => ({ ...f }));
    S.zoom = null;
    S.ccPreviewFor = null;
    S.ccPreviewPair = null;
  }
  S.armed = null;
  const ov = $("#overlay");
  ov.hidden = false;
  ov.innerHTML = PANELS[type](key);
  renderOverlayLive();
  const first = ov.querySelector("textarea");
  if (type === "new" && first) first.focus();
}

function closeOverlay() {
  S.open = null;
  S.armed = null;
  $("#overlay").hidden = true;
  $("#overlay").innerHTML = "";
}

const head = (title, status) => `<div class="panel-head"><h2>${esc(title)}</h2>${status ? `<span class="status" id="ov-status" style="--sc:${STATUS_C[status]}">${status}</span>` : ""}<button class="btn x" data-close>ESC ✕</button></div>`;

function newPanel() {
  return `<div class="panel narrow">${head("NEW LEETCODE VIDEO")}
    <div class="panel-body one">
      <div class="field"><label>QUESTION</label>
        <textarea id="nq" rows="4" placeholder="853. Car Fleet, or paste the whole problem statement"></textarea>
        <span class="hint">A title with its number is enough; pasting the full statement + examples is better.</span></div>
      <div class="field"><label>NOTES · TIPS · FEATURES</label>
        <textarea id="nn" rows="5" placeholder="e.g. mention the monotonic stack trick, show what happens with duplicates, female voice"></textarea>
        <span class="hint">Every note shows up in the video. Headless Claude writes, renders and checks it (10-30 min); it's staged for upload when done.</span></div>
      <div class="actions"><button class="btn primary" data-start>▶ MAKE VIDEO <kbd>⌘↵</kbd></button><button class="btn" data-close>CANCEL</button></div>
    </div></div>`;
}

function storyPanel(key) {
  const s = S.data.stories.find((x) => x.key === key);
  if (!s) return `<div class="panel narrow">${head(key)}<div class="panel-body one">gone</div></div>`;
  const media = s.video
    ? `<video class="tall" src="${file(s.video, s.modified)}" controls preload="metadata" ${s.thumb ? `poster="${file(s.thumb, s.modified)}"` : ""}></video>`
    : `<div class="empty" style="padding:60px 0">not rendered yet</div>`;
  const body = [s.hook && `<p class="hookp">${esc(s.hook)}</p>`, ...(s.body || []).map((p) => `<p>${esc(p)}</p>`)].filter(Boolean).join("");
  return `<div class="panel">${head(s.key, s.status)}
    <div class="panel-body">
      <div>
        <div class="block">${media}</div>
        <div class="block"><div class="sec">ACTIONS</div><div class="actions" id="ov-actions"></div></div>
        ${s.script ? `<div class="block"><div class="sec">REVISE WITH CLAUDE</div>
          <div class="row"><textarea id="rv" rows="2" placeholder="e.g. punchier hook, cut the gym backstory"></textarea><button class="btn primary" data-revise>✎ REVISE</button></div></div>` : ""}
        <div class="block" id="ov-log"></div>
      </div>
      <div>
        ${s.script ? `<div class="block"><div class="sec">CHECKS · ${esc(s.script)}</div><ul class="checks" id="ov-checks"></ul></div>` : ""}
        <div class="block"><div class="sec">${s.script ? "SCRIPT" : "STORY"}</div>
          <div class="script">${body || '<span class="t">no script yet. WRITE drafts one with Claude</span>'}</div></div>
      </div>
    </div></div>`;
}

function leetPanel(slug) {
  const l = S.data.leets.find((x) => x.slug === slug);
  if (!l) return `<div class="panel narrow">${head(slug)}<div class="panel-body one">gone</div></div>`;
  const media = l.video
    ? `<video src="${file(l.video, l.modified)}" controls preload="metadata" ${l.thumb ? `poster="${file(l.thumb, l.modified)}"` : ""}></video>`
    : `<div class="empty" style="padding:60px 0">no render yet</div>`;
  return `<div class="panel">${head(l.title, l.status)}
    <div class="panel-body">
      <div>
        <div class="block">${media}</div>
        <div class="block"><div class="sec">ACTIONS</div><div class="actions" id="ov-actions"></div></div>
        <div class="block" id="ov-log"></div>
      </div>
      <div>
        <div class="block"><div class="sec">ADD NOTES → CLAUDE REVISES THE VIDEO</div>
          <div class="row"><textarea id="ln" rows="3" placeholder="e.g. slow down the walkthrough, add the O(1) space follow-up"></textarea><button class="btn primary" data-leetnotes>✎ REVISE</button></div></div>
        ${l.error ? `<div class="block"><div class="sec">LAST RUN</div><div class="err">✗ ${esc(l.error)}</div></div>` : ""}
        ${l.caption ? `<div class="block"><div class="sec">POST CAPTION · caption.txt</div><pre class="pre">${esc(l.caption)}</pre></div>` : ""}
        <div class="block"><div class="sec">REQUEST · request.md</div><pre class="pre">${esc(l.request || "")}</pre></div>
      </div>
    </div></div>`;
}

function footagePanel(key) {
  const f = S.data.footage.find((x) => x.file === key);
  if (!f) return `<div class="panel narrow">${head(key)}<div class="panel-body one">gone</div></div>`;
  const moments = f.moments.map((m) => `<div class="moment" data-sheet="${esc(file(m.sheet))}" title="view the frame sheet">
      <img src="${file(m.sheet)}" loading="lazy" alt="">
      <div class="moment-meta"><b>${hms(m.start)} - ${hms(m.end)}</b><button class="btn tiny" data-seek="${m.start}" data-seek-end="${m.end}" title="preview just this moment">▶</button>
        ${m.kind ? `<span class="chip bad">${esc(m.kind)}</span>` : ""}<span class="chip">score ${(+m.score).toFixed(1)}</span></div></div>`).join("");
  return `<div class="panel">${head(f.name, f.scanned ? "scanned" : "unscanned")}
    <div class="panel-body split">
      <div class="col-main">
        <div class="block player-block">
          <video id="player" class="player" src="${file(f.file)}" controls preload="metadata" playsinline></video>
          <div class="tl-bar">
            <span class="tl-zoom-label" id="tl-zoom-label">full recording</span>
            <button class="btn tiny" id="tl-zoom-toggle" disabled>🔍 ZOOM TO FLAG</button>
          </div>
          <div class="timeline" id="timeline" title="click to jump, or drag a trending sound here">
            <span id="tl-moments"></span>
            <span id="tl-flags"></span><b class="playhead" id="playhead"></b></div>
          <div class="flag-controls">
            <input id="fnote" placeholder="note for Claude (optional): what happens / caption idea" maxlength="300">
            <select id="fpreset" title="color-correction preset to bake in when this flag becomes a meme">
              <option value="">no color correction</option>
              <option value="natural">natural</option>
              <option value="punchy">punchy</option>
              <option value="warm">warm</option>
              <option value="ultra">ultra</option>
            </select>
            <select id="fsize" title="caption font size in pixels. default uses memes.size in config.yaml">
              <option value="0">font size</option>
              <option value="48">48</option>
              <option value="64">64</option>
              <option value="80">80</option>
              <option value="96">96</option>
              <option value="120">120</option>
            </select>
            <button class="btn primary" data-flag>⚑ FLAG HERE <kbd>F</kbd></button>
            <button class="btn" data-flagend>⇥ SET END <kbd>E</kbd></button>
            <span class="keys">space play · ←/→ 5s · ⇧ 1s · J/L 30s · , . frame</span>
          </div>
          <div id="ov-flags"></div>
        </div>
        <div class="block"><div class="sec">ACTIONS · ${esc(f.file)} · ${hms(f.duration)}${f.cuts ? ` · ${f.cuts} raw cuts` : ""}</div><div class="actions" id="ov-actions"></div></div>
        <div class="block" id="ov-log"></div>
        <div class="block"><div class="sec">MOMENTS · ${f.moments.length} · loudest / busiest seconds the scan found</div>
          ${f.scanned ? `<div class="moments">${moments}</div>` : `<div class="empty" style="padding:40px 0">scan it to find the moments worth clipping</div>`}</div>
      </div>
      <div class="col-side">${trendingSidebar()}</div>
    </div></div>`;
}

// --- trending sidebar: drag a sound bite from trending/ onto the timeline to flag "put this sound here" ---
function trendingSidebar() {
  const sounds = S.data?.trending || [];
  return `<div class="block"><div class="sec">TRENDING · drag onto the timeline to mark a sound cue</div>
    ${sounds.length
      ? `<div class="trending">${sounds.map((t) => `<div class="trend-item" draggable="true" data-trend="${esc(t.file)}" title="drag onto the timeline">
          <button class="btn tiny" data-playsound="${esc(t.file)}" title="preview">▶</button><span>${esc(t.name)}</span></div>`).join("")}</div>`
      : `<div class="empty" style="padding:14px 0">drop sound bites in trending/ (mp3/wav) to see them here</div>`}
    </div>`;
}
let trendAudio;
function playSound(path) {
  try {
    if (trendAudio) trendAudio.pause();
    trendAudio = new Audio(file(path));
    trendAudio.play();
  } catch {}
}

// --- clips player: hand flags (work/flags/<stem>.json) for Claude / cuts ---
const CC_PRESETS = ["", "natural", "punchy", "warm", "ultra"];

// tlWindow: the time range the timeline bar currently represents -- the whole recording, or (once
// zoomed) just the selected flag's range, so dragging a sound onto a few seconds is actually precise.
function tlWindow() {
  const f = S.data?.footage.find((x) => x.file === S.open?.key);
  const dur = $("#player")?.duration || f?.duration || 1;
  if (S.zoom && S.zoom.key === S.open?.key) return { start: S.zoom.start, dur: Math.max(0.5, S.zoom.end - S.zoom.start), zoomed: true };
  return { start: 0, dur, zoomed: false };
}
const tlPct = (t) => { const w = tlWindow(); return (100 * (t - w.start)) / w.dur; };

function renderTimeline() {
  const f = S.data?.footage.find((x) => x.file === S.open?.key);
  if (!f) return;
  const w = tlWindow();
  const overlaps = (a, b) => b >= w.start - 0.001 && a <= w.start + w.dur + 0.001;
  const tm = $("#tl-moments");
  if (tm) tm.innerHTML = f.moments.filter((m) => overlaps(m.start, m.end))
    .map((m) => `<i class="tick moment-tick" style="left:${tlPct(m.start)}%"></i>`).join("");
  const zb = $("#tl-zoom-toggle"), zl = $("#tl-zoom-label");
  if (zb) {
    const sel = S.flagSel != null ? S.flags[S.flagSel] : null;
    zb.disabled = !w.zoomed && !(sel && sel.end != null);
    zb.textContent = w.zoomed ? "⤢ FULL VIEW" : "🔍 ZOOM TO FLAG";
  }
  if (zl) zl.textContent = w.zoomed ? `zoomed: ${hms(w.start)} – ${hms(w.start + w.dur)}` : "full recording";
}

let flagSaveT;
function saveFlags() {
  clearTimeout(flagSaveT);
  const key = S.open?.key;
  const body = JSON.stringify(S.flags.map((f) => ({ t: +f.t.toFixed(2), end: f.end == null ? null : +f.end.toFixed(2), note: f.note || "", preset: f.preset || "", size: +f.size || 0 })));
  flagSaveT = setTimeout(() => act({ do: "flags", key, text: body }), 300);
}
function renderFlags() {
  const box = $("#ov-flags");
  if (!box) return;
  const w = tlWindow();
  const overlaps = (a, b) => b >= w.start - 0.001 && a <= w.start + w.dur + 0.001;
  $("#tl-flags").innerHTML = S.flags.filter((f) => overlaps(f.t, f.end ?? f.t)).map((f) => f.end != null
    ? `<i class="tick flag-range" style="left:${tlPct(f.t)}%;width:${Math.max(0.3, (100 * (f.end - f.t)) / w.dur)}%"></i>`
    : `<i class="tick flag-tick" style="left:${tlPct(f.t)}%"></i>`).join("");
  box.innerHTML = S.flags.length
    ? `<div class="sec">FLAGS · ${S.flags.length} · Claude clips these first · point = payoff here, range = exact clip</div>
       <div class="flags">${S.flags.map((f, i) => `<div class="flag${S.flagSel === i ? " sel" : ""}">
         <div class="flag-row">
           <button class="btn tiny" data-seek="${f.t}" data-seek-end="${f.end ?? ""}" data-sel="${i}">⚑ F${i + 1} · ${hms(f.t)}${f.end != null ? ` → ${hms(f.end)}` : ""}</button>
           <input class="flag-note" data-note="${i}" value="${esc(f.note || "")}" placeholder="note for Claude" maxlength="300">
           <select class="cc-select" data-presetsel="${i}" title="color-correction preset">
             ${CC_PRESETS.map((p) => `<option value="${p}"${f.preset === p ? " selected" : ""}>${p || "no cc"}</option>`).join("")}
           </select>
           <select class="cc-select" data-sizesel="${i}" title="caption font size in pixels. default uses memes.size in config.yaml">
             ${[0, 48, 64, 80, 96, 120].map((n) => `<option value="${n}"${(+f.size || 0) === n ? " selected" : ""}>${n ? n : "font"}</option>`).join("")}
           </select>
           <button class="btn tiny primary" data-makememe="${i}" title="write memes/<id>.md from this flag and render it, right now">✂ MAKE MEME</button>
           ${f.preset ? `<button class="btn tiny" data-capcut="${i}" title="cuts this flag's range to cuts/&lt;stem&gt;/cc_&lt;t&gt;.mp4 and opens it in CapCut">🎨 CAPCUT</button>` : ""}
           <button class="btn tiny danger" data-unflag="${i}" title="delete flag">✕</button>
         </div>
         ${S.ccPreviewFor === i ? `<div class="cc-preview">${S.ccPreviewPair
           ? `<div><span class="cc-label">before</span><video src="${file(S.ccPreviewPair.original)}" controls muted></video></div>
              <div><span class="cc-label">${esc(f.preset)}</span><video src="${file(S.ccPreviewPair.corrected)}" controls muted></video></div>`
           : `<div class="empty" style="padding:10px 0">cutting a preview…</div>`}</div>` : ""}
         </div>`).join("")}</div>`
    : `<div class="empty" style="padding:14px 0">watch it and press F at anything funny: Claude and cuts will clip your flags</div>`;
  renderTimeline();
}
async function ccPreview(i) {
  const f = S.flags[i];
  if (!f) return;
  const key = S.open?.key || "";
  if (!f.preset) {
    S.ccPreviewFor = null;
    S.ccPreviewPair = null;
    return renderFlags();
  }
  S.ccPreviewFor = i;
  S.ccPreviewPair = null;
  renderFlags();
  try {
    const r = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ do: "cc-preview", key, text: JSON.stringify({ t: f.t, end: f.end, preset: f.preset }) }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { toast(j.error || r.statusText, true); S.ccPreviewFor = null; return renderFlags(); }
    S.ccPreviewPair = JSON.parse(j.message);
  } catch (e) {
    toast(String(e), true);
    S.ccPreviewFor = null;
  }
  renderFlags();
}
function addFlag() {
  const v = $("#player");
  if (!v) return;
  const t = v.currentTime;
  const note = $("#fnote").value.trim();
  const preset = $("#fpreset")?.value || "";
  const size = +($("#fsize")?.value || 0);
  S.flags.push({ t, end: null, note, preset, size });
  S.flags.sort((a, b) => a.t - b.t);
  S.flagSel = S.flags.findIndex((f) => f.t === t);
  $("#fnote").value = "";
  if ($("#fpreset")) $("#fpreset").value = "";
  SFX.play("arm");
  renderFlags();
  saveFlags();
  toast(`flagged ${hms(t)}`);
  if (preset) ccPreview(S.flagSel);
}
function setFlagEnd() {
  const v = $("#player");
  const f = S.flags[S.flagSel];
  if (!v || !f) return toast("flag a start first (F)", true);
  if (v.currentTime <= f.t + 0.5) return toast("move past the flag's start, then press E", true);
  f.end = v.currentTime;
  SFX.play("click");
  renderFlags();
  saveFlags();
  toast(`F${S.flagSel + 1}: ${hms(f.t)} → ${hms(f.end)}`);
}
function wirePlayer() {
  const v = $("#player");
  if (!v || v.dataset.wired) return;
  v.dataset.wired = "1";
  const ph = () => {
    const p = $("#playhead");
    if (p) p.style.left = `${Math.max(0, Math.min(100, tlPct(v.currentTime)))}%`;
    if (S.previewUntil != null && v.currentTime >= S.previewUntil) {
      v.pause();
      S.previewUntil = null;
    }
  };
  v.addEventListener("timeupdate", ph);
  v.addEventListener("loadedmetadata", () => (renderFlags(), ph()));
  $("#timeline").addEventListener("click", (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    S.previewUntil = null; // manual scrub: let it play on, don't cut it off mid-recording
    const w = tlWindow();
    if (v.duration) v.currentTime = w.start + ((e.clientX - r.left) / r.width) * w.dur;
  });
  const tl = $("#timeline");
  tl.addEventListener("dragover", (e) => { e.preventDefault(); tl.classList.add("drop-ready"); });
  tl.addEventListener("dragleave", () => tl.classList.remove("drop-ready"));
  tl.addEventListener("drop", (e) => {
    e.preventDefault();
    tl.classList.remove("drop-ready");
    const sound = e.dataTransfer.getData("text/trend-sound");
    if (!sound || !v.duration) return;
    const r = tl.getBoundingClientRect();
    const w = tlWindow();
    const t = Math.max(0, Math.min(v.duration, w.start + ((e.clientX - r.left) / r.width) * w.dur));
    S.flags.push({ t, end: null, note: `sfx: ${sound.split("/").pop()}` });
    S.flags.sort((a, b) => a.t - b.t);
    S.flagSel = S.flags.findIndex((f) => f.t === t);
    SFX.play("arm");
    renderFlags();
    saveFlags();
    toast(`sfx ${sound.split("/").pop()} @ ${hms(t)}`);
  });
  $("#tl-zoom-toggle").addEventListener("click", () => {
    const w = tlWindow();
    if (w.zoomed) {
      S.zoom = null;
    } else {
      const sel = S.flagSel != null ? S.flags[S.flagSel] : null;
      if (sel && sel.end != null) S.zoom = { key: S.open.key, start: sel.t, end: sel.end };
    }
    SFX.play("click");
    renderFlags();
  });
  $("#ov-flags").addEventListener("change", (e) => {
    const i = e.target.dataset.note;
    if (i != null && S.flags[i]) (S.flags[i].note = e.target.value.trim()), saveFlags();
    const pi = e.target.dataset.presetsel;
    if (pi != null && S.flags[pi]) {
      S.flags[pi].preset = e.target.value;
      saveFlags();
      ccPreview(+pi);
    }
    const si = e.target.dataset.sizesel;
    if (si != null && S.flags[si]) (S.flags[si].size = +e.target.value || 0), saveFlags();
  });
  renderFlags();
}
function playerKey(e) {
  const v = $("#player");
  if (!v) return false;
  const step = (d) => (v.currentTime = Math.max(0, Math.min(v.duration || 1e9, v.currentTime + d)));
  const k = e.key;
  if (k === "f" || k === "F") addFlag();
  else if (k === "e" || k === "E") setFlagEnd();
  else if (k === " ") v.paused ? v.play() : v.pause();
  else if (k === "ArrowLeft") step(e.shiftKey ? -1 : -5);
  else if (k === "ArrowRight") step(e.shiftKey ? 1 : 5);
  else if (k === "j" || k === "J") step(-30);
  else if (k === "l" || k === "L") step(30);
  else if (k === ",") v.pause(), step(-1 / 30);
  else if (k === ".") v.pause(), step(1 / 30);
  else return false;
  e.preventDefault();
  return true;
}

function memePanel(id) {
  const m = S.data.memes.find((x) => x.id === id);
  if (!m) return `<div class="panel narrow">${head(id)}<div class="panel-body one">gone</div></div>`;
  const media = m.video
    ? `<video class="tall" src="${file(m.video, m.modified)}" controls preload="metadata" ${m.thumb ? `poster="${file(m.thumb, m.modified)}"` : ""}></video>`
    : `<div class="empty" style="padding:60px 0">not rendered yet</div>`;
  return `<div class="panel">${head(m.id, m.status)}
    <div class="panel-body">
      <div>
        <div class="block">${media}</div>
        <div class="block"><div class="sec">ACTIONS</div><div class="actions" id="ov-actions"></div></div>
        <div class="block" id="ov-log"></div>
      </div>
      <div>
        <div class="block"><div class="sec">CAPTION</div><div class="script"><p class="hookp">${esc(m.caption)}</p></div></div>
        <div class="block"><div class="sec">CLIP</div><pre class="pre">${esc(m.clip)}\n${esc(m.start)} → ${esc(m.end)}  ·  ${secs(m.seconds)}</pre></div>
        ${m.beats.length ? `<div class="block"><div class="sec">BEATS</div><pre class="pre">${esc(m.beats.join("\n"))}</pre></div>` : ""}
        <div class="block"><div class="sec">FILE</div><pre class="pre">${esc(m.file)}</pre></div>
      </div>
    </div></div>`;
}

function armBtn(id, label, cls = "") {
  const armed = S.armed === id;
  return `<button class="btn ${cls}${armed ? " armed" : ""}" data-arm="${esc(id)}">${armed ? "● CLICK AGAIN TO GO LIVE" : label}</button>`;
}

// the parts of an open panel that change while it's open (inputs and the video are left alone)
function renderOverlayLive() {
  if (!S.open || !S.data || S.open.type === "new") return;
  const { type, key } = S.open;
  const sig = panelSig(type, key);
  if (sig !== S.open.sig) { // e.g. a draft wrote the script, or a render finished: rebuild, keep typed text
    const typed = [...$("#overlay").querySelectorAll("textarea, #fnote")].map((t) => [t.id, t.value, t === document.activeElement]);
    const vid = $("#overlay video");
    if (vid && !vid.paused) return; // don't yank a playing video; rebuild on a later poll
    S.open.sig = sig;
    const at = vid ? [vid.currentTime, vid.getAttribute("src")] : null;
    $("#overlay").innerHTML = PANELS[type](key);
    const nv = $("#overlay video");
    if (at && nv && nv.getAttribute("src") === at[1]) nv.addEventListener("loadedmetadata", () => (nv.currentTime = at[0]), { once: true });
    for (const [id, v, focused] of typed) {
      const t = document.getElementById(id);
      if (t) (t.value = v), focused && t.focus();
    }
  }
  const job = jobsFor(key)[0];
  const live = !!liveJob(key);
  let actions = "";
  let status;
  if (type === "story") {
    const s = S.data.stories.find((x) => x.key === key);
    if (!s) return;
    status = s.status;
    const probs = s.checks.filter((c) => c.level > 0);
    const ck = $("#ov-checks");
    if (ck) ck.innerHTML = s.checks.map((c) => `<li class="l${c.level}" data-i="${ICON[c.level]}">${esc(c.label)}</li>`).join("");
    actions = [
      s.status === "new" && `<button class="btn primary" data-do="write" ${live ? "disabled" : ""}>✎ WRITE SCRIPT</button>`,
      s.script && probs.length && s.status !== "posted" && `<button class="btn" data-do="fix" ${live ? "disabled" : ""}>⚒ FIX ${probs.length} PROBLEM${probs.length > 1 ? "S" : ""}</button>`,
      `<button class="btn" data-do="edit">✎ EDIT FILE</button>`,
      s.video && `<button class="btn" data-reveal="${esc(s.video)}">⌕ REVEAL</button>`,
      (s.status === "rendered" || s.status === "stale") && armBtn("upload", "▶ PUBLISH · YOUTUBE + TIKTOK", "publish"),
      (s.status === "rendered" || s.status === "stale") && armBtn("posted", "✓ MARK POSTED", "danger"),
    ];
  } else if (type === "footage") {
    const f = S.data.footage.find((x) => x.file === key);
    if (!f) return;
    status = f.scanned ? "scanned" : "unscanned";
    actions = [
      !f.scanned && `<button class="btn primary" data-do="scan" ${live ? "disabled" : ""}>◎ SCAN FOR MOMENTS</button>`,
      f.flags.length > 0 && `<button class="btn primary" data-do="automemes-flags" ${live ? "disabled" : ""}>✦ CLAUDE: CLIP MY ${f.flags.length} FLAG${f.flags.length > 1 ? "S" : ""}</button>`,
      f.scanned && `<button class="btn ${f.flags.length ? "" : "primary"}" data-do="automemes" ${live ? "disabled" : ""}>✦ CLAUDE: FIND MEMES${f.flags.length ? " + FLAGS" : ""}</button>`,
      f.flags.length > 0 && `<button class="btn" data-do="cuts-flags" title="raw clips land in cuts/ for Palmier Pro" ${live ? "disabled" : ""}>✂ CUT MY FLAGS</button>`,
      f.scanned && `<button class="btn" data-do="cuts" title="raw clips land in cuts/ for Palmier Pro" ${live ? "disabled" : ""}>✂ CUT RAW CLIPS</button>`,
      `<button class="btn" data-reveal="${esc(f.file)}">⌕ REVEAL</button>`,
    ];
  } else if (type === "meme") {
    const m = S.data.memes.find((x) => x.id === key);
    if (!m) return;
    status = m.status;
    actions = [
      m.status !== "posted" && `<button class="btn ${m.status === "new" || m.status === "stale" ? "primary" : ""}" data-do="meme-render" ${live ? "disabled" : ""}>▶ ${m.video ? "RE-RENDER" : "RENDER"}</button>`,
      (m.status === "rendered" || m.status === "stale") && armBtn("meme-upload", "▶ PUBLISH · YOUTUBE + TIKTOK", "publish"),
      (m.status === "rendered" || m.status === "stale") && armBtn("meme-posted", "✓ MARK POSTED", "danger"),
      `<button class="btn" data-do="meme-edit">✎ EDIT FILE</button>`,
      m.video && `<button class="btn" data-reveal="${esc(m.video)}">⌕ REVEAL</button>`,
      armBtn("meme-delete", "🗑 DELETE", "danger"),
    ];
  } else {
    const l = S.data.leets.find((x) => x.slug === key);
    if (!l) return;
    status = l.status;
    actions = [
      l.video && l.status !== "posted" && `<button class="btn" data-do="leet-stage" ${live ? "disabled" : ""}>⇢ ${l.status === "staged" ? "RE-STAGE" : "STAGE"}</button>`,
      l.status === "staged" && armBtn("leet-upload", "▶ PUBLISH · YOUTUBE + TIKTOK", "publish"),
      `<button class="btn" data-do="leet-folder">▤ FOLDER</button>`,
      l.video && `<button class="btn" data-reveal="${esc(l.video)}">⌕ REVEAL</button>`,
    ];
  }
  const a = $("#ov-actions");
  if (a) a.innerHTML = actions.filter(Boolean).join("");
  const st = $("#ov-status");
  if (st) {
    st.textContent = status;
    st.style.setProperty("--sc", STATUS_C[status] || "var(--muted)");
  }
  const lg = $("#ov-log");
  if (lg) {
    if (!job) lg.innerHTML = "";
    else {
      const pre = lg.querySelector(".log");
      const atEnd = !pre || pre.scrollHeight - pre.scrollTop - pre.clientHeight < 8;
      lg.innerHTML = `<div class="sec">${job.running ? "RUNNING" : job.ok ? "LAST RUN ✓" : "LAST RUN ✗"} · ${esc(job.title)}</div><pre class="log">${esc(job.lines.join("\n")) || "…"}</pre>`;
      const p2 = lg.querySelector(".log");
      if (atEnd) p2.scrollTop = p2.scrollHeight;
    }
  }
  if (type === "footage") wirePlayer();
}

// ---------- events ----------
document.addEventListener("dragstart", (e) => {
  const item = e.target.closest("[data-trend]");
  if (!item) return;
  e.dataTransfer.setData("text/trend-sound", item.dataset.trend);
  e.dataTransfer.effectAllowed = "copy";
});
document.addEventListener("click", async (e) => {
  if (e.target.closest("#lightbox")) return $("#lightbox").remove();
  const play = e.target.closest("[data-playsound]");
  if (play) return playSound(play.dataset.playsound);
  const seek = e.target.closest("[data-seek]");
  if (seek && $("#player")) {
    const v = $("#player");
    const start = +seek.dataset.seek;
    v.currentTime = start;
    // preview just this moment/flag instead of playing on into the rest of the recording
    S.previewUntil = seek.dataset.seekEnd ? +seek.dataset.seekEnd : start + 6;
    v.play();
    if (seek.dataset.sel != null) (S.flagSel = +seek.dataset.sel), renderFlags();
    v.scrollIntoView({ block: "nearest", behavior: "smooth" });
    return;
  }
  const makememe = e.target.closest("[data-makememe]");
  if (makememe) {
    const f = S.flags[+makememe.dataset.makememe];
    if (!f) return;
    const key = S.open?.key || "";
    SFX.play("shoot");
    return void act({ do: "meme-make", key, text: JSON.stringify({ t: f.t, end: f.end, note: f.note, preset: f.preset, size: +f.size || 0 }) });
  }
  const capcut = e.target.closest("[data-capcut]");
  if (capcut) {
    const f = S.flags[+capcut.dataset.capcut];
    if (!f) return;
    const key = S.open?.key || "";
    return void act({ do: "open-capcut", key, text: JSON.stringify({ t: f.t, end: f.end }) });
  }
  if (e.target.closest("[data-flag]")) return addFlag();
  if (e.target.closest("[data-flagend]")) return setFlagEnd();
  const unflag = e.target.closest("[data-unflag]");
  if (unflag) {
    S.flags.splice(+unflag.dataset.unflag, 1);
    S.flagSel = null;
    S.ccPreviewFor = null;
    S.ccPreviewPair = null;
    SFX.play("close");
    renderFlags();
    return saveFlags();
  }
  const sheet = e.target.closest("[data-sheet]");
  if (sheet) {
    SFX.play("open");
    const lb = document.createElement("div");
    lb.id = "lightbox";
    lb.innerHTML = `<img src="${sheet.dataset.sheet}" alt="">`;
    return document.body.append(lb);
  }
  const t = e.target.closest("button, [data-open], .job-top, #dock-head");
  if (!t) {
    if (e.target.id === "overlay") SFX.play("close"), closeOverlay();
    return;
  }
  // sounds: specific ones here; job-starting buttons get theirs from act()
  if (t.dataset.tab) SFX.play("tab");
  else if (t.dataset.open || t.hasAttribute("data-new")) SFX.play("open");
  else if (t.hasAttribute("data-close")) SFX.play("close");
  else if (t.dataset.arm && S.armed !== t.dataset.arm) SFX.play("arm");
  else if (!t.dataset.do && !t.dataset.arm && !t.matches("[data-start],[data-revise],[data-leetnotes],#sfx-toggle")) SFX.play("click");
  if (t.id === "llm-toggle") {
    const next = (S.data?.llm || "").startsWith("openrouter") ? "claude" : "openrouter";
    if (await act({ do: "llm", text: next })) toast(next === "openrouter" ? "agents now run on OpenRouter (per-token backup)" : "agents back on Claude");
    return;
  }
  if (t.id === "sfx-toggle") {
    SFX.toggle();
    return renderChrome();
  }
  if (t.id === "dock-head") {
    S.dock = !S.dock;
    store.set("dock", S.dock ? "1" : "0");
    return renderDock();
  }
  if (t.classList.contains("job-top")) {
    const id = +t.closest("[data-job]").dataset.job;
    S.jobOpen.has(id) ? S.jobOpen.delete(id) : S.jobOpen.add(id);
    return renderDock();
  }
  if (t.dataset.tab) {
    S.tab = t.dataset.tab;
    store.set("tab", S.tab);
    return render();
  }
  if (t.dataset.open) return openOverlay(t.dataset.open, t.dataset.key);
  if (t.hasAttribute("data-new")) return openOverlay("new");
  if (t.hasAttribute("data-close")) return closeOverlay();
  if (t.hasAttribute("data-showall")) {
    S.showAllPosted = true;
    return renderBoard();
  }
  if (t.dataset.reveal) return act({ do: "reveal", key: t.dataset.reveal });
  if (t.id === "accent-toggle" || t.id === "theme-toggle") return toggleSkin(t.id);

  const key = S.open?.key || "";
  if (t.dataset.do) return act({ do: t.dataset.do, key });
  if (t.dataset.arm) {
    if (S.armed !== t.dataset.arm) {
      S.armed = t.dataset.arm;
      return renderOverlayLive();
    }
    S.armed = null;
    const ok = await act({ do: t.dataset.arm, key });
    if (ok && t.dataset.arm === "meme-delete") {
      closeOverlay();
      S.tab = "clips";
      store.set("tab", "clips");
      return render();
    }
    return renderOverlayLive();
  }
  if (t.hasAttribute("data-revise")) {
    const v = $("#rv").value.trim();
    if (v && (await act({ do: "revise", key, text: v }))) $("#rv").value = "";
    return;
  }
  if (t.hasAttribute("data-leetnotes")) {
    const v = $("#ln").value.trim();
    if (v && (await act({ do: "leet-notes", key, notes: v }))) $("#ln").value = "";
    return;
  }
  if (t.hasAttribute("data-start")) return startNew();
});

async function startNew() {
  const q = $("#nq").value.trim();
  if (!q) return toast("type a LeetCode question", true);
  if (await act({ do: "leet", text: q, notes: $("#nn").value.trim() })) {
    closeOverlay();
    S.tab = "leet";
    store.set("tab", "leet");
    render();
  }
}

document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName);
  if (e.key === "Escape" && $("#lightbox")) return $("#lightbox").remove();
  if (e.key === "Escape") {
    if (S.armed) {
      S.armed = null;
      return renderOverlayLive();
    }
    if (S.open) return SFX.play("close"), closeOverlay();
    if (typing) return document.activeElement.blur();
  }
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && S.open) {
    e.preventDefault();
    if (S.open.type === "new") return startNew();
    const btn = document.activeElement?.id === "rv" ? $("[data-revise]") : document.activeElement?.id === "ln" ? $("[data-leetnotes]") : null;
    return btn?.click();
  }
  if (e.key === "Enter" && document.activeElement?.id === "fnote") return e.preventDefault(), addFlag();
  if (!typing && !e.metaKey && !e.ctrlKey && !e.altKey && S.open?.type === "footage" && playerKey(e)) return;
  if (typing || e.metaKey || e.ctrlKey || e.altKey || S.open) return;
  if (e.key === "/") {
    e.preventDefault();
    $("#search").focus();
  } else if (e.key === "1" || e.key === "2" || e.key === "3") {
    SFX.play("tab");
    S.tab = { 1: "stories", 2: "leet", 3: "clips" }[e.key];
    store.set("tab", S.tab);
    render();
  } else if (e.key === "n") {
    S.tab = "leet";
    store.set("tab", "leet");
    render();
    openOverlay("new");
  } else if (e.key === "r") poll();
});

$("#search").addEventListener("input", (e) => {
  S.q = e.target.value.trim().toLowerCase();
  renderBoard();
});

// ---------- skin ----------
const ACCENTS = ["crimson", "violet", "cyan", "amber", "green"];
function applySkin() {
  const a = store.get("accent", "crimson");
  const th = store.get("theme", "dark");
  if (a === "violet") delete document.documentElement.dataset.accent;
  else document.documentElement.dataset.accent = a;
  document.documentElement.dataset.theme = th;
  $("#accent-toggle").textContent = "◆ " + a.toUpperCase();
  $("#theme-toggle").textContent = "◐ " + th.toUpperCase();
}
function toggleSkin(id) {
  if (id === "accent-toggle") {
    const a = store.get("accent", "crimson");
    store.set("accent", ACCENTS[(ACCENTS.indexOf(a) + 1) % ACCENTS.length]);
  } else store.set("theme", store.get("theme", "dark") === "dark" ? "light" : "dark");
  applySkin();
}

// ---------- mac shell ----------
// Driver-style frameless window: the shell drags the window from the chrome bar except over these holes.
const shell = window.webkit?.messageHandlers?.shell;
if (shell) document.documentElement.classList.add("shell");
let lastHoles = "";
function reportChrome() {
  if (!shell) return;
  const holes = [...document.querySelectorAll(".chrome button")].map((b) => {
    const r = b.getBoundingClientRect();
    return [Math.floor(r.left), Math.ceil(r.right)];
  });
  const h = Math.ceil($("#chrome").getBoundingClientRect().height);
  const v = JSON.stringify({ h, holes });
  if (v !== lastHoles) shell.postMessage((lastHoles = v));
}
window.addEventListener("resize", reportChrome);

// ---------- go ----------
applySkin();
// timecode: HH:MM:SS:FF at 24 fps
setInterval(() => {
  const n = new Date();
  const p = (v) => String(v).padStart(2, "0");
  $("#clock").innerHTML = `${p(n.getHours())}:${p(n.getMinutes())}:${p(n.getSeconds())}<i>:${p(Math.floor(n.getMilliseconds() / 41.67))}</i>`;
}, 42);
poll();
setInterval(() => {
  if (!document.hidden) poll();
}, 1500);

// menu-style hover tick when the pointer moves onto a new card or button
let hoverEl = null;
document.addEventListener("mouseover", (e) => {
  const el = e.target.closest(".card, .btn, .btn-new, .tabs button");
  if (el && el !== hoverEl && !el.disabled) SFX.play("hover");
  hoverEl = el;
});
