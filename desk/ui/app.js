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
  project: store.get("project", "") || null,
  archived: false,
  open: null, // {type: "story"|"leet"|"new", key}
  armed: null, // destructive action waiting for a second click
  dock: store.get("dock", "0") === "1",
  jobOpen: new Set(),
  showAllPosted: false,
  momentSort: store.get("momentSort", "score"),
  clipFloor: store.get("clipFloor", "45"),
  merge: null, // meme ids picked for a merge, in play order; null when not merging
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
      const previous = new Set(S.data.jobs.map((j) => j.id));
      for (const j of d.jobs) {
        if (j.running || (previous.has(j.id) && !was.has(j.id))) continue;
        if (j.kind === "meme-open-palmier" || (j.kind === "meme-open-capcut" && (!j.ok || j.lines?.at(-1)?.includes("Finder"))))
          toast(j.lines?.at(-1) || j.title, !j.ok);
      }
      const ended = d.jobs.filter((j) => was.has(j.id) && !j.running);
      for (const j of ended) if (j.kind === "youtube-login") ytCheck(j.key.replace(/^youtube-/, ""));
      if (S.tab === "stats" && ended.some((j) => j.kind === "stats-pull")) loadStats();
      if (ended.some((j) => !j.ok)) SFX.play("fail");
      else if (ended.some((j) => !["posted", "stage"].includes(j.kind))) SFX.play("win");
    }
    if (!S.sfxLoaded) {
      S.sfxLoaded = true;
      SFX.load();
    }
    for (const j of d.jobs) j.lines ||= [];
    $(".mark").title = d.version ? `Storydesk ${d.version}` : "Storydesk";
    S.data = d;
    S.err = null;
  } catch (e) {
    S.err = e;
  }
  render();
}

const QUIET = ["cancel", "project-new", "project-rename", "project-archive", "project-unarchive", "project-delete", "edit", "meme-edit", "leet-folder", "reveal", "flags", "llm", "open-capcut", "meme-save", "meme-make", "rank-label"]; // actions that don't start a job

async function act(body) {
  try {
    const r = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) return SFX.play("fail"), toast(j.error || r.statusText, true), false;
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

// YouTube logins panel (header). Checks only run when asked: opening the panel the first time, or CHECK.
const YT_ACCOUNTS = [["stories", "Stories"], ["gta", "GTA"], ["lc", "LeetCode"]];
const YT_LABEL = { connected: "CONNECTED", expired: "EXPIRED", signin: "NEEDS SIGN-IN", unknown: "CAN'T VERIFY", checking: "CHECKING…" };
const YT = { open: false, rows: {}, checking: new Set() };

async function ytCheck(account = "") {
  const accts = account ? [account] : YT_ACCOUNTS.map(([a]) => a);
  accts.forEach((a) => YT.checking.add(a));
  renderYT();
  try {
    const r = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ do: "youtube-status", text: account }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || r.statusText);
    for (const row of JSON.parse(j.message)) YT.rows[row.account] = row;
  } catch (e) {
    for (const a of accts) YT.rows[a] = { account: a, status: "unknown", message: String(e.message || e) };
  } finally {
    accts.forEach((a) => YT.checking.delete(a));
    renderYT();
  }
}

function renderYT() {
  const pop = $("#yt-pop"), btn = $("#yt-toggle");
  const jobs = S.data?.jobs || [];
  const signingIn = (a) => jobs.some((j) => j.running && j.key === "youtube-" + a);
  const states = YT_ACCOUNTS.map(([a]) => YT.rows[a]?.status).filter(Boolean);
  if (btn) {
    btn.dataset.yt = !states.length ? "" : states.every((s) => s === "connected") ? "ok" : "warn";
    btn.classList.toggle("on", YT.open);
  }
  if (!pop) return;
  pop.hidden = !YT.open;
  if (!YT.open) return;
  const rows = YT_ACCOUNTS.map(([a, name]) => {
    const row = YT.rows[a];
    const st = YT.checking.has(a) ? "checking" : signingIn(a) ? "checking" : row?.status || "";
    const msg = signingIn(a) ? "finish signing in in your browser…" : YT.checking.has(a) ? "" : row?.message || "not checked yet";
    return `<div class="yt-row" data-st="${st}">
      <div class="yt-name"><b>${esc(name)}</b><span class="yt-st">${st ? YT_LABEL[st] : "—"}</span></div>
      <div class="yt-msg">${esc(msg)}</div>
      <div class="yt-acts"><button class="btn tiny" data-ytcheck="${a}" ${YT.checking.has(a) ? "disabled" : ""}>CHECK</button><button class="btn tiny${row && row.status !== "connected" ? " primary" : ""}" data-ytlogin="${a}" ${signingIn(a) ? "disabled" : ""}>SIGN IN</button></div>
    </div>`;
  }).join("");
  pop.innerHTML = `<div class="yt-head"><b>YOUTUBE ACCOUNTS</b><button class="btn tiny" data-ytcheck="" ${YT.checking.size ? "disabled" : ""}>CHECK ALL</button></div>${rows}`;
}

function ytToggle(open = !YT.open) {
  YT.open = open;
  if (open && !Object.keys(YT.rows).length) ytCheck();
  renderYT();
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
  { id: "scripted", title: "SCRIPT", sub: "edit and render", c: "var(--ac)", has: (s) => s.status === "scripted" || s.status === "stale" },
  { id: "rendered", title: "REVIEW", sub: "rendered", c: "var(--ok)", has: (s) => s.status === "rendered" },
  { id: "posted", title: "POSTED", sub: "", c: "var(--muted)", has: (s) => s.status === "posted" },
];
const LEET_COLS = [
  { id: "queue", title: "PRODUCTION", sub: "agent at work", c: "var(--ac)", has: (l) => ["new", "building", "failed"].includes(l.status) },
  { id: "rendered", title: "RENDERED", sub: "not staged", c: "var(--info)", has: (l) => l.status === "rendered" },
  { id: "staged", title: "STAGED", sub: "ready to post", c: "var(--ok)", has: (l) => l.status === "staged" },
  { id: "posted", title: "POSTED", sub: "", c: "var(--muted)", has: (l) => l.status === "posted" },
];
const CLIP_COLS = [
  { id: "footage", title: "FOOTAGE", sub: "recordings", c: "var(--info)", has: (x) => x._t === "f" },
  { id: "memes", title: "CLIP TO EDIT", sub: "edit and render", c: "var(--ac)", has: (x) => x._t === "m" && (x.status === "new" || x.status === "stale") },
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
  if (S.data && S.tab === "clips" && S.project && !clipView(S.data).current) selectProject(null);
  renderChrome();
  renderYT();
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
    const p = (d.llm || "").split(":")[0] || "claude";
    llm.textContent = "✦ " + p.toUpperCase();
    llm.classList.toggle("backup", p === "openrouter");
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
  const project = d?.projects?.find((p) => p.slug === S.project);
  const want = S.tab === "stories" ? "stories" + busy("batch") + busy("auto") + busy("fetch") : S.tab === "clips" ? "clips" + (project?.slug || "") + !!project?.missing + busy("memes") : S.tab === "stats" ? "stats" + busy("stats-pull") : "leet";
  if (acts.dataset.v !== want) {
    acts.dataset.v = want;
    acts.innerHTML =
      S.tab === "stories"
        ? `<button class="btn" data-do="fetch" ${busy("fetch") ? "disabled" : ""}>⇣ FETCH</button>
           <button class="btn" data-do="writeall">✎ WRITE ALL</button>
           <button class="btn" data-do="batch" ${busy("batch") || busy("auto") ? "disabled" : ""}>▶ BATCH</button>
           <button class="btn primary" data-do="auto" ${busy("batch") || busy("auto") ? "disabled" : ""}>⚡ AUTO</button>`
        : S.tab === "clips"
          ? project
            ? `<button class="btn st-launch" data-studio="${esc(project.video)}" ${project.missing ? "disabled" : ""}>SHORTS STUDIO</button>
               <button class="btn primary" data-render-project="${esc(project.slug)}" ${project.missing ? 'title="Recording missing"' : ""} ${project.missing || busy("memes") ? "disabled" : ""}>▶ RENDER THIS PROJECT</button>`
            : ""
          : S.tab === "stats"
            ? `<button class="btn primary" data-do="stats-pull" ${busy("stats-pull") ? "disabled" : ""}>${busy("stats-pull") ? "PULLING…" : "PULL NOW"}</button>`
            : `<button class="btn primary" data-new>+ NEW VIDEO <kbd>N</kbd></button>`;
  }
  if (!d) return ($("#readout").innerHTML = "");
  if (S.tab === "stories") {
    const n = d.stories.filter((s) => s.status === "new").length;
    const fix = d.stories.filter((s) => s.worst > 0 && s.status !== "posted" && s.script).length;
    const rev = d.stories.filter((s) => s.status === "rendered").length;
    $("#readout").innerHTML = statBox(d.stories.length, "stories") + statBox(n, "new") + statBox(rev, "in review", "good") + statBox(fix, "need fixes", fix ? "hot" : "");
  } else if (S.tab === "clips") {
    const view = clipView(d);
    if (view.current) {
      const counts = CLIP_COLS.map((col) => view.items.filter(col.has).length);
      const moments = view.items.find((x) => x._t === "f")?.moments.filter((m) => m.kind !== "found").length || 0;
      $("#readout").innerHTML = statBox(moments, "moments") + statBox(counts[1], "drafts") +
        statBox(counts[2], "rendered", "good") + statBox(counts[3], "posted");
    } else {
      const total = (key) => view.projects.reduce((n, p) => n + p[key], 0);
      $("#readout").innerHTML = statBox(view.inbox.length, "new footage") + statBox(view.projects.length, "projects") +
        statBox(total("drafts"), "drafts") + statBox(total("rendered"), "rendered", "good");
    }
  } else if (S.tab === "stats") {
    $("#readout").textContent = ST.report?.last_pulled ? "Updated " + ago(ST.report.last_pulled) + " ago" : "";
  } else {
    const st = d.leets.filter((l) => l.status === "staged").length;
    const mins = d.leets.reduce((a, l) => a + (l.seconds || 0), 0) / 60;
    $("#readout").innerHTML = statBox(d.leets.length, "videos") + statBox(mins.toFixed(1), "minutes") + statBox(st, "ready to post", "good");
  }
}

const statBox = (v, label, cls = "") => `<div class="stat-box ${cls}"><b>${v}</b><span>${label}</span></div>`;

// a running job as an export bar: elapsed time against how long this kind of job usually takes
const EXPECT = { scan: 600, cuts: 120, automemes: 900, find: 900, memes: 120, leet: 1500, auto: 900, batch: 300, draft: 90, upload: 180, fetch: 60, stage: 20, posted: 5 };
const VERB = { scan: "SCANNING", cuts: "CUTTING", automemes: "SCOUTING", find: "SEARCHING", memes: "EXPORTING", leet: "RENDERING", auto: "PRODUCING", batch: "EXPORTING", draft: "WRITING", upload: "UPLOADING", fetch: "FETCHING", stage: "STAGING", posted: "FILING" };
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
        ${s.details_missing ? `<span class="chip warn">details missing</span>` : ""}
        ${(s.missing_platforms || []).length && s.status !== "posted" ? `<span class="chip warn">need ${(s.missing_platforms || []).join("/")}</span>` : ""}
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

