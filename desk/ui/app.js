// Storydesk's board: polls /api/board, posts actions to /api/act. No build step, no framework.
// This file holds the state, the side menu, buttons and shortcuts; each screen has its own file:
// clips.js (home, recordings, Moments), edit.js, post.js (Post, Posted), library.js (Stories, LeetCode),
// stats.js, manage.js (Activity, Settings). Every button names its action in data-a, handled in ON.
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
  tab: "clips", // clips | stories | leet | stats | activity | settings
  nav: true, // the side menu: open at startup, then behind the Menu button
  menu: null, // which drop-down is open
  q: "",
  project: null,
  step: "moments", // clips: moments | edit | post | posted. Stories and LeetCode keep theirs in steps
  steps: {},
  inbox: false, // the New recordings list
  rec: null, // a recording being watched before it has a project
  picked: {}, // what's selected on each screen
  archived: false,
  missing: store.get("showMissing", "0") === "1",
  sort: store.get("momentSort", "score"),
  floor: store.get("clipFloor", "45"),
  gone: new Map(), // deleted a moment ago, still undoable: id -> send the delete now
};

const SCREENS = {}; // tab -> function returning the screen's HTML
const ON = {}; // data-a -> handler(element, event)
const IN = {}; // data-in -> handler(element, event) for typing and choosing
const AFTER = []; // run after each render: things HTML can't say, like a video's speed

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
    for (const j of d.jobs) j.lines ||= [];
    if (S.data) jobsEnded(d);
    if (!S.sfxLoaded) {
      S.sfxLoaded = true;
      SFX.load();
    }
    S.data = d;
    S.err = null;
  } catch (e) {
    S.err = e;
  }
  render();
}

// a job that was running last poll and isn't now
function jobsEnded(d) {
  const was = new Set(S.data.jobs.filter((j) => j.running).map((j) => j.id));
  const known = new Set(S.data.jobs.map((j) => j.id));
  const ended = d.jobs.filter((j) => !j.running && (was.has(j.id) || !known.has(j.id))); // a quick one can start and end between polls
  for (const j of ended) {
    if (j.kind === "youtube-login") ytCheck(j.key.replace(/^youtube-/, ""));
    if (j.ok) learnTime(j);
    if (j.ok && EDITORS.includes(j.kind) && j.lines.length) toast(sentence(j.lines.at(-1))); // what to do in the other app
  }
  if (ended.some((j) => ["stats-pull", "upload", "posted"].includes(j.kind)) && ST.report) loadStats();
  const failed = ended.find((j) => !j.ok && !j.canceled && !["stats-pull", "studio"].includes(j.kind)); // the Studio says so itself
  if (failed) toast(`Didn't work: ${jobName({ ...failed, running: true }).replace(/^./, (c) => c.toLowerCase())}`, { bad: true });
  if (ended.some((j) => !j.ok)) SFX.play("fail");
  else if (ended.some((j) => !["posted", "stage"].includes(j.kind))) SFX.play("done");
}

async function post(body) {
  const r = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j.message || "";
}

// Runs an action and says what happened. Returns false when it was refused.
async function act(body, say) {
  try {
    const message = await post(body);
    if (say ?? message) toast(say ?? sentence(message));
    setTimeout(poll, 250);
    return true;
  } catch (e) {
    SFX.play("fail");
    toast(sentence(e.message || String(e)), { bad: true });
    return false;
  }
}

const sentence = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);

// ---------- messages ----------
let toastT;
function toast(text, { bad = false, undo = null } = {}) {
  const t = $("#toast");
  t.className = "toast show" + (bad ? " bad" : "");
  t.innerHTML = `<span>${esc(text)}</span>${undo ? '<button class="btn" type="button">Undo</button>' : ""}`;
  if (undo) $("button", t).onclick = () => {
    hideToast();
    undo();
  };
  clearTimeout(toastT);
  toastT = setTimeout(hideToast, undo || bad ? 8000 : 4000);
}
const hideToast = () => $("#toast").classList.remove("show");

// Deleting waits as long as Undo shows, so Undo only has to call it off.
function deleteSoon(id, name, send) {
  const now = () => {
    if (!S.gone.has(id)) return;
    clearTimeout(timer);
    S.gone.delete(id);
    return send().then(poll);
  };
  const timer = setTimeout(now, 8000);
  S.gone.set(id, now);
  toast(`Deleted ${name}`, { undo: () => {
    clearTimeout(timer);
    S.gone.delete(id);
    render();
  } });
  render();
}
window.addEventListener("pagehide", () => S.gone.forEach((now) => now()));