// A colon cannot occur in a project slug, even when a recording is named "Unsorted".
const UNSORTED = ":unsorted";
function selectProject(slug) {
  S.project = slug || null;
  S.merge = null;
  store.set("project", S.project || "");
  S.showAllPosted = false;
  S.q = $("#search").value = "";
}

function clipView(d) {
  const all = [...(d.projects || [])];
  const legacy = d.memes.filter((m) => !m.project);
  if (legacy.length) {
    const count = (...statuses) => legacy.filter((m) => statuses.includes(m.status)).length;
    all.push({ slug: UNSORTED, name: "Unsorted", recording: "Clips without a project", status: "active",
      moments: 0, drafts: count("new", "stale"), rendered: count("rendered"), posted: count("posted") });
  }
  const current = all.find((p) => p.slug === S.project);
  if (current) {
    const footage = d.footage.filter((f) => f.project === current.slug && matches(f.name, f.game));
    const memes = d.memes.filter((m) => (m.project || UNSORTED) === current.slug && matches(m.id, m.caption, m.clip));
    return { current, items: [...footage.map((f) => ({ ...f, _t: "f" })), ...memes.map((m) => ({ ...m, _t: "m" }))] };
  }
  const inbox = d.footage.filter((f) => !f.project && matches(f.name, f.game));
  const bySlug = new Map(all.map((p) => [p.slug, p]));
  const projectFootage = d.footage.filter((f) => f.project && matches(f.name, f.game, bySlug.get(f.project)?.name));
  const archived = all.filter((p) => p.status === "archived").length;
  const projects = all.filter((p) => (p.status === "archived") === S.archived && matches(p.name, p.recording));
  return { inbox, projectFootage, projects, bySlug, archived, active: all.length - archived };
}

function projectCard(p) {
  const f = S.data.footage.find((f) => f.project === p.slug);
  const [stage, color] = p.missing ? ["RECORDING MISSING", "warn"] : p.drafts ? ["DRAFTING", "ac"] : p.rendered && p.posted ? ["POSTING", "ok"]
    : p.rendered ? ["READY TO POST", "ok"] : p.posted ? ["DONE", "muted"]
    : f?.scanned ? ["SCANNED", "info"] : ["NOT SCANNED", "warn"];
  return `<button class="project-card" data-project="${esc(p.slug)}" style="--c:var(--${color})">
    <span class="project-stage"><b>${stage}</b>${f?.duration ? hms(f.duration) : ""}</span>
    <strong>${esc(p.name)}</strong><span class="project-file">${esc(p.recording)}</span>
    <span class="project-counts">${["moments","drafts","rendered","posted"].map((k) =>
      `<span><b>${p[k]}</b>${k.toUpperCase()}</span>`).join("")}</span>
  </button>`;
}

function footageRow(f, project) {
  return `<div class="inbox-row"><button class="inbox-open" data-open="footage" data-key="${esc(f.file)}" title="Watch recording">
      <span class="inbox-len">${f.duration ? hms(f.duration) : "–"}</span><span class="inbox-name">${esc(f.name)}</span></button>
    <div class="inbox-actions">
      <button class="btn tiny" data-reveal="${esc(f.file)}" title="Show ${esc(f.name)} in Finder">OPEN IN FINDER</button>
      ${f.project
        ? `<button class="btn tiny project-made" data-project="${esc(f.project)}" title="Open ${esc(project?.name || f.project)}">✓ PROJECT MADE</button>`
        : `<button class="btn tiny" data-project-new="${esc(f.file)}" ${liveJob(f.file) ? "disabled" : ""}>+ PROJECT</button>`}
    </div></div>`;
}

function clipsHome({ inbox, projectFootage, projects, bySlug, active, archived }) {
  return `<div class="clips-home">
    <section class="col" style="--c:var(--info)">
      <div class="col-head"><b>NEW FOOTAGE · ${inbox.length}</b></div>
      ${inbox.map((f) => footageRow(f)).join("") || '<div class="empty">No new footage</div>'}
      ${projectFootage.length ? `<div class="project-footage-head">IN PROJECTS · ${projectFootage.length}</div>
        ${projectFootage.map((f) => footageRow(f, bySlug.get(f.project))).join("")}` : ""}
    </section>
    <section class="col" style="--c:var(--ac)">
      <div class="col-head"><b>Projects</b><span class="spacer"></span>
        <button class="btn tiny" data-filter-project="active" aria-pressed="${!S.archived}">ACTIVE ${active}</button>
        <button class="btn tiny" data-filter-project="archived" aria-pressed="${S.archived}">ARCHIVED ${archived}</button>
      </div>
      <div class="project-grid">${projects.map(projectCard).join("") || `<div class="empty">${S.q ? "No matching projects" : S.archived ? "No archived projects" : "Start a project from New Footage"}</div>`}</div>
    </section></div>`;
}

function projectHeader(p) {
  const archived = p.status === "archived";
  return `<div class="project-header">
    <button class="btn primary" data-project="">← BACK TO CLIPS</button>
    ${p.slug === UNSORTED ? "Unsorted" : `<button class="project-name" title="Rename project" data-project-rename>${esc(p.name)} ✎</button>
      ${p.missing ? `<span class="chip warn" title="Put ${esc(p.recording)} in ${esc(p.folder)}">RECORDING MISSING · ${esc(p.recording)}</span>`
        : `<button class="btn" data-reveal="${esc(p.video)}" title="Show the recording in its project folder">OPEN IN FINDER</button>`}
      <button class="btn tiny" data-project-status="${archived ? "unarchive" : "archive"}">${archived ? "UNARCHIVE" : "ARCHIVE"}</button>
      <button class="btn tiny danger" data-project-delete title="Move this project folder to the Trash">DELETE</button>`}
  </div>`;
}

// Moves the whole project folder (recording, scans, memes, cuts) to the Trash; rendered videos in Review stay.
function deleteDialog(project) {
  const dialog = $("#delete-dialog");
  $("#delete-name").textContent = project.name;
  dialog.onclose = async () => {
    if (dialog.returnValue !== "delete") return;
    if (await act({ do: "project-delete", key: project.slug }) && S.project === project.slug) {
      selectProject(null);
      await poll();
    }
  };
  dialog.showModal();
}

// The macOS shell has no WKUIDelegate handler for window.prompt().
function projectDialog(file, project) {
  const dialog = $("#project-dialog");
  $("#project-title").textContent = file ? "Start a project" : "Rename project";
  $("#project-recording").textContent = file ? "This moves " + file.split("/").pop() + " into its own project folder." : project.recording;
  const name = $("#project-name");
  name.value = file ? "" : project.name;
  name.required = !file;
  name.placeholder = file ? "Optional · defaults to the recording name" : "Project name";
  $("#project-submit").textContent = file ? "START PROJECT" : "RENAME";
  dialog.onclose = async () => {
    if (dialog.returnValue !== "save") return;
    const text = name.value.trim();
    if (file) {
      if (await act({ do: "project-new", file, text })) {
        if (S.open?.key === file) closeOverlay();
        S.archived = false;
        selectProject(null);
        await poll();
      }
    } else if (text && text !== project.name) {
      await act({ do: "project-rename", key: project.slug, text });
    }
  };
  dialog.returnValue = "";
  dialog.showModal();
  name.select();
}

function footageCard(f) {
  const job = liveJob(f.file);
  const st = f.scanned ? "scanned" : "unscanned";
  return `<div class="card leet${job ? " live" : ""}" style="--c:${STATUS_C[st]}" data-open="footage" data-key="${esc(f.file)}">
    <div style="position:relative">${frame(f.thumb ? file(f.thumb) : "", f.scanned ? "NO MOMENTS" : "NOT SCANNED", f.duration ? hms(f.duration) : "", true)}
      <div class="over"><span class="slug">${esc(f.name)}</span></div></div>
    <div class="foot">
      <span class="chip">${esc(f.game)}</span>
      ${f.moments.some((m) => m.kind === "found") ? `<span class="chip">${f.moments.filter((m) => m.kind === "found").length} match${f.moments.filter((m) => m.kind === "found").length === 1 ? "" : "es"}</span>` : ""}
      ${f.scanned ? `<span class="chip ok">${f.moments.filter((m) => m.kind !== "found").length} moments</span>` : ""}
      ${f.memes ? `<span class="chip">${f.memes} memes</span>` : ""}
      <span class="status" style="--sc:${STATUS_C[st]}">${st}</span>
    </div>
    ${job ? exportBar(job) : ""}
  </div>`;
}

// Merge mode: click clip cards in play order, then MERGE writes a compilation draft (parts: a, b, c).
function mergeButtons() {
  if (!S.merge) return `<button class="btn tiny" data-merge-start title="Join clips end to end in the order you pick them">⧉ MERGE</button>`;
  const n = S.merge.length;
  return `<button class="btn tiny primary" data-merge-go ${n < 2 ? "disabled" : ""}>MERGE ${n}</button><button class="btn tiny" data-merge-cancel>Cancel</button>`;
}