// A question with two buttons. Resolves to false, or true / the typed text.
function ask({ title, text = "", ok, danger = false, field = null }) {
  const d = $("#ask");
  $("#ask-title").textContent = title;
  $("#ask-text").textContent = text;
  $("#ask-text").hidden = !text;
  $("#ask-field").hidden = !field;
  const input = $("#ask-input");
  input.value = field?.value || "";
  input.placeholder = field?.placeholder || "";
  input.required = !!field?.required;
  $("#ask-label").textContent = field?.label || "";
  $("#ask-ok").textContent = ok;
  $("#ask-ok").className = "btn " + (danger ? "danger" : "primary");
  d.returnValue = "";
  d.showModal();
  if (field) input.select();
  return new Promise((done) => (d.onclose = () => done(d.returnValue === "ok" && (field ? input.value.trim() || true : true))));
}
$("#ask-cancel").onclick = () => $("#ask").close();

function show(html) {
  pauseMedia();
  $("#show-body").innerHTML = html;
  $("#show").showModal();
}
$("#show-close").onclick = () => $("#show").close();
$("#show").onclose = () => [...$("#show-body").childNodes].forEach(dropNode);

// ---------- words and numbers ----------
function ago(when) {
  const s = Math.max(0, (Date.now() - (typeof when === "number" ? when / 1e6 : Date.parse(when))) / 1000);
  if (!Number.isFinite(s)) return "";
  const say = (n, unit) => `${n} ${unit}${n === 1 ? "" : "s"} ago`;
  return s < 60 ? "just now" : s < 3600 ? say(Math.floor(s / 60), "minute") : s < 86400 ? say(Math.floor(s / 3600), "hour") : say(Math.floor(s / 86400), "day");
}
const count = (n, one, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const hms = (n) => {
  n = Math.round(n || 0);
  const p = (v) => String(v).padStart(2, "0");
  return n >= 3600 ? `${Math.floor(n / 3600)}:${p(Math.floor(n / 60) % 60)}:${p(n % 60)}` : `${Math.floor(n / 60)}:${p(n % 60)}`;
};
const long = (n) => (n >= 3600 ? `${Math.floor(n / 3600)} hr ${Math.round((n % 3600) / 60)} min` : n >= 60 ? `${Math.round(n / 60)} min` : `${Math.round(n)} sec`);
const views = (n) => (n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "K" : n >= 1e3 ? (n / 1e3).toFixed(1).replace(".0", "") + "K" : String(n));
const matches = (...parts) => !S.q || parts.join(" ").toLowerCase().includes(S.q);

// a project file's URL; the app's token goes in the query too, since <video> loads may not send cookies
function url(route, p, params = {}) {
  const q = new URLSearchParams();
  if (window.STORYDESK_TOKEN) q.set("t", window.STORYDESK_TOKEN);
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v);
  return `/${route}/` + p.split("/").map(encodeURIComponent).join("/") + (q.size ? "?" + q : "");
}
const file = (p, v) => url("file", p, { v });
const thumb = (p, at, cc) => url("thumb", p, { at: Math.max(0, at || 0).toFixed(1), cc });

// ---------- jobs ----------
const jobsFor = (key) => (S.data?.jobs || []).filter((j) => j.key === key);
const liveJob = (key) => jobsFor(key).find((j) => j.running);
const busy = (...kinds) => (S.data?.jobs || []).some((j) => j.running && kinds.includes(j.kind));

// How long each kind of job usually takes, in seconds. Replaced by what it really took on this computer.
const EXPECT = { scan: 600, cuts: 120, automemes: 900, find: 900, "flag-edit": 600, memes: 120, "meme-revise": 120, leet: 1500, auto: 900, batch: 300, draft: 90,
  upload: 180, fetch: 60, stage: 20, posted: 5, palmier: 180, "stats-pull": 60, "meme-open-capcut": 120, "meme-open-palmier": 120 };