function memeCard(m) {
  const job = liveJob(m.id);
  const img = m.thumb ? file(m.thumb, m.modified) : "";
  const pick = S.merge ? S.merge.indexOf(m.id) + 1 : 0;
  return `<div class="card story${m.status === "posted" ? " dim" : ""}${job ? " live" : ""}${S.merge ? " merge-pick" : ""}${pick ? " picked" : ""}" style="--c:${STATUS_C[m.status]}" data-open="meme" data-key="${esc(m.id)}">
    ${pick ? `<span class="merge-order">${pick}</span>` : ""}
    ${frame(img, m.status === "posted" ? "POSTED" : "NO SIGNAL", m.seconds ? secs(m.seconds) : "")}
    <div class="card-text">
      <span class="slug">${esc(m.id)}</span>
      ${m.caption ? `<div class="hook">“${esc(m.caption)}”</div>` : ""}
      <div class="meta">
        ${m.parts ? `<span class="chip">${m.parts.length} clips</span>` : ""}
        ${m.status === "rendered" ? `<button class="btn tiny" data-open="meme" data-key="${esc(m.id)}" data-edit-clip>Edit clip</button>` : ""}
        ${m.beats.length ? `<span class="chip">${m.beats.length} beat${m.beats.length > 1 ? "s" : ""}</span>` : ""}
        ${m.score != null ? `<span class="chip">Rubric ${m.score}</span>` : ""}
        ${m.details_missing ? `<span class="chip warn">details missing</span>` : ""}
        ${(m.missing_platforms || []).length && m.status !== "posted" ? `<span class="chip warn">need ${(m.missing_platforms || []).join("/")}</span>` : ""}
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
  if (d && S.tab === "stats") {
    if (!ST.loading && !ST.report && !ST.error) loadStats();
    return renderStats(board);
  }
  if (!d) {
    board.innerHTML = `<div class="empty" style="grid-column:1/-1">${S.err ? "can't reach the storydesk server. Is <b>storydesk serve</b> running?" : "loading…"}</div>`;
    return;
  }
  const clips = S.tab === "clips" && clipView(d);
  if (clips && !clips.current) {
    const html = clipsHome(clips);
    if (board._html !== html) board.innerHTML = board._html = html;
    return;
  }
  const cols = S.tab === "stories" ? STORY_COLS : S.tab === "clips" ? CLIP_COLS : LEET_COLS;
  const items = S.tab === "stories"
    ? d.stories.filter((s) => matches(s.key, s.hook, s.id))
    : S.tab === "clips"
      ? clips.items
      : d.leets.filter((l) => matches(l.slug, l.title, l.request));
  items.sort((a, b) => b.modified - a.modified);
  const html = (clips ? projectHeader(clips.current) : "") + cols.map((c, ci) => {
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
      <div class="col-head"><span class="idx">0${ci + 1}</span><b>${c.title}</b>${c.sub ? `<span class="sub">${c.sub}</span>` : ""}<span class="n">${total}</span>${clips && c.id === "memes" ? mergeButtons() : ""}${c.id === "rendered" && (S.tab === "stories" || (clips && clips.current.slug !== UNSORTED)) ? `<button class="btn tiny" data-post-all title="${clips ? "Mark every video in this project's Review as posted" : "Mark every video in Review as posted"}">✓ POST ALL</button>` : ""}</div>
      <div class="col-cards">${S.tab === "clips" && c.id === "rendered" ? '<button class="btn-new" data-blind-open>Blind comparison</button>' : ""}${cards}${more}</div></section>`;
  }).join("");
  if (board._html !== html) board.innerHTML = board._html = html; // unchanged polls leave the DOM alone
}

function jobHTML(j, open) {
  const cls = j.running ? "run" : j.ok ? "ok" : "fail";
  const mark = j.running ? `<span class="spinner"></span>` : j.ok ? "✓" : j.canceled ? "⊘" : "✗";
  const stop = j.running ? `<button class="btn tiny danger" data-cancel-job="${j.id}" title="Stop this job">CANCEL</button>` : "";
  return `<div class="job ${cls}" data-job="${j.id}">
    <div class="job-top">${mark} <span>${esc(j.title)}</span><span class="last">${esc(j.lines.at(-1) || "")}</span><span class="when">${ago(j.running ? j.started : j.ended)}</span>${stop}</div>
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

function openOverlay(type, key, editClip = false) {
  saveOpenMemeDraft();
  S.open = { type, key, editClip, sig: panelSig(type, key) };
  if (type === "footage") {
    S.flags = (S.data?.footage.find((x) => x.file === key)?.flags || []).map((f) => ({ ...f }));
    S.zoom = null;
  }
  S.armed = null;
  const ov = $("#overlay");
  pausePreviews();
  releasePreviewMedia(ov);
  ov.hidden = false;
  ov.innerHTML = PANELS[type](key);
  renderOverlayLive();
  const first = ov.querySelector("textarea");
  if (type === "new" && first) first.focus();
}

function pausePreviews() {
  document.querySelectorAll("video, audio").forEach((media) => media.pause());
  trendAudio?.pause();
  S.previewUntil = null;
}

function releasePreviewMedia(container) {
  for (const media of container.querySelectorAll("video, audio")) {
    media.pause();
    media.removeAttribute("src");
    media.load();
  }
}

window.addEventListener("blur", pausePreviews);
window.addEventListener("pagehide", pausePreviews);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) pausePreviews();
});

// Leaving a meme panel keeps its unsaved draft (dialogue lines, cues, edits) instead of dropping it.
function saveOpenMemeDraft() {
  const draft = $("#meme-draft");
  if (S.open?.type !== "meme" || !draft) return;
  const meme = S.data?.memes.find((m) => m.id === S.open.key);
  if (meme && meme.status !== "posted" && draft.value !== meme.draft) act({ do: "meme-save", key: S.open.key, text: draft.value });
}

function closeOverlay(discard = false) {
  if (!discard) saveOpenMemeDraft();
  pausePreviews();
  releasePreviewMedia($("#overlay"));
  S.open = null;
  S.armed = null;
  $("#overlay").hidden = true;
  $("#overlay").innerHTML = "";
}

const head = (title, status) => `<div class="panel-head">
  ${["footage", "meme"].includes(S.open?.type) ? '<button class="btn" data-close>← BACK</button>' : ""}
  <h2>${esc(title)}</h2>${status ? `<span class="status" id="ov-status" style="--sc:${STATUS_C[status]}">${status}</span>` : ""}<button class="btn x" data-close>ESC ✕</button></div>`;

function newPanel() {
  return `<div class="panel narrow">${head("NEW LEETCODE VIDEO")}
    <div class="panel-body one">
      <div class="field"><label>QUESTION</label>
        <textarea id="nq" rows="4" placeholder="853. Car Fleet, or paste the whole problem statement"></textarea>
        <span class="hint">A title with its number is enough; pasting the full statement + examples is better.</span></div>
      <div class="field"><label>NOTES · TIPS · FEATURES</label>
        <textarea id="nn" rows="5" placeholder="e.g. mention the monotonic stack trick, show what happens with duplicates, female voice"></textarea>
        <span class="hint">Every note shows up in the video. A headless agent writes, renders and checks it (10-30 min); it's staged for upload when done.</span></div>
      <div class="actions"><button class="btn primary" data-start>▶ MAKE VIDEO <kbd>⌘↵</kbd></button><button class="btn" data-close>CANCEL</button></div>
    </div></div>`;
}

function storyPanel(key) {
  const s = S.data.stories.find((x) => x.key === key);
  if (!s) return `<div class="panel narrow">${head(key)}<div class="panel-body one">gone</div></div>`;
  const media = s.video
    ? `<video class="tall" src="${file(s.video, s.modified)}" controls preload="metadata" ${s.thumb ? `poster="${file(s.thumb, s.modified)}"` : ""}></video>`
    : `<div class="empty" style="padding:60px 0">no render yet</div>`;
  const body = [s.hook && `<p class="hookp">${esc(s.hook)}</p>`, ...(s.body || []).map((p) => `<p>${esc(p)}</p>`)].filter(Boolean).join("");
  return `<div class="panel">${head(s.key, s.status)}
    <div class="panel-body">
      <div>
        <div class="block">${media}</div>
        <div class="block"><div class="sec">ACTIONS</div><div class="actions" id="ov-actions"></div></div>
        ${s.status === "rendered" || s.status === "stale" ? handPostForm(s) : ""}
        ${s.script ? `<div class="block"><div class="sec">${s.video ? "CHANGE IT · THE AGENT REWRITES, RE-RENDERS, PUTS IT BACK IN REVIEW" : "REVISE WITH THE AGENT"}</div>
          <div class="row"><textarea id="rv" rows="2" placeholder="${s.video ? "e.g. the ending drags, cut the last two paragraphs" : "e.g. punchier hook, cut the gym backstory"}"></textarea><button class="btn primary" data-revise>${s.video ? "✎ REVISE + RE-RENDER" : "✎ REVISE"}</button></div></div>` : ""}
        <div class="block" id="ov-log"></div>
      </div>
      <div>
        ${s.script ? `<div class="block"><div class="sec">CHECKS · ${esc(s.script)}</div><ul class="checks" id="ov-checks"></ul></div>` : ""}
        <div class="block"><div class="sec">${s.script ? "SCRIPT" : "STORY"}</div>
          <div class="script">${body || '<span class="t">no script yet. WRITE drafts one with the agent</span>'}</div></div>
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
        <div class="block"><div class="sec">ADD NOTES → THE AGENT REVISES THE VIDEO</div>
          <div class="row"><textarea id="ln" rows="3" placeholder="e.g. slow down the walkthrough, add the O(1) space follow-up"></textarea><button class="btn primary" data-leetnotes>✎ REVISE</button></div></div>
        ${l.error ? `<div class="block"><div class="sec">LAST RUN</div><div class="err">✗ ${esc(l.error)}</div></div>` : ""}
        ${l.caption ? `<div class="block"><div class="sec">POST CAPTION · caption.txt</div><pre class="pre">${esc(l.caption)}</pre></div>` : ""}
        <div class="block"><div class="sec">REQUEST · request.md</div><pre class="pre">${esc(l.request || "")}</pre></div>
      </div>
    </div></div>`;
}

function clipFloorLabel(footage, raw) {
  const floor = Number(raw);
  const saved = footage.moments.filter((m) => m.kind !== "found" && m.clip_score != null);
  if (!Number.isInteger(floor) || floor < 0 || floor > 100) return "use a whole number from 0 to 100";
  const kept = saved.filter((m) => m.clip_score >= floor).length;
  return `${kept} of ${saved.length} saved moments`;
}

function momentCards(moments) {
  const sorted = [...moments].sort((a, b) => {
    if (S.momentSort !== "score") return a.start - b.start;
    if (a.clip_score != null || b.clip_score != null) {
      return (b.clip_score ?? -1) - (a.clip_score ?? -1) || a.start - b.start;
    }
    return a.start - b.start;
  });
  return sorted.map((m) => `<div class="moment" data-seek="${m.start}" data-seek-end="${m.end}">
      <img src="${file(m.sheet)}" loading="lazy" alt="">
      <div class="moment-meta"><b>${hms(m.start)} - ${hms(m.end)}</b><button class="btn tiny" title="Play this moment" aria-label="Play this moment">▶</button>
        ${m.kind === "found" ? `<span class="chip">match</span>` : m.kind ? `<span class="chip bad">${esc(m.kind)}</span>` : ""}${m.clip_score != null ? `<span class="chip">Rubric ${m.clip_score}/100</span>` : ""}<button class="btn tiny" data-moment-start="${m.start}" data-moment-end="${m.end}">ADD CLIP TO EDIT</button></div>
      ${m.clip_reason ? `<p class="moment-score-reason">${esc(m.clip_reason)}</p>` : ""}
      ${m.clip_score == null && m.kind !== "found" ? '<p class="moment-score-reason">Awaiting footage review</p>' : ""}</div>`).join("");
}

function footagePanel(key) {
  const f = S.data.footage.find((x) => x.file === key);
  if (!f) return `<div class="panel narrow">${head(key)}<div class="panel-body one">gone</div></div>`;
  return `<div class="panel">${head(f.name, f.scanned ? "scanned" : "unscanned")}
    <div class="panel-body one">
      <div class="col-main">
        <div class="block player-block">
          <video id="player" class="player" src="${file(f.file)}" controls preload="metadata" playsinline></video>
          <div class="tl-bar">
            <span class="tl-zoom-label" id="tl-zoom-label">full recording</span>
            ${f.project ? `<button class="btn tiny st-launch" data-studio="${esc(f.file)}">SHORTS STUDIO</button>` : ""}
            <button class="btn tiny" id="tl-zoom-toggle" disabled>🔍 ZOOM TO FLAG</button>
          </div>
          <div class="timeline" id="timeline" title="click to jump">
            <span id="tl-moments"></span>
            <span id="tl-flags"></span><b class="playhead" id="playhead"></b></div>
          <div class="flag-controls">
            <input id="fnote" placeholder="note for the agent (optional): what happens / caption idea" maxlength="300">
            <select id="fpreset" title="color-correction preset to bake in when this flag becomes a meme">
              <option value="">no color correction</option>
              <option value="natural">natural</option>
              <option value="punchy">punchy</option>
              <option value="warm">warm</option>
              <option value="crisp">crisp</option>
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
            <button class="btn" data-ranklabel="1" title="tell the clip ranker you want moments like this">✓ KEEP <kbd>K</kbd></button>
            <button class="btn" data-ranklabel="0" title="tell the clip ranker you don't want moments like this">✕ SKIP <kbd>X</kbd></button>
            <span class="keys">space play · ←/→ 5s · ⇧ 1s · J/L 30s · , . frame</span>
          </div>
          <div id="ov-flags"></div>
        </div>
        ${f.project ? `<div class="block">
          <label class="sec" for="flag-edit-notes">MAKE A SHORT FROM YOUR FLAGS</label>
          <textarea id="flag-edit-notes" class="flag-edit-notes" rows="3" maxlength="4000" placeholder="Optional edit notes, e.g. Make F1 a 10-second timelapse, then use F2–F4 with short fades."></textarea>
          <button class="btn primary" data-flag-edit>✦ EDIT MY FLAGS</button>
        </div>` : ""}
        <div class="block"><div class="sec">ACTIONS · ${esc(f.file)} · ${hms(f.duration)}${f.cuts ? ` · ${f.cuts} raw cuts` : ""}</div>
          ${f.scanned ? `<div class="flag-controls clip-floor">
            <label for="clip-floor">Edit at score</label>
            <input id="clip-floor" type="number" min="0" max="100" step="1" value="${esc(S.clipFloor)}" aria-label="Lowest rubric score to edit">
            <span class="keys" id="clip-floor-count">${esc(clipFloorLabel(f, S.clipFloor))}</span>
          </div>` : ""}
          <div class="actions" id="ov-actions"></div></div>
        <div class="block" id="ov-log"></div>
        <div class="block">
          <div class="sec">DESCRIBE THE CLIP</div>
          <div class="flag-controls">
            <input id="findq" maxlength="400" placeholder="timelapse of how long it took to find the cocaine under the sea">
          </div>
        </div>
        ${f.moments.some((m) => m.kind === "found") ? `<div class="block"><div class="sec">MATCHES · ${esc(f.moments.find((m) => m.kind === "found").query || "")}</div><div class="moments" id="found-moments">${momentCards(f.moments.filter((m) => m.kind === "found"))}</div></div>` : (f.find_query ? `<div class="block"><div class="sec">MATCHES</div><div class="empty" style="padding:18px 0">No matching footage for “${esc(f.find_query)}”</div></div>` : "")}
        <div class="block"><div class="moments-header">
          <div class="sec">MOMENTS · ${f.moments.filter((m) => m.kind !== "found").length}${f.scanned && f.moments.some((m) => m.kind !== "found" && m.clip_score == null) ? " · Run AI: Score & Find Clips to review the candidates" : ""}</div>
          ${f.moments.some((m) => m.kind !== "found") ? `<select id="moment-sort" class="cc-select" aria-label="Sort moments">
            <option value="time"${S.momentSort === "time" ? " selected" : ""}>Chronological</option>
            <option value="score"${S.momentSort === "score" ? " selected" : ""}>Score: high to low</option>
          </select>` : ""}</div>
          ${f.scanned ? `<div class="moments" id="scored-moments">${momentCards(f.moments.filter((m) => m.kind !== "found"))}</div>` : `<div class="empty" style="padding:40px 0">scan it to find the moments worth clipping, or describe the clip above</div>`}</div>
      </div>
    </div></div>`;
}

// Sound cues use seconds relative to the output clip.
function trendingSidebar() {
  const sounds = S.data?.trending || [];
  return `<div class="block"><div class="sec">SOUND EFFECTS</div>
    ${sounds.length
      ? `<div class="trending">${sounds.map((t) => `<div class="trend-item" draggable="true" data-trend="${esc(t.file)}" title="Drag onto the sound cue timeline">
          <button class="btn tiny" data-playsound="${esc(t.file)}" title="preview">▶</button><button class="btn tiny" data-insertsound="${esc(t.file)}">+ ${esc(t.name)}</button></div>`).join("")}</div>`
      : `<div class="empty" style="padding:14px 0">Add sounds to assets/soundeffects/ to see them here</div>`}
    </div>`;
}

function reactionSidebar() {
  const images = S.data.reactions || [];
  return images.length ? `<div class="block"><div class="sec">Reaction photos</div>
    <div class="reaction-picker">${images.map((item) => `<button type="button" class="btn reaction-item" draggable="true"
      data-reaction="${esc(item.file)}" title="Drag to the timeline or click to add at the cue time">
      <img src="${file(item.file)}" alt="" draggable="false"><span>${esc(item.name)}</span>
    </button>`).join("")}</div></div>` : "";
}
let trendAudio;
function playSound(path) {
  try {
    if (trendAudio) trendAudio.pause();
    trendAudio = new Audio(file(path));
    trendAudio.play().catch(() => {});
  } catch {}
}