const jobTime = (() => { try { return JSON.parse(store.get("jobTime", "{}")) || {}; } catch { return {}; } })();
const elapsed = (j) => Math.max(0, (Date.now() - Date.parse(j.started)) / 1000);
function learnTime(j) {
  const took = (Date.parse(j.ended) - Date.parse(j.started)) / 1000;
  if (!(took > 1)) return;
  jobTime[j.kind] = Math.round(jobTime[j.kind] ? (jobTime[j.kind] + took) / 2 : took);
  store.set("jobTime", JSON.stringify(jobTime));
}
const expect = (j) => jobTime[j.kind] || EXPECT[j.kind] || 120;
const percent = (j) => Math.min(95, Math.round((elapsed(j) / expect(j)) * 100));
function left(j) {
  const s = expect(j) - elapsed(j);
  return s > 90 ? `About ${Math.round(s / 60)} minutes left` : s > 45 ? "About 1 minute left" : s > 0 ? "Less than a minute left" : "Taking a little longer than usual";
}
const bar = (j) => `<span class="bar" role="progressbar" aria-valuenow="${percent(j)}" aria-valuemin="0" aria-valuemax="100"><i style="width:${percent(j)}%"></i></span>`;

// What went wrong, in words someone can act on, and the button that fixes it.
function trouble(job) {
  const lines = job.lines.filter((l) => l.trim());
  const said = [...lines].reverse().find((l) => /failed|error|refus|missing|cannot|can't|not found|sign in|log in|:/i.test(l)) || lines.at(-1) || "It stopped without saying why.";
  const text = lines.slice(-12).join(" ");
  if (/youtube/i.test(text) && /invalid_grant|expired|revoked|no saved login|sign in again/i.test(text)) {
    return { why: "YouTube signed you out.", fix: `<button class="btn primary" type="button" data-a="ytLogin" data-v="${ytAccount(job.key)}">Sign in again</button>` };
  }
  if (/tiktok-auth/i.test(text)) return { why: "TikTok signed you out.", fix: btn("How to sign in", "signInHelp", { v: "tiktok" }) };
  if (/IG_USER_ID|IG_ACCESS_TOKEN|access token/i.test(text) && /instagram/i.test(text)) return { why: "Instagram's login stopped working.", fix: go("settings", "Open Settings") };
  if (/recording missing/i.test(text)) return { why: "The recording isn't on this Mac.", fix: "" };
  if (/rate.?limit|usage limit|quota/i.test(text)) return { why: "The AI helper has reached its limit for now.", fix: go("settings", "Switch AI helper") };
  return { why: sentence(said.replace(/^FAIL(ED)?\s*(\S+ -> \w+:\s*)?/, "").trim().slice(0, 220)), fix: "" };
}
const go = (tab, label) => `<button class="btn" type="button" data-a="tab" data-v="${tab}">${label}</button>`;

// ---------- shared pieces ----------
const ICONS = {
  menu: '<path d="M2 4h14M2 9h14M2 14h14"/>', close: '<path d="M4 4l10 10M14 4L4 14"/>', down: '<path d="M4 7l5 5 5-5"/>', check: '<path d="M3 9.5l4 4 8-9"/>',
  clips: '<rect x="2" y="3.5" width="14" height="11" rx="2"/><path d="M7.5 6.8v4.4l3.6-2.2z"/>', stories: '<path d="M3 3h12v9H8l-4 3v-3H3z"/>', leet: '<path d="M6 5L2 9l4 4M12 5l4 4-4 4"/>',
  dots: '<path d="M4 9h.01M9 9h.01M14 9h.01"/>', stats: '<path d="M3 15V9M9 15V3M15 15V6"/>', activity: '<path d="M2 9h3l2.5-6 3.5 12L13.5 9H16"/>', settings: '<path d="M2 5h6M12 5h4M2 13h2M8 13h8"/><circle cx="10" cy="5" r="2"/><circle cx="6" cy="13" r="2"/>',
};
const icon = (name, size = 18) => `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;

const DOTS = `<span role="img" aria-label="More">${icon("dots")}</span>`;
const menuButton = () => {
  if (S.nav) return "";
  const n = (S.data?.jobs || []).filter((j) => j.running).length;
  return `<button class="btn menu-btn" type="button" data-a="nav" aria-label="Menu${n ? `, ${n} running` : ""}">${icon("menu")}Menu${n ? `<span class="spin" title="${n} running"></span>` : ""}</button>`;
};
const title = (text, right = "") => `<header class="head"><div class="row">${menuButton()}<h1>${esc(text)}</h1></div><div class="row">${right}</div></header>`;

const btn = (label, a, { cls = "", v = "", off = false, tip = "" } = {}) =>
  `<button class="btn ${cls}" type="button" data-a="${a}"${v !== "" ? ` data-v="${esc(v)}"` : ""}${tip ? ` title="${esc(tip)}"` : ""}${off ? " disabled" : ""}>${label}</button>`;

// items: [label, action, value, options] (falsy ones are skipped)
function more(id, items, label = "More", left = false) {
  const open = S.menu === id;
  return `<div class="menu"><button class="btn" type="button" data-a="menu" data-v="${id}" aria-expanded="${open}">${label}</button>
    ${open ? `<div class="menu-list${left ? " left" : ""}">${items.filter(Boolean).map(([text, a, v = "", o = {}]) =>
      `<button type="button" data-a="${a}" data-v="${esc(v)}"${o.off ? " disabled" : ""}${o.danger ? ' class="danger"' : ""}>${text}</button>`).join("")}</div>` : ""}</div>`;
}

const empty = (head, text, button = "") => `<div class="empty"><h2>${head}</h2><p>${text}</p>${button}</div>`;

// A row of choices where one is on.
const choices = (label, a, options, current) => `<div class="field" role="group" aria-label="${label}"><span class="label">${label}</span><div class="seg">${options.map(([v, text]) =>
  `<button type="button" data-a="${a}" data-v="${esc(v)}" aria-pressed="${String(v) === String(current)}">${text}</button>`).join("")}</div></div>`;

const select = (id, options, current, attrs = "") => `<select id="${id}" ${attrs}>${options.map(([v, text]) =>
  `<option value="${esc(v)}"${String(v) === String(current) ? " selected" : ""}>${esc(text)}</option>`).join("")}</select>`;

const listItem = ({ k, a, v, on, img, tall = false, name, sub, mark = "" }) => `<li data-k="${esc(k)}"><button class="item${tall ? " tall" : ""}" type="button" data-a="${a}" data-v="${esc(v)}" aria-pressed="${on}">
  ${mark ? `<b class="order">${mark}</b>` : ""}${img === undefined ? "" : picture(img)}<span class="item-text"><span class="item-name">${esc(name)}</span><span class="sub">${sub}</span></span></button></li>`;
const picture = (src, words = "") => (src ? `<span class="pic"><img src="${esc(src)}" alt="" loading="lazy"></span>` : `<span class="pic blank">${esc(words)}</span>`);

const steps = (list, current, a) => `<nav class="steps" aria-label="Steps">${list.map(([id, name, n], i) =>
  `<button type="button" data-a="${a}" data-v="${id}" aria-current="${id === current ? "step" : "false"}"><span>${i + 1}. ${name}</span>${n ? `<span class="n">${n}</span>` : ""}</button>`).join("")}</nav>`;
// a screen with steps keeps its name, the steps and its actions in one row
const stepTitle = (text, list, current, right = "") => `<header class="head project"><div class="row">${menuButton()}<h1 class="small">${esc(text)}</h1></div>${steps(list, current, "step")}${right}</header>`;

const log = (job) => `<pre class="log">${esc(job.lines.join("\n")) || "Nothing yet"}</pre>`;

const PLAY = '<svg aria-hidden="true" width="20" height="20" viewBox="0 0 20 20" fill="currentColor"><path d="M5 2.5v15l12.5-7.5z"/></svg>';
const PAUSE = '<svg aria-hidden="true" width="20" height="20" viewBox="0 0 20 20" fill="currentColor"><path d="M4 3h4v14H4zM12 3h4v14h-4z"/></svg>';
const playButton = () => `<button class="play" type="button" data-a="play" aria-label="${S.playing ? "Pause" : "Play"}">${S.playing ? PAUSE : PLAY}</button>`;

// ---------- render ----------
const NAV = [["clips", "Clips"], ["stories", "Stories"], ["leet", "LeetCode"], ["stats", "Stats"]];
const NAV_END = [["activity", "Activity"], ["settings", "Settings"]];

const LOADING = `<div class="wait-page" role="status" aria-label="Opening Storydesk"><i></i><i class="tall"></i><div class="cards">${"<i></i>".repeat(4)}</div></div>`;

function render() {
  const running = (S.data?.jobs || []).filter((j) => j.running).length;
  const link = ([id, name]) => `<button type="button" data-a="tab" data-v="${id}"${S.tab === id ? ' aria-current="page"' : ""}><span class="nav-name">${icon(id)}${name}</span>${id === "activity" && running ? `<span class="n">${running} running</span>` : ""}</button>`;
  $("#nav").hidden = !S.nav;
  if (S.nav) morph($("#nav"), `<div class="nav-top"><span class="mark">STORYDESK</span><button class="icon-btn" type="button" data-a="nav" aria-label="Hide menu">${icon("close")}</button></div>
    ${NAV.map(link).join("")}<span class="grow"></span>${NAV_END.map(link).join("")}`);
  const lost = S.err ? `<p class="notice" role="alert">Storydesk lost its connection. Trying again.</p>` : "";
  morph($("#main"), lost + (S.data ? SCREENS[S.tab]() : S.err ? "" : LOADING));
  for (const f of AFTER) f();
}

function openTab(tab) {
  pauseMedia();
  if (tab !== S.tab) $("#main").scrollTop = 0;
  Object.assign(S, { tab, nav: false, menu: null, q: "", project: null, inbox: false, rec: null });
  if (tab === "stats") loadStats();
  if (tab === "settings" || tab === "activity") checkAccounts();
  render();
}

// ---------- buttons, fields and keys ----------
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-a]");
  const menu = S.menu;
  if (menu && !e.target.closest(".menu-list")) S.menu = null;
  if (!t || t.disabled) return menu !== S.menu ? render() : undefined;
  if (t.dataset.a === "menu") S.menu = menu === t.dataset.v ? null : t.dataset.v;
  else if (menu && t.closest(".menu-list")) S.menu = null;
  ON[t.dataset.a]?.(t, e);
  render();
});
document.addEventListener("input", (e) => {
  const t = e.target.closest("[data-in]");
  if (t) IN[t.dataset.in]?.(t, e), render();
});

ON.menu = () => {};
ON.nav = () => (S.nav = !S.nav);
ON.tab = (t) => openTab(t.dataset.v);
ON.reveal = (t) => act({ do: "reveal", key: t.dataset.v });
ON.play = () => {
  const v = $("#player");
  if (!v) return;
  if (v.paused) v.play().catch((err) => err.name !== "AbortError" && toast("This video could not be played", { bad: true }));
  else v.pause();
};
ON.act = (t) => act({ do: t.dataset.v, key: t.dataset.key || "" });
ON.stop = (t) => act({ do: "cancel", text: t.dataset.v }, "Stopped");
ON.log = (t) => {
  const job = S.data.jobs.find((j) => String(j.id) === t.dataset.v);
  if (job) show(`<h2>${esc(jobName(job))}</h2>${log(job)}`);
};
IN.search = (t) => (S.q = t.value.trim().toLowerCase());

const KEYS = []; // screens add a function(event) that returns true when it used the key
document.addEventListener("keydown", (e) => {
  if (document.querySelector("dialog[open]")) return;
  const el = document.activeElement;
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(el?.tagName) && el.type !== "checkbox";
  if (e.key === "Escape") {
    if (S.menu) return (S.menu = null), render();
    if (typing) return el.blur();
    return goBack();
  }
  if (e.key === "Enter" && el?.dataset.enter && (el.tagName === "INPUT" || e.metaKey || e.ctrlKey) && !e.isComposing) {
    e.preventDefault();
    return $(`[data-a="${el.dataset.enter}"]`)?.click();
  }
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (KEYS.some((f) => f(e))) return e.preventDefault(), render();
  if (e.key === "/" && $("#search")) e.preventDefault(), $("#search").focus();
  else if ("1234".includes(e.key)) openTab(["stories", "leet", "clips", "stats"][e.key - 1]);
  else if (e.key === "n") openTab("leet"), newLeet();
  else if (e.key === "r") poll();
});

function goBack() {
  if (S.tab !== "clips") return;
  if (S.rec) S.rec = null;
  else if (S.project) openProject(null);
  else S.inbox = false;
  render();
}

// ---------- playing ----------
// Media events don't bubble, so listen on the way down.
for (const type of ["play", "pause", "ended"]) document.addEventListener(type, (e) => {
  if (e.target.id !== "player") return;
  S.playing = !e.target.paused && !e.target.ended;
  render();
}, true);

let sound;
function playSound(path, from = 0) {
  sound?.pause();
  sound = new Audio(file(path));
  sound.currentTime = from;
  sound.play().catch(() => {});
}
function pauseMedia() {
  document.querySelectorAll("video, audio").forEach((media) => media.pause());
  sound?.pause();
}
window.addEventListener("blur", pauseMedia);
window.addEventListener("pagehide", pauseMedia);
document.addEventListener("visibilitychange", () => document.hidden && pauseMedia());

// ---------- look ----------
const COLORS = ["cyan", "crimson", "violet", "amber", "green"];
function applyLook() {
  document.documentElement.dataset.color = store.get("mainColor", "cyan");
  document.documentElement.dataset.theme = store.get("theme", "dark");
}
applyLook();