// --- clips player: hand flags (work/flags/<stem>.json) for the agent / cuts ---
const CC_PRESETS = ["", "natural", "punchy", "warm", "crisp", "ultra"];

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
let flagSave = Promise.resolve();
function saveFlags(immediate = false) {
  clearTimeout(flagSaveT);
  const key = S.open?.key;
  const body = JSON.stringify(S.flags.map((f) => ({ t: +f.t.toFixed(2), end: f.end == null ? null : +f.end.toFixed(2), note: f.note || "", preset: f.preset || "", size: +f.size || 0 })));
  const save = () => (flagSave = flagSave.then(() => act({ do: "flags", key, text: body })));
  if (immediate) return save();
  flagSaveT = setTimeout(save, 300);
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
    ? `<div class="sec">FLAGS · ${S.flags.length} · the agent clips these first · point = payoff here, range = exact clip</div>
       <div class="flags">${S.flags.map((f, i) => `<div class="flag${S.flagSel === i ? " sel" : ""}">
         <div class="flag-row">
           <button class="btn tiny" data-seek="${f.t}" data-seek-end="${f.end ?? ""}" data-sel="${i}">⚑ F${i + 1} · ${hms(f.t)}${f.end != null ? ` → ${hms(f.end)}` : ""}</button>
           <input class="flag-note" data-note="${i}" value="${esc(f.note || "")}" placeholder="note for the agent" maxlength="300">
           <select class="cc-select" data-presetsel="${i}" title="color-correction preset">
             ${CC_PRESETS.map((p) => `<option value="${p}"${f.preset === p ? " selected" : ""}>${p || "no cc"}</option>`).join("")}
           </select>
           <select class="cc-select" data-sizesel="${i}" title="caption font size in pixels. default uses memes.size in config.yaml">
             ${[0, 48, 64, 80, 96, 120].map((n) => `<option value="${n}"${(+f.size || 0) === n ? " selected" : ""}>${n ? n : "font"}</option>`).join("")}
           </select>
           <button class="btn tiny primary" data-makememe="${i}">ADD CLIP TO EDIT</button>
           <button class="btn tiny danger" data-unflag="${i}" title="delete flag">✕</button>
         </div>
         </div>`).join("")}</div>`
    : `<div class="empty" style="padding:14px 0">watch it and press F at anything funny: the agent and cuts will clip your flags · K / X teach the clip ranker what you want</div>`;
  renderTimeline();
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
  SFX.play("arm");
  renderFlags();
  saveFlags();
  toast(`flagged ${hms(t)}`);
}
// K / X: a keep / skip label for the clip ranker (work/rank/events.jsonl -> docs/research/feedback.py);
// the note box doubles as the reason ("npc talking, nothing happens")
function rankLabel(label) {
  const v = $("#player");
  if (!v || !S.open) return;
  const note = $("#fnote").value.trim();
  $("#fnote").value = "";
  SFX.play("click");
  act({ do: "rank-label", key: S.open.key, text: JSON.stringify({ t: +v.currentTime.toFixed(2), label, note }) })
    .then((ok) => ok && toast(`${label ? "kept" : "skipped"} ${hms(v.currentTime)} for the ranker`));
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
    if (pi != null && S.flags[pi]) (S.flags[pi].preset = e.target.value), saveFlags();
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
  else if (k === "k" || k === "K") rankLabel(1);
  else if (k === "x" || k === "X") rankLabel(0);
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

function clockSeconds(time) {
  return time.split(":").reduce((total, part) => total * 60 + Number(part), 0);
}

function memeDraftFields(draft) {
  return Object.fromEntries(draft.split(/^---\s*$/m, 1)[0]
    .split("\n").filter((line) => line.includes(":")).map((line) => {
      const colon = line.indexOf(":");
      return [line.slice(0, colon).trim().toLowerCase(), line.slice(colon + 1).split("  #")[0].trim()];
    }));
}

function setMemeHeaderField(draft, name, value) {
  const separator = draft.search(/^---[ \t]*$/m);
  const head = separator === -1 ? draft : draft.slice(0, separator);
  const body = separator === -1 ? "" : draft.slice(separator);
  const field = new RegExp(`^[ \\t]*${name}:[^\\r\\n]*`, "im");
  const line = `${name}: ${value.replace(/[\r\n]+/g, " ").trim()}`;
  return field.test(head) ? head.replace(field, () => line) + body : `${head.trimEnd()}\n${line}\n${body || "---\n"}`;
}

function removeMemeHeaderField(draft, name) {
  const separator = draft.search(/^---[ \t]*$/m);
  const head = separator === -1 ? draft : draft.slice(0, separator);
  const body = separator === -1 ? "" : draft.slice(separator);
  return head.replace(new RegExp(`^[ \\t]*${name}:[^\\r\\n]*(\\r?\\n|$)`, "gim"), "") + body;
}

// Background track (assets/sounds/, imported with `storypipe sound`): sound: + drop: in the draft header.
// drop is the output second where the track's beat drop lands; audio: music mutes the game.
function setMemeMusic(draft, name, drop, muteGame) {
  if (!name) return ["sound", "drop", "audio"].reduce(removeMemeHeaderField, draft);
  draft = setMemeHeaderField(draft, "sound", name);
  draft = setMemeHeaderField(draft, "drop", String(Math.max(0, Number(drop) || 0)));
  return muteGame ? setMemeHeaderField(draft, "audio", "music") : removeMemeHeaderField(draft, "audio");
}

// Speed ranges: `ramp:` in the draft header, in footage seconds into the clip.
function speedEditor() {
  const rates = [0.5, 0.75, 1.25, 1.5, 2, 2.5, 3, 3.5, 4];
  return `<div class="block meme-speed"><div class="sec">SPEED · slow-mo or fast-forward part of the clip</div>
    <div class="meme-speed-form">
      <label>From<input id="ramp-from" type="number" min="0" step="0.1" placeholder="0"></label>
      <button class="btn tiny" data-ramp-mark="ramp-from" title="Use the player position">◉ Playhead</button>
      <label>To<input id="ramp-to" type="number" min="0" step="0.1" placeholder="0"></label>
      <button class="btn tiny" data-ramp-mark="ramp-to" title="Use the player position">◉ Playhead</button>
      <select id="ramp-rate" class="cc-select" aria-label="Speed">
        ${rates.map((r) => `<option value="${r}"${r === 0.5 ? " selected" : ""}>${r}x${r < 1 ? " slow" : " fast"}</option>`).join("")}
      </select>
      <button class="btn" data-ramp-add>ADD SPEED</button>
    </div>
    <p class="hint">Times are seconds into the clip at normal speed. Sounds, reactions and text keep their output times. Subtitles move with the speech.</p>
    <div id="meme-ramps"></div>
  </div>`;
}

function renderMemeRamps(timing) {
  const list = $("#meme-ramps");
  if (!list) return;
  list.innerHTML = timing?.ramps.length ? timing.ramps.map((r, i) =>
    `<div class="meme-speed-row"><span class="meme-speed-badge ${r.rate < 1 ? "slow" : "fast"}">${r.rate}x</span>
      <span>clip ${r.start.toFixed(1)}–${r.end.toFixed(1)}s → plays ${hms(timing.at(r.start))}–${hms(timing.at(r.end))}</span>
      <button class="btn tiny" data-ramp-seek="${i}">Play</button><button class="btn tiny" data-ramp-remove="${i}">Remove</button></div>`).join("")
    : `<p class="hint">No speed changes. The whole clip plays at the draft's speed.</p>`;
}

function setMemeRamps(ramps) {
  const draft = $("#meme-draft");
  const previous = draft.value;
  draft.value = ramps.length ? setMemeHeaderField(draft.value, "ramp", Ramp.format(ramps)) : removeMemeHeaderField(draft.value, "ramp");
  retimeMemeDraft(draft, previous);
  renderMemeTimeline();
}

// Raw draft edits may take several keystrokes to form a valid speed.
// Convert once on commit, leaving pasted or explicitly edited cue lists alone.
let draftBeforeEdit;
document.addEventListener("focusin", ({ target }) => {
  if (target.id === "meme-draft") draftBeforeEdit = target.value;
});
document.addEventListener("change", ({ target }) => {
  if (target.id !== "meme-draft" || !draftBeforeEdit) return;
  if (retimeMemeDraft(target, draftBeforeEdit)) renderMemeTimeline();
  draftBeforeEdit = null;
});

function retimeMemeDraft(draft, previous) {
  const before = memeTiming(previous), after = memeTiming(draft.value);
  if (!before || !after || before.start !== after.start || before.length !== after.length) return false;
  if (before.rate === after.rate && Ramp.format(before.ramps) === Ramp.format(after.ramps)) return false;
  const body = text => text.split(/^---[ \t]*$/m)[1];
  if (body(previous) !== body(draft.value)) return false;
  draft.value = Ramp.retime(draft.value, before.ramps, after.ramps, before.rate, after.rate);
  const locked = $("#line-time");
  if (locked?.dataset.locked && Number.isFinite(locked.valueAsNumber)) {
    locked.value = after.at(before.seek(locked.valueAsNumber)).toFixed(2);
  }
  return true;
}

function musicPicker(draft) {
  const tracks = S.data?.music || [];
  const f = memeDraftFields(draft);
  const name = (f.sound || "").replace(/\.m4a$/, "");
  const known = tracks.some((t) => t.name === name);
  return `<div class="block"><div class="sec">BACKGROUND MUSIC</div>
    ${tracks.length || name ? `<div class="meme-caption-control">
      <select id="meme-music" class="cc-select" aria-label="Background track">
        <option value="">None</option>
        ${tracks.map((t) => `<option value="${esc(t.name)}"${t.name === name ? " selected" : ""}>${esc(t.title || t.name)} · ${esc(t.name)}</option>`).join("")}
        ${name && !known ? `<option value="${esc(name)}" selected>${esc(name)} (missing)</option>` : ""}
      </select>
      <button class="btn tiny" data-music-preview title="play the track from its beat drop">▶</button>
    </div>
    <div class="meme-caption-control"><label for="meme-music-drop">Beat drop at (seconds into the clip)</label>
      <input id="meme-music-drop" type="number" min="0" step="0.1" value="${esc(f.drop || "0")}" style="width:6em">
      <button class="btn tiny" data-music-playhead title="drop the beat where the preview player is">Use playhead</button></div>
    <label><input type="checkbox" id="meme-music-mute"${(f.audio || "").toLowerCase() === "music" ? " checked" : ""}> Mute game audio</label>`
      : `<div class="empty" style="padding:14px 0">Import a track first: storypipe sound &lt;youtube-url&gt; &lt;start&gt; &lt;end&gt; --name phonk --drop &lt;time&gt;</div>`}
  </div>`;
}

function applyMemeMusic() {
  const draft = $("#meme-draft");
  if (!draft || !$("#meme-music")) return;
  draft.value = setMemeMusic(draft.value, $("#meme-music").value, $("#meme-music-drop").value, $("#meme-music-mute").checked);
}

function insertMemeCue(kind, asset, time) {
  const draft = $("#meme-draft");
  if (!draft) return;
  const cue = Math.max(0, time).toFixed(2);
  const separator = /^---[ \t]*$/m.test(draft.value) ? "" : "\n---";
  const value = ["sfx", "reaction"].includes(kind) ? asset.split("/").pop() : asset;
  draft.value = `${draft.value.trimEnd()}${separator}\n${cue} | ${kind}: ${value}\n`;
  renderMemeTimeline();
}

// Clip timing from the draft. `at` maps a footage second into the clip to an output second; `seek` inverts it.
function memeTiming(text = $("#meme-draft").value) {
  const { start = "", end = "", speed = "1", ramp = "" } = memeDraftFields(text);
  const rate = Number(speed);
  const length = clockSeconds(end) - clockSeconds(start);
  const ramps = Ramp.parse(ramp).filter((r) => r.end <= length + 0.001);
  const at = (t) => Ramp.output(ramps, t) / rate;
  const duration = at(length);
  if (start && end && rate >= Ramp.LOW && rate <= Ramp.HIGH && Number.isFinite(duration) && duration > 0) {
    return { start: clockSeconds(start), rate, duration, length, ramps, at, seek: (out) => Ramp.footage(ramps, out * rate) };
  }
  return null;
}

function renderMemeTimeline(keepLineFocus = false) {
  const ruler = $("#meme-ruler");
  if (!ruler) return;
  if (!keepLineFocus) renderDialogueLines();
  const timing = memeTiming();
  const video = $("#meme-preview-player");
  if (timing && video && video.defaultPlaybackRate !== timing.rate) {
    video.defaultPlaybackRate = video.playbackRate = timing.rate;
  }
  $("#meme-ticks").innerHTML = timing ? [0, 0.25, 0.5, 0.75, 1]
    .map((fraction) => `<span>${hms(timing.duration * fraction)}</span>`).join("") : "";
  const cues = $("#meme-draft").value.split(/^---[ \t]*$/m)[1] || "";
  const bands = timing ? timing.ramps.map((r) => {
    const a = timing.at(r.start), b = timing.at(r.end);
    return `<span class="meme-ramp ${r.rate < 1 ? "slow" : "fast"}" title="${r.rate}x · ${hms(a)}–${hms(b)}" style="left:${100 * a / timing.duration}%;width:${100 * (b - a) / timing.duration}%"></span>`;
  }).join("") : "";
  renderMemeRamps(timing);
  $("#meme-cues").innerHTML = bands + (timing ? Array.from(cues.matchAll(/^\s*([\d:.]+)(?:-[\d:.]+)?\s*\|\s*(sfx|reaction|M|F):\s*(.+)$/gmi), ([, time, kind, name]) => {
    const t = clockSeconds(time);
    return t < timing.duration ? `<span class="meme-cue ${kind.toLowerCase()}" title="${esc(name)} · ${esc(time)}s" style="left:${100 * t / timing.duration}%"></span>` : "";
  }).join("") : "");
  updateMemePlayhead();
}

function updateMemePlayhead() {
  const marker = $("#meme-playhead");
  const video = $("#meme-preview-player");
  if (!marker || !video) return;
  const timing = memeTiming();
  const footage = timing ? video.currentTime + Number(video.dataset.start) - timing.start : 0;
  const seconds = timing ? timing.at(footage) : 0;
  if (timing) {
    // Play speed ranges at their speed so the preview matches the render.
    const rate = timing.rate * Ramp.rateAt(timing.ramps, footage);
    if (video.playbackRate !== rate) video.playbackRate = rate;
  }
  updateLineTime(seconds);
  marker.style.left = `${timing ? Math.max(0, Math.min(100, 100 * seconds / timing.duration)) : 0}%`;
}

async function loadMemePreview() {
  const video = $("#meme-preview-player");
  if (!video || video.dataset.requested) return;
  video.dataset.requested = "1";
  video.addEventListener("timeupdate", updateMemePlayhead);
  renderMemeTimeline();
  const status = $("#meme-preview-status");
  try {
    const r = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
      do: "meme-preview", key: video.dataset.clip,
      text: JSON.stringify({ t: +video.dataset.start, end: +video.dataset.end }),
    }) });
    const reply = await r.json();
    if (!r.ok) throw new Error(reply.error || r.statusText);
    if (!video.isConnected) return;
    video.src = file(reply.message);
    status.hidden = true;
  } catch (err) {
    status.textContent = err.message;
  }
}

function memePanel(id) {
  const m = S.data.memes.find((x) => x.id === id);
  if (!m) return `<div class="panel narrow">${head(id)}<div class="panel-body one">gone</div></div>`;
  const editing = m.status === "new" || m.status === "stale" || (m.status === "rendered" && S.open?.editClip);
  const studioProject = m.id.startsWith("studio-" + m.project + "-") &&
    S.data.projects.find(p => p.slug === m.project && !p.missing);
  const unjoined = m.parts && !m.clip; // a fresh merge: rendering joins the parts and fills in clip, start and end
  const media = unjoined
    ? `<div class="merge-parts"><div class="sec">MERGE · plays in this order</div><ol>${m.parts.map((p) => `<li><button class="btn tiny" data-open="meme" data-key="${esc(p)}">${esc(p)}</button></li>`).join("")}</ol>
      <p class="hint">Render joins these clips into one video. Reorder by editing the parts line in the draft. After the first render you can trim it and add effects to the joined video.</p></div>`
    : m.video && !editing
    ? `<video class="tall" src="${file(m.video, m.modified)}" controls preload="metadata" ${m.thumb ? `poster="${file(m.thumb, m.modified)}"` : ""}></video>`
    : `<video class="player" id="meme-preview-player" data-clip="${esc(m.clip)}" data-start="${clockSeconds(m.start)}" data-end="${clockSeconds(m.end)}" controls preload="metadata" playsinline></video>
      <div id="meme-preview-status" role="status">Preparing clip preview…</div>`;
  return `<div class="panel meme-panel">${head(m.id, m.status)}
    <div class="panel-body meme-panel-body">
      <div>
        <div class="block">${media}
          ${studioProject ? `<div class="st-row st-return"><button class="btn st-launch" data-studio="${esc(studioProject.video)}" data-studio-draft="${esc(m.id)}">REOPEN IN SHORTS STUDIO</button>
            <span>${editing ? "Player shows source footage. " : ""}Preview styles and reorder cuts in Studio.</span></div>` : ""}
          ${editing && !unjoined ? `<div class="meme-timeline">
            <div class="meme-timeline-heading"><span class="sec">Effects timeline</span><span>Drop sounds or photos · click to seek</span></div>
            <div id="meme-ticks"></div>
            <div id="meme-ruler" class="timeline"><div id="meme-cues"></div><b id="meme-playhead" class="playhead"></b></div>
          </div>` : ""}</div>
        <div class="block"><div class="sec">ACTIONS</div><div class="actions" id="ov-actions"></div></div>
        ${m.status === "rendered" ? handPostForm(m) : ""}
        <div class="block" id="ov-log"></div>
      </div>
      <div>
        ${m.status !== "posted" ? `<div class="block meme-save-bar"><button class="btn primary" data-save-meme>SAVE DRAFT</button>
          <span class="hint">Saves the caption, trim, speed and timed effects below.</span></div>` : ""}
        ${editing && !unjoined ? dialogueEditor() : ""}
        ${m.score != null ? `<div class="block"><div class="sec">RUBRIC ${m.score}/100</div><p class="moment-score-reason">Kept so this clip's views can be compared with the score. It is not part of the caption.</p></div>` : ""}
        ${m.status !== "posted" ? `<div class="block">
          <label class="sec" for="meme-revision-notes">AI revision notes</label>
          <textarea id="meme-revision-notes" rows="3" maxlength="4000" style="width:100%" placeholder="e.g. Start two seconds later and add son.png when she falls."></textarea>
          <button class="btn" data-revise-meme>✦ SEND TO AGENT</button>
          <label><input type="checkbox" id="reopen-editor"> then reopen in editor</label>
        </div>` : ""}
        ${m.status !== "posted" ? `
          <div class="block">
            <label class="sec" for="meme-caption">CAPTION</label>
            <textarea id="meme-caption" rows="3" maxlength="500" style="width:100%" placeholder="Write the caption shown above the clip">${esc(memeDraftFields(m.draft).caption || "")}</textarea>
            <div class="meme-caption-control"><label for="meme-caption-style">Caption style</label>
            <select id="meme-caption-style" class="cc-select">
              ${[["auto", "Default"], ["white", "White text"], ["badge", "White label"], ["tweet", "Tweet"]].map(([value, label]) =>
                `<option value="${value}"${value === (memeDraftFields(m.draft).caption_style || "auto").toLowerCase() ? " selected" : ""}>${label}</option>`).join("")}
            </select><button class="btn" data-caption-preview>Preview caption</button></div>
            <div class="meme-caption-control">
              <label for="meme-caption-seconds">Show for first (seconds)</label>
              <input id="meme-caption-seconds" type="number" min="0.01" step="any" placeholder="Full clip"
                style="width:100px" value="${esc(memeDraftFields(m.draft).caption_seconds || "")}">
            </div>
            <div id="meme-caption-preview" aria-live="polite"></div>
            <label class="sec" for="meme-mic">Recorded mic · OBS track 2</label>
            <select id="meme-mic" class="cc-select">
              ${[["off", "Off"], ["normal", "Natural voice"], ["chipmunk", "Chipmunk voice"]].map(([value, label]) =>
                `<option value="${value}"${value === (memeDraftFields(m.draft).mic || "off").toLowerCase() ? " selected" : ""}>${label}</option>`).join("")}
            </select>
            <label class="sec" for="meme-draft">DRAFT · caption, trim, layout, and timed effects</label>
            <textarea id="meme-draft" rows="12" style="width:100%">${esc(m.draft)}</textarea>
            <button class="btn" data-meme-tool="cc-preview">PREVIEW COLOR</button>
            <div id="meme-color-preview"></div>
          </div>
          ${editing ? `<div class="block">
            <label for="sound-time">Cue time (seconds into the clip)</label>
            <input id="sound-time" type="number" min="0" step="0.1" value="0">
            ${trendingSidebar()}
          </div>${unjoined ? "" : speedEditor()}${musicPicker(m.draft)}${reactionSidebar()}` : ""}` : `
          <div class="block"><div class="sec">CAPTION</div><div class="script"><p class="hookp">${esc(m.caption)}</p></div></div>
          ${m.beats.length ? `<div class="block"><div class="sec">BEATS</div><pre class="pre">${esc(m.beats.join("\n"))}</pre></div>` : ""}`}
        <div class="block"><div class="sec">CLIP</div><pre class="pre">${esc(m.clip)}\n${esc(m.start)} → ${esc(m.end)} · ${secs(m.seconds)}</pre></div>
      </div>
    </div></div>`;
}

function postButtons(action, live) {
  return [["tiktok", "TikTok"], ["youtube", "YouTube"], ["instagram", "Instagram"]].map(([platform, label]) =>
    `<button class="btn publish" data-do="${action}" data-platform="${platform}" ${live ? "disabled" : ""}>▶ Post on ${label}</button>`
  ).join("");
}

function trackingLine(item) {
  const recorded = item.recorded || [];
  const missing = item.missing_platforms || [];
  const bits = [];
  if (recorded.length) bits.push("logged " + recorded.join(", "));
  if (missing.length) bits.push("missing " + missing.join(", "));
  if (item.details_missing) bits.push("details missing");
  return bits.join(" · ");
}

const PLATFORM_LABEL = { youtube: "YouTube", tiktok: "TikTok", instagram: "Instagram" };

function handPostForm(item) {
  const d = new Date();  // datetime-local holds local time, so shift before formatting
  const now = new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const line = trackingLine(item);
  return `<div class="block hand-post">
    <div class="sec">LOG HAND POST</div>
    ${line ? `<p class="hint">${esc(line)}</p>` : `<p class="hint">Record platform, URL or remote id, public time, and who posted. Review files stay until every intended platform is logged.</p>`}
    <div class="hand-grid">
      <label>Platform
        <select id="hp-platform">
          <option value="youtube">YouTube</option>
          <option value="tiktok">TikTok</option>
          <option value="instagram">Instagram</option>
        </select>
      </label>
      <label>Public URL
        <input id="hp-url" type="url" placeholder="https://…" autocomplete="off">
      </label>
      <label>Remote id
        <input id="hp-remote" placeholder="optional if URL is set" autocomplete="off">
      </label>
      <label>Public time
        <input id="hp-at" type="datetime-local" value="${now}">
      </label>
      <label>Who posted
        <input id="hp-by" placeholder="your name" autocomplete="off">
      </label>
    </div>
    <button class="btn primary" data-hand-post>SAVE HAND POST</button>
    ${(item.recorded || []).length ? `<p class="hint">Deleted a post on the platform? Forget it here so Post uploads the video again.</p>
    <div class="actions">${item.recorded.map((platform) =>
      `<button class="btn" data-unpost="${esc(platform)}">Deleted on ${esc(PLATFORM_LABEL[platform] || platform)}</button>`).join("")}</div>` : ""}
  </div>`;
}

function armBtn(id, label, cls = "") {
  const armed = S.armed === id;
  return `<button class="btn ${cls}${armed ? " armed" : ""}" data-arm="${esc(id)}">${armed ? "● CLICK AGAIN TO CONFIRM" : label}</button>`;
}

// the parts of an open panel that change while it's open (inputs and the video are left alone)
function renderOverlayLive() {
  if (!S.open || !S.data || S.open.type === "new") return;
  const { type, key } = S.open;
  const sig = panelSig(type, key);
  const playing = $("#overlay video");
  // don't yank a playing video: rebuild on a later poll, but still refresh the actions, status and log below
  const composing = $("#line-text")?.value || $("#dialogue-preview")?.open || $("#preview-dialogue")?.dataset.busy;
  if (sig !== S.open.sig && !(playing && !playing.paused) && !composing) { // rebuild after playback or dialogue entry
    const typed = [...$("#overlay").querySelectorAll("textarea, #fnote, #findq, #clip-floor, #hp-platform, #hp-url, #hp-remote, #hp-at, #hp-by")].map((t) => [t.id, t.value, t === document.activeElement, t.defaultValue]);
    const vid = playing;
    S.open.sig = sig;
    const at = vid ? [vid.currentTime, vid.getAttribute("src")] : null;
    releasePreviewMedia($("#overlay"));
    $("#overlay").innerHTML = PANELS[type](key);
    const nv = $("#overlay video");
    if (at && nv && nv.getAttribute("src") === at[1]) nv.addEventListener("loadedmetadata", () => (nv.currentTime = at[0]), { once: true });
    for (const [id, v, focused, previous] of typed) {
      const t = document.getElementById(id);
      if (id === "meme-draft" && t && t.defaultValue !== previous && (v === previous || v === S.open.revisionInput)) continue;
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
      (s.status === "stale" || s.status === "scripted") && `<button class="btn ${s.status === "stale" ? "primary" : ""}" data-do="rerender" ${live ? "disabled" : ""} title="render the script as it is now and put it in review">↻ ${s.status === "stale" ? "RE-RENDER EDITS" : "RENDER"}</button>`,
      s.video && `<button class="btn" data-reveal="${esc(s.video)}">⌕ REVEAL</button>`,
      (s.status === "rendered" || s.status === "stale") && postButtons("upload", live),
      (s.status === "rendered" || s.status === "stale") && armBtn("posted", "✓ MARK POSTED · DETAILS MISSING", "danger"),
    ];
  } else if (type === "footage") {
    const f = S.data.footage.find((x) => x.file === key);
    if (!f) return;
    const editFlags = $("[data-flag-edit]");
    if (editFlags) editFlags.disabled = live;
    status = f.scanned ? "scanned" : "unscanned";
    if (!f.project) actions = [
      `<button class="btn primary" data-project-new="${esc(f.file)}" ${live ? "disabled" : ""}>+ START PROJECT</button>`,
      `<button class="btn" data-reveal="${esc(f.file)}">OPEN IN FINDER</button>`,
    ];
    else actions = [
      `<button class="btn primary" data-find ${live ? "disabled" : ""}>⌕ FIND THIS CLIP</button>`,
      !f.scanned && `<button class="btn" data-do="scan" ${live ? "disabled" : ""}>◎ SCAN FOR MOMENTS</button>`,
      f.flags.length > 0 && `<button class="btn primary" data-do="automemes-flags" ${live ? "disabled" : ""}>✦ AI: CLIP MY ${f.flags.length} FLAG${f.flags.length > 1 ? "S" : ""}</button>`,
      f.scanned && `<button class="btn ${f.flags.length ? "" : "primary"}" data-do="automemes" title="Draft every saved moment at or above Edit at score. 0 keeps the low scores too." ${live ? "disabled" : ""}>✦ AI: SCORE &amp; FIND CLIPS</button>`,
      f.flags.length > 0 && `<button class="btn" data-do="cuts-flags" title="raw clips land in cuts/ for Palmier Pro" ${live ? "disabled" : ""}>✂ CUT MY FLAGS</button>`,
      f.scanned && `<button class="btn" data-do="cuts" title="raw clips land in cuts/ for Palmier Pro" ${live ? "disabled" : ""}>✂ CUT RAW CLIPS</button>`,
      `<button class="btn" data-reveal="${esc(f.file)}">OPEN IN FINDER</button>`,
    ];
  } else if (type === "meme") {
    const m = S.data.memes.find((x) => x.id === key);
    if (!m) return;
    status = m.status;
    const noSource = S.data.projects?.some((p) => p.missing && p.video === m.clip);
    const revise = $("[data-revise-meme]");
    if (revise) revise.disabled = live;
    actions = [
      m.status !== "posted" && `<button class="btn ${m.status === "new" || m.status === "stale" ? "primary" : ""}" data-do="meme-render" ${noSource ? 'title="Recording missing"' : ""} ${live || noSource ? "disabled" : ""}>▶ ${m.status === "rendered" ? "RE-RENDER" : "MOVE TO REVIEW"}</button>`,
      m.status === "rendered" && postButtons("meme-upload", live),
      m.status === "rendered" && armBtn("meme-posted", "✓ MARK POSTED · DETAILS MISSING", "danger"),
      (m.status === "new" || m.status === "stale" || (m.status === "rendered" && S.open.editClip)) && `<button class="btn" data-meme-tool="meme-open-palmier" title="Rebuild Storydesk layers in Palmier Pro">PALMIER (EDITS)</button>`,
      (m.status === "new" || m.status === "stale" || (m.status === "rendered" && S.open.editClip)) && `<button class="btn" data-meme-tool="palmier">PALMIER RAW + GRADE</button>`,
      (m.status === "new" || m.status === "stale" || (m.status === "rendered" && S.open.editClip)) && `<button class="btn" data-meme-tool="meme-open-capcut" title="All edits are baked in. Music uses sound: or a random pick fixed for this draft and source.">CAPCUT (EDITED)</button>`,
      (m.status === "new" || m.status === "stale" || (m.status === "rendered" && S.open.editClip)) && `<button class="btn" data-meme-tool="open-capcut">RAW IN CAPCUT</button>`,
      `<button class="btn" data-do="meme-edit">✎ EDIT FILE</button>`,
      m.clip && !noSource && `<button class="btn" data-reveal="${esc(m.clip)}">SOURCE IN FINDER</button>`,
      m.video && `<button class="btn" data-reveal="${esc(m.video)}">RENDER IN FINDER</button>`,
      armBtn("meme-delete", "🗑 DELETE", "danger"),
    ];
  } else {
    const l = S.data.leets.find((x) => x.slug === key);
    if (!l) return;
    status = l.status;
    actions = [
      l.video && l.status !== "posted" && `<button class="btn" data-do="leet-stage" ${live ? "disabled" : ""}>⇢ ${l.status === "staged" ? "RE-STAGE" : "STAGE"}</button>`,
      l.status === "staged" && postButtons("leet-upload", live),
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
  if (type === "meme") loadMemePreview();
}

// ---------- events ----------
const SOUND_DRAG_TYPE = "text/trend-sound";
const REACTION_DRAG_TYPE = "text/meme-reaction";
document.addEventListener("dragstart", (e) => {
  const item = e.target.closest("[data-trend], [data-reaction]");
  if (!item || S.open?.type !== "meme") return;
  e.dataTransfer.setData(item.dataset.reaction ? REACTION_DRAG_TYPE : SOUND_DRAG_TYPE, item.dataset.reaction || item.dataset.trend);
  e.dataTransfer.effectAllowed = "copy";
});
document.addEventListener("dragover", (e) => {
  const timeline = e.target.closest("#meme-ruler");
  if (!timeline || !Array.from(e.dataTransfer.types).some((type) => type === SOUND_DRAG_TYPE || type === REACTION_DRAG_TYPE)) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "copy";
  timeline.classList.add("drop-ready");
});
document.addEventListener("dragleave", (e) => {
  e.target.closest("#meme-ruler")?.classList.remove("drop-ready");
});
function memeTimelineFraction(timeline, x) {
  const bounds = timeline.getBoundingClientRect();
  return Math.max(0, Math.min(1, (x - bounds.left) / bounds.width));
}
document.addEventListener("drop", (e) => {
  const timeline = e.target.closest("#meme-ruler");
  if (!timeline || S.open?.type !== "meme") return;
  e.preventDefault();
  timeline.classList.remove("drop-ready");
  const reaction = e.dataTransfer.getData(REACTION_DRAG_TYPE);
  const asset = reaction || e.dataTransfer.getData(SOUND_DRAG_TYPE);
  const library = reaction ? S.data.reactions : S.data.trending;
  if (!library?.some((item) => item.file === asset)) return;
  const timing = memeTiming();
  if (!timing) return toast("Set a valid clip range and speed before dropping an effect", true);
  const cue = Math.min(timing.duration * memeTimelineFraction(timeline, e.clientX), Math.max(0, timing.duration - 0.01));
  $("#sound-time").value = cue.toFixed(2);
  insertMemeCue(reaction ? "reaction" : "sfx", asset, cue);
});

document.addEventListener("input", (e) => {
  if (e.target.id === "clip-floor") {
    S.clipFloor = e.target.value;
    store.set("clipFloor", S.clipFloor);
    const count = $("#clip-floor-count");
    const footage = S.data?.footage?.find((x) => x.file === S.open?.key);
    if (count && footage) count.textContent = clipFloorLabel(footage, e.target.value);
    return;
  }
  if (e.target.id === "meme-caption-seconds") {
    const draft = $("#meme-draft");
    draft.value = e.target.value
      ? setMemeHeaderField(draft.value, "caption_seconds", e.target.value)
      : removeMemeHeaderField(draft.value, "caption_seconds");
    return;
  }
  if (e.target.id === "meme-caption") {
    const draft = $("#meme-draft");
    draft.value = setMemeHeaderField(draft.value, "caption", e.target.value);
    $("#meme-caption-preview").replaceChildren();
    return;
  }
  if (e.target.id === "meme-draft") {
    $("#meme-mic").value = (memeDraftFields(e.target.value).mic || "off").toLowerCase();
    const caption = $("#meme-caption");
    if (caption) caption.value = memeDraftFields(e.target.value).caption || "";
    const style = (memeDraftFields(e.target.value).caption_style || "auto").toLowerCase();
    $("#meme-caption-style").value = style;
    $("#meme-caption-seconds").value = memeDraftFields(e.target.value).caption_seconds || "";
    $("#meme-caption-preview").replaceChildren();
    if ($("#meme-music")) {
      const f = memeDraftFields(e.target.value);
      const name = (f.sound || "").replace(/\.m4a$/, "");
      if ([...$("#meme-music").options].some((o) => o.value === name)) $("#meme-music").value = name;
      $("#meme-music-drop").value = f.drop || "0";
      $("#meme-music-mute").checked = (f.audio || "").toLowerCase() === "music";
    }
    renderMemeTimeline();
  }
});
document.addEventListener("change", (e) => {
  if (["meme-music", "meme-music-drop", "meme-music-mute"].includes(e.target.id)) return applyMemeMusic();
  if (e.target.id === "meme-mic") {
    const draft = $("#meme-draft");
    draft.value = setMemeHeaderField(draft.value, "mic", e.target.value);
    return;
  }
  if (e.target.id === "meme-caption-style") {
    const draft = $("#meme-draft");
    const separator = draft.value.search(/^---[ \t]*$/m);
    const head = separator === -1 ? draft.value : draft.value.slice(0, separator);
    const body = separator === -1 ? "" : draft.value.slice(separator);
    const field = /^[ \t]*caption_style:[^\r\n]*/im;
    const line = `caption_style: ${e.target.value}`;
    draft.value = (field.test(head) ? head.replace(field, () => line) : `${head.trimEnd()}\n${line}\n`) + body;
    $("#meme-caption-preview").replaceChildren();
    return;
  }
  if (e.target.id !== "moment-sort" || S.open?.type !== "footage") return;
  const f = S.data.footage.find((x) => x.file === S.open.key);
  if (!f) return;
  S.momentSort = e.target.value;
  store.set("momentSort", S.momentSort);
  const scored = $("#scored-moments");
  if (scored) scored.innerHTML = momentCards(f.moments.filter((m) => m.kind !== "found"));
});

document.addEventListener("click", async (e) => {
  const studio = e.target.closest("[data-studio]");
  if (studio) return Studio.open(studio.dataset.studio, studio.dataset.studioDraft);
  if (e.target.closest("[data-music-preview]")) {
    const track = (S.data.music || []).find((t) => t.name === $("#meme-music").value);
    if (!track) return toast("Pick a track first", true);
    playSound(track.file);
    trendAudio.currentTime = Math.max(0, track.drop - 3);
    return;
  }
  if (e.target.closest("[data-music-playhead]")) {
    const video = $("#meme-preview-player");
    const timing = memeTiming();
    if (!video || !timing) return toast("Set start and end in the draft first", true);
    const t = timing.at(video.currentTime + Number(video.dataset.start) - timing.start);
    $("#meme-music-drop").value = Math.max(0, Math.min(timing.duration - 0.1, t)).toFixed(2);
    return applyMemeMusic();
  }
  const rampMark = e.target.closest("[data-ramp-mark]");
  if (rampMark) {
    const video = $("#meme-preview-player");
    const timing = memeTiming();
    if (!video || !timing) return toast("Set start and end in the draft first", true);
    const t = video.currentTime + Number(video.dataset.start) - timing.start;
    $("#" + rampMark.dataset.rampMark).value = Math.max(0, Math.min(timing.length, t)).toFixed(1);
    return;
  }
  if (e.target.closest("[data-ramp-add]")) {
    const timing = memeTiming();
    if (!timing) return toast("Set start and end in the draft first", true);
    const from = Number($("#ramp-from").value), to = Math.min(Number($("#ramp-to").value), timing.length);
    try {
      setMemeRamps(Ramp.add(timing.ramps, from, to, Number($("#ramp-rate").value)));
    } catch (err) {
      return toast(err.message, true);
    }
    return toast("Speed added. Save the draft and render to apply it.");
  }
  const rampRemove = e.target.closest("[data-ramp-remove]");
  if (rampRemove) {
    const timing = memeTiming();
    return timing && setMemeRamps(timing.ramps.filter((_, i) => i !== Number(rampRemove.dataset.rampRemove)));
  }
  const rampSeek = e.target.closest("[data-ramp-seek]");
  if (rampSeek) {
    const timing = memeTiming(), video = $("#meme-preview-player");
    const r = timing?.ramps[Number(rampSeek.dataset.rampSeek)];
    if (!r || !video?.readyState) return;
    video.currentTime = Math.max(0, timing.start - Number(video.dataset.start) + r.start - 1);
    return void video.play();
  }
  const play = e.target.closest("[data-playsound]");
  if (play) return playSound(play.dataset.playsound);
  const flagEdit = e.target.closest("[data-flag-edit]");
  if (flagEdit && S.open?.type === "footage") {
    if (!S.flags.length) return toast("Flag at least one moment first", true);
    const key = S.open.key;
    const notes = $("#flag-edit-notes").value.trim();
    flagEdit.disabled = true;
    if (!await saveFlags(true) || !await act({ do: "flag-edit", key, notes })) flagEdit.disabled = false;
    return;
  }
  const find = e.target.closest("[data-find]");
  if (find) {
    if (find.disabled) return;
    const q = $("#findq")?.value.trim() || "";
    if (!q) return $("#findq")?.focus();
    return void act({ do: "find-clips", key: S.open.key, text: q });
  }
  const moment = e.target.closest("[data-moment-start]");
  if (moment) return void act({ do: "meme-make", key: S.open.key, text: JSON.stringify({
    t: +moment.dataset.momentStart, end: +moment.dataset.momentEnd,
  }) });
  const seek = e.target.closest("[data-seek]");
  if (seek && $("#player")) {
    const v = $("#player");
    const start = +seek.dataset.seek;
    v.currentTime = start;
    // preview just this moment/flag instead of playing on into the rest of the recording
    S.previewUntil = seek.dataset.seekEnd ? +seek.dataset.seekEnd : start + 6;
    v.play().catch((err) => {
      if (err.name !== "AbortError") toast("Could not play the recording", true);
    });
    if (seek.dataset.sel != null) (S.flagSel = +seek.dataset.sel), renderFlags();
    v.scrollIntoView({ block: seek.classList.contains("moment") ? "start" : "nearest", behavior: "smooth" });
    return;
  }
  const sound = e.target.closest("[data-insertsound]");
  if (sound) return insertMemeCue("sfx", sound.dataset.insertsound, +$("#sound-time").value || 0);
  const reaction = e.target.closest("[data-reaction]");
  if (reaction) return insertMemeCue("reaction", reaction.dataset.reaction, +$("#sound-time").value || 0);
  const ruler = e.target.closest("#meme-ruler");
  if (ruler) {
    const timing = memeTiming();
    const video = $("#meme-preview-player");
    if (timing && video?.readyState) {
      const cue = timing.duration * memeTimelineFraction(ruler, e.clientX);
      video.currentTime = Math.max(0, Math.min(video.duration, timing.start - Number(video.dataset.start) + timing.seek(cue)));
      $("#sound-time").value = cue.toFixed(2);
    }
    return;
  }
  const previewCaption = e.target.closest("[data-caption-preview]");
  if (previewCaption) {
    const draft = $("#meme-draft");
    const text = draft.value;
    const preview = $("#meme-caption-preview");
    previewCaption.disabled = true;
    preview.textContent = "Preparing caption preview…";
    try {
      const response = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ do: "meme-caption-preview", key: S.open.key, text }) });
      const result = await response.json();
      if (draft.value !== text || !preview.isConnected) return;
      if (!response.ok) throw new Error(result.error || response.statusText);
      const image = document.createElement("img");
      image.alt = "Caption preview over the first frame of your clip";
      image.src = `data:image/jpeg;base64,${result.message}`;
      preview.replaceChildren(image);
    } catch (error) {
      if (draft.value === text) preview.textContent = error.message;
    } finally {
      previewCaption.disabled = false;
    }
    return;
  }
  if (e.target.closest("[data-save-meme]")) {
    return void act({ do: "meme-save", key: S.open.key, text: $("#meme-draft").value });
  }
  const revise = e.target.closest("[data-revise-meme]");
  if (revise) {
    const notes = $("#meme-revision-notes");
    if (!notes.value.trim()) return notes.focus();
    const open = S.open;
    const meme = S.data.memes.find((m) => m.id === open.key);
    const draft = $("#meme-draft")?.value ?? meme.draft;
    open.revisionInput = draft;
    revise.disabled = true;
    if (!await act({ do: "meme-revise", key: open.key, text: draft, notes: notes.value, reopen: $("#reopen-editor").checked })) revise.disabled = false;
    return;
  }
  const external = e.target.closest("[data-meme-tool]");
  if (external) {
    const m = S.data.memes.find((x) => x.id === S.open?.key);
    if (!m) return;
    const values = memeDraftFields($("#meme-draft").value);
    if (external.dataset.memeTool.startsWith("meme-open-")) {
      return void act({ do: external.dataset.memeTool, key: m.id, text: JSON.stringify({ draft: $("#meme-draft").value }) });
    }
    const params = { do: external.dataset.memeTool, key: values.clip || m.clip, text: JSON.stringify({
      t: clockSeconds(values.start || m.start), end: clockSeconds(values.end || m.end), preset: values.cc || "",
    }) };
    if (params.do !== "cc-preview") return void act(params);
    const preview = $("#meme-color-preview");
    if (!values.cc) return toast("Set cc: natural, punchy, warm, crisp, or ultra in the draft first", true);
    preview.textContent = "Preparing color preview…";
    try {
      const response = await fetch("/api/act", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || response.statusText);
      const clips = JSON.parse(result.message);
      if (!preview.isConnected) return;
      releasePreviewMedia(preview);
      preview.innerHTML = ["original", "corrected"].map((kind) =>
        `<div class="cc-label">${kind}</div><video class="player" src="${file(clips[kind])}" controls preload="metadata"></video>`
      ).join("");
    } catch (error) {
      preview.textContent = error.message;
    }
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
  if (e.target.closest("[data-flag]")) return addFlag();
  if (e.target.closest("[data-flagend]")) return setFlagEnd();
  const rl = e.target.closest("[data-ranklabel]");
  if (rl) return rankLabel(+rl.dataset.ranklabel);
  const unflag = e.target.closest("[data-unflag]");
  if (unflag) {
    S.flags.splice(+unflag.dataset.unflag, 1);
    S.flagSel = null;
    SFX.play("close");
    renderFlags();
    return saveFlags();
  }
  if (YT.open && !e.target.closest("#yt-pop, #yt-toggle")) ytToggle(false);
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
  if (t.id === "yt-toggle") return ytToggle();
  if (t.dataset.ytcheck !== undefined) return ytCheck(t.dataset.ytcheck);
  if (t.dataset.ytlogin) {
    if (await act({ do: "youtube-login", text: t.dataset.ytlogin })) setTimeout(renderYT, 400);
    return;
  }
  if (t.id === "llm-toggle") {
    const order = ["claude", "codex", "openrouter"];
    const cur = (S.data?.llm || "").split(":")[0] || "claude";
    const next = order[(order.indexOf(cur) + 1) % order.length];
    const said = { claude: "agents back on Claude", codex: "agents now run on Codex", openrouter: "agents now run on OpenRouter (per-token backup)" };
    if (await act({ do: "llm", text: next })) toast(said[next]);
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
  if (t.dataset.cancelJob) {
    await act({ do: "cancel", text: t.dataset.cancelJob });
    return;
  }
  if (t.classList.contains("job-top")) {
    const id = +t.closest("[data-job]").dataset.job;
    S.jobOpen.has(id) ? S.jobOpen.delete(id) : S.jobOpen.add(id);
    return renderDock();
  }
  if (t.dataset.tab) {
    if (S.tab !== "stats" && t.dataset.tab === "stats") loadStats();
    S.tab = t.dataset.tab;
    store.set("tab", S.tab);
    return render();
  }
  if (t.hasAttribute("data-project")) {
    selectProject(t.dataset.project);
    return render();
  }
  if (t.dataset.filterProject) {
    S.archived = t.dataset.filterProject === "archived";
    return render();
  }
  if (t.id === "project-cancel") return $("#project-dialog").close();
  if (t.id === "delete-cancel") return $("#delete-dialog").close();
  if (t.hasAttribute("data-project-delete")) return deleteDialog(clipView(S.data).current);
  if (t.dataset.projectNew) return projectDialog(t.dataset.projectNew);
  if (t.hasAttribute("data-project-rename")) return projectDialog(null, clipView(S.data).current);
  if (t.dataset.projectStatus) {
    const key = S.project;
    if (await act({ do: "project-" + t.dataset.projectStatus, key }) && S.project === key) {
      selectProject(null);
      await poll();
    }
    return;
  }
  if (t.dataset.statsSort) {
    ST.reverse = ST.sort === t.dataset.statsSort ? !ST.reverse : t.dataset.statsSort !== "name";
    ST.sort = t.dataset.statsSort;
    return renderBoard();
  }
  if (t.dataset.statsCurve) {
    ST.curve = ST.curve === t.dataset.statsCurve ? null : t.dataset.statsCurve;
    return renderBoard();
  }
  if (t.hasAttribute("data-merge-start")) return S.merge = [], renderBoard();
  if (t.hasAttribute("data-merge-cancel")) return S.merge = null, renderBoard();
  if (t.hasAttribute("data-merge-go")) {
    if (await act({ do: "meme-merge", key: S.merge[0], text: JSON.stringify(S.merge) })) S.merge = null;
    return renderBoard();
  }
  if (S.merge && t.dataset.open === "meme") {
    const m = S.data.memes.find((x) => x.id === t.dataset.key);
    if (m?.parts) return toast("That clip is already a merge", true);
    const i = S.merge.indexOf(t.dataset.key);
    i < 0 ? S.merge.push(t.dataset.key) : S.merge.splice(i, 1);
    return renderBoard();
  }
  if (t.dataset.open) return openOverlay(t.dataset.open, t.dataset.key, t.hasAttribute("data-edit-clip"));
  if (t.hasAttribute("data-new")) return openOverlay("new");
  if (t.hasAttribute("data-close")) return closeOverlay();
  if (t.hasAttribute("data-showall")) {
    S.showAllPosted = true;
    return renderBoard();
  }
  if (t.dataset.renderProject) return act({ do: "memes", key: t.dataset.renderProject });
  if (t.hasAttribute("data-post-all") && S.tab === "clips" && S.project) {
    const view = clipView(S.data);
    const count = view.items.filter((x) => x._t === "m" && x.status === "rendered").length;
    if (!count) return toast("No videos in review");
    if (!window.confirm(`Mark all ${count} videos in ${view.current.name}'s review as posted and remove their review files?`)) return;
    return void act({ do: "posted-all", key: S.project });
  }
  if (t.hasAttribute("data-post-all")) {
    const count = (S.data.stories || []).filter((x) => ["rendered", "stale"].includes(x.status)).length +
      (S.data.memes || []).filter((x) => x.status === "rendered").length;
    if (!count) return toast("No videos in review");
    if (!window.confirm(`Flag all ${count} videos in review as posted with details missing? Review files stay until every intended platform is logged.`)) return;
    return void act({ do: "posted-all" });
  }
  if (t.dataset.reveal) return act({ do: "reveal", key: t.dataset.reveal });
  if (t.id === "accent-toggle" || t.id === "theme-toggle") return toggleSkin(t.id);

  const key = S.open?.key || "";
  if (t.dataset.do === "meme-render" && $("#meme-draft")) {
    const draft = $("#meme-draft");
    const saved = S.data.memes.find((m) => m.id === key)?.draft;
    if (draft.value !== saved && !await act({ do: "meme-save", key, text: draft.value })) return;
  }
  if (t.dataset.platform) return act({ do: t.dataset.do, key, platform: t.dataset.platform });
  if (t.dataset.unpost) {
    const platform = t.dataset.unpost;
    if (!window.confirm(`Forget the ${PLATFORM_LABEL[platform] || platform} post for ${key}? Only do this after deleting it there. Post will upload it again.`)) return;
    return act({ do: S.open?.type === "meme" ? "meme-unpost" : "unpost", key, platform });
  }
  if (t.hasAttribute("data-hand-post")) {
    const platform = $("#hp-platform")?.value;
    const url = $("#hp-url")?.value.trim();
    const remote = $("#hp-remote")?.value.trim();
    const atLocal = $("#hp-at")?.value;
    const by = $("#hp-by")?.value.trim();
    if (!platform) return toast("Pick a platform", true);
    if (!url && !remote) return toast("Enter a public URL or remote id", true);
    const at = atLocal ? new Date(atLocal).toISOString() : "";
    const meme = S.open?.type === "meme";
    return act({ do: meme ? "meme-hand-post" : "hand-post", key, platform, url, remote_id: remote, at, by });
  }
  if (t.dataset.do === "automemes") {
    const raw = $("#clip-floor")?.value ?? S.clipFloor;
    const minScore = Number(raw);
    if (!Number.isInteger(minScore) || minScore < 0 || minScore > 100) return toast("Score floor must be a whole number from 0 to 100", true);
    return act({ do: "automemes", key, min_score: minScore });
  }
  if (t.dataset.do) return act({ do: t.dataset.do, key });
  if (t.dataset.arm) {
    if (S.armed !== t.dataset.arm) {
      S.armed = t.dataset.arm;
      return renderOverlayLive();
    }
    S.armed = null;
    const ok = await act({ do: t.dataset.arm, key });
    if (ok && t.dataset.arm === "meme-delete") {
      closeOverlay(true);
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
  if ($("#studio-dialog").open || $("#blind-dialog").open || $("#project-dialog").open || $("#dialogue-preview")?.open) return;
  const typing = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName);
  if (e.key === "Escape") {
    if (YT.open) return ytToggle(false);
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
  if (e.key === "Enter" && document.activeElement?.id === "findq") {
    e.preventDefault();
    return $("[data-find]")?.click();
  }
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
  if (S.tab === "clips") renderBar();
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
let hoverEl = null, hoverX, hoverY;
document.addEventListener("mousemove", (e) => {
  // WebKit can resend mouse events after a board refresh under a still cursor.
  const moved = e.clientX !== hoverX || e.clientY !== hoverY;
  hoverX = e.clientX;
  hoverY = e.clientY;
  const el = e.target.closest(".card, .btn, .btn-new, .tabs button");
  if (moved && el && el !== hoverEl && !el.disabled) SFX.play("hover");
  hoverEl = el;
});
