// Clips: the home screen, new recordings, a project's header and steps, and step 1, Moments.
"use strict";

// A colon cannot occur in a project slug, even when a recording is named "Unsorted".
const UNSORTED = ":unsorted";
const toEdit = (m) => m.status === "new" || m.status === "stale";
const clipName = (m) => m.caption || (/^\d{4}-\d\d-\d\d-/.test(m.id) ? "No caption yet" : m.id); // an id made from the recording says nothing
const projectOf = (m) => m.project || UNSORTED;

function clipProjects() {
  const d = S.data;
  const all = d.projects.map((p) => ({ ...p, name: niceDate(p.name) }));
  const loose = d.memes.filter((m) => !m.project);
  if (loose.length) all.push({ slug: UNSORTED, name: "Unsorted", recording: "", status: "active", moments: 0 });
  for (const p of all) {
    p.memes = d.memes.filter((m) => projectOf(m) === p.slug && !S.gone.has(m.id));
    p.footage = d.footage.find((f) => f.project === p.slug) || null;
    p.drafts = p.memes.filter(toEdit).length;
    p.rendered = p.memes.filter((m) => m.status === "rendered").length;
    p.posted = p.memes.filter((m) => m.status === "posted").length;
  }
  return all;
}
const currentProject = () => clipProjects().find((p) => p.slug === S.project);

// A frame to show for a clip: its thumbnail once rendered, else the middle of its range in the recording.
function clipPicture(m) {
  if (m.thumb) return file(m.thumb, m.modified);
  return m.clip && !m.missing_recording && m.start && hasFile(m.clip) ? thumb(m.clip, (Draft.seconds(m.start) + Draft.seconds(m.end)) / 2) : "";
}
// The board lists recordings; an edit in cuts/ is only known to be here when its project isn't missing files.
const hasFile = (path) => S.data.footage.some((f) => f.file === path) || (path.includes("/cuts/") && !S.data.projects.some((p) => p.missing && path.startsWith(p.folder + "/")));
const best = (f) => f.moments.filter((m) => m.kind !== "found").reduce((a, b) => ((b.clip_score ?? 0) > (a?.clip_score ?? -1) ? b : a), null);
function recordingPicture(f) {
  const m = best(f);
  return f.duration ? thumb(f.file, m ? (m.start + m.end) / 2 : f.duration / 10) : "";
}
const projectPicture = (p) => (p.footage ? recordingPicture(p.footage) : clipPicture(p.memes.find((m) => m.thumb) || p.memes.find((m) => clipPicture(m)) || {}));

function openProject(slug, step) {
  pauseMedia();
  const p = slug && clipProjects().find((x) => x.slug === slug);
  Object.assign(S, { tab: "clips", nav: false, menu: null, q: "", inbox: false, rec: null, project: p ? slug : null, changing: null, joining: null, textMode: false });
  S.step = !p ? "moments" : step || (p.rendered ? "post" : p.drafts ? "edit" : p.posted ? "posted" : "moments");
  if (S.step === "posted") loadStats();
  $("#main").scrollTop = 0;
}
ON.project = (t) => openProject(t.dataset.v, t.dataset.step);
ON.step = (t) => {
  pauseMedia();
  if (S.tab === "clips") S.step = t.dataset.v;
  else S.steps[S.tab] = t.dataset.v;
  S.textMode = false;
  if (t.dataset.v === "posted") loadStats();
};

SCREENS.clips = () => {
  if (S.rec) return recordingScreen();
  if (S.inbox) return inboxScreen();
  const p = S.project && currentProject();
  if (p) return projectHeader(p) + { moments: momentsStep, edit: editStep, post: postStep, posted: postedStep }[S.step](p);
  S.project = null;
  return homeScreen();
};

// ---------- home ----------
function homeScreen() {
  const all = clipProjects();
  const active = all.filter((p) => p.status !== "archived");
  const here = active.filter((p) => !p.missing || S.missing);
  const inbox = S.data.footage.filter((f) => !f.project);
  const away = active.length - active.filter((p) => !p.missing).length;
  const archived = all.length - active.length;
  const shown = (S.archived ? all.filter((p) => p.status === "archived") : here).filter((p) => matches(p.name, p.recording));
  const found = S.q ? S.data.memes.filter((m) => matches(m.caption, m.id) && !S.gone.has(m.id)).slice(0, 12) : [];
  const search = `<input id="search" type="search" data-in="search" aria-label="Search clips and projects" placeholder="Search clips and projects" autocomplete="off" spellcheck="false" value="">`;
  return title("Clips", search) + (S.q || S.archived ? "" : upNext(here, inbox)) + `
    ${found.length ? `<section class="block"><h2>Clips</h2><ul class="items wide">${found.map((m) => listItem({ k: m.id, a: "findClip", v: m.id, on: false, img: clipPicture(m), name: clipName(m),
      sub: `${esc(all.find((p) => p.slug === projectOf(m))?.name || "")}, ${m.status === "posted" ? "posted" : m.status === "rendered" ? "ready to post" : "to edit"}` })).join("")}</ul></section>` : ""}
    <section class="block"><div class="row"><h2 class="grow">${S.archived ? "Archived projects" : "Projects"}</h2>
      ${away && !S.archived ? `<label class="check"><input type="checkbox" data-in="missing"${S.missing ? " checked" : ""}>Show ${away} not on this Mac</label>` : ""}
      ${archived || S.archived ? btn(S.archived ? "Back to projects" : `Archived (${archived})`, "archived", { cls: "link" }) : ""}</div>
    ${shown.length ? `<div class="cards">${shown.map(projectCard).join("")}</div>`
      : `<p class="sub">${S.q ? "No project matches that." : S.archived ? "Nothing archived." : inbox.length ? "No projects yet. Choose a recording above to start one." : `No projects yet. Put a recording in the recordings folder and it shows up here.</p><p>${recordingsFolder()}`}</p>`}</section>`;
}
IN.missing = (t) => {
  S.missing = t.checked;
  store.set("showMissing", t.checked ? "1" : "0");
};
ON.archived = () => (S.archived = !S.archived);
ON.findClip = (t) => {
  const m = S.data.memes.find((x) => x.id === t.dataset.v);
  const step = m.status === "posted" ? "posted" : m.status === "rendered" ? "post" : "edit";
  openProject(projectOf(m), step);
  S.picked[step] = m.id;
};

function upNext(projects, inbox) {
  const ready = projects.filter((p) => p.rendered), drafts = projects.filter((p) => p.drafts && !p.missing);
  const most = (list, key) => list.reduce((a, b) => (b[key] > a[key] ? b : a));
  const sum = (list, key) => list.reduce((n, p) => n + p[key], 0);
  const where = (list) => (list.length === 1 ? esc(list[0].name) : `In ${list.length} projects`);
  const rows = [
    ready.length && [sum(ready, "rendered"), "Videos ready to post", "Video ready to post", where(ready), "Review and post", `data-a="project" data-v="${esc(most(ready, "rendered").slug)}" data-step="post"`],
    drafts.length && [sum(drafts, "drafts"), "Clips to finish editing", "Clip to finish editing", where(drafts), "Edit clips", `data-a="project" data-v="${esc(most(drafts, "drafts").slug)}" data-step="edit"`],
    inbox.length && [inbox.length, "New recordings", "New recording", `Newest: ${esc(recordingName(inbox[0].name))}${inbox[0].duration ? ", " + long(inbox[0].duration) : ""}`, "Choose a recording", 'data-a="inbox"'],
  ].filter(Boolean);
  if (!rows.length) return "";
  return `<section class="block"><h2>Up next</h2><div class="panel">${rows.map(([n, many, one, sub, label, attrs], i) =>
    `<div class="line"><span class="big">${n}</span><span class="line-text"><b>${n === 1 ? one : many}</b><span class="sub">${sub}</span></span><button class="btn${i ? "" : " primary"}" type="button" ${attrs}>${label}</button></div>`).join("")}</div></section>`;
}

function projectCard(p) {
  const parts = [p.rendered && `${p.rendered} ready to post`, p.drafts && `${p.drafts} to edit`, p.posted && (p.rendered || p.drafts ? `${p.posted} posted` : `All ${p.posted} posted`)].filter(Boolean);
  const job = p.footage && liveJob(p.footage.file) || liveJob(p.slug);
  const line = p.missing ? `Recording missing${p.memes.length ? `, ${count(p.memes.length, "clip")}` : ""}`
    : job ? left(job) : parts.length ? parts.join(", ") : p.footage?.scanned ? `${count(p.moments, "moment")} found` : "New, not searched yet";
  return `<button class="card" type="button" data-k="${esc(p.slug)}" data-a="project" data-v="${esc(p.slug)}">${picture(projectPicture(p), p.missing ? "Not on this Mac" : "")}
    <span class="card-text"><b>${esc(p.name)}</b><span class="sub${p.missing ? " warn" : ""}">${line}</span></span></button>`;
}

// ---------- new recordings ----------
// "Dec 3 01:14", the name a project gets from its recording, reads as "Dec 3, 1:14 AM". Names people typed stay as typed.
const niceDate = (name) => name.replace(/^([A-Z][a-z]{2} \d{1,2}) ([01]\d|2[0-3]):([0-5]\d)$/, (_, day, h, m) => `${day}, ${h % 12 || 12}:${m} ${h < 12 ? "AM" : "PM"}`);
// "2026-12-03 01-14-12.mov" reads as "Dec 3, 1:14 AM" too. The file name stays as the tooltip.
const recordingName = (file) => {
  const m = file.match(/^\d{4}-(\d\d)-(\d\d)[ _](\d\d)-(\d\d)-\d\d\.\w+$/);
  return m ? niceDate(`${new Date(2000, m[1] - 1, 1).toLocaleString("en-US", { month: "short" })} ${+m[2]} ${m[3]}:${m[4]}`) : file;
};
const recordingsFolder = () => btn("Show the folder", "reveal", { v: "content/gta/recordings" });
ON.inbox = () => (S.inbox = true, S.nav = false);
ON.home = () => openProject(null);
const crumbs = (name) => `<header class="head"><div class="row">${menuButton()}${btn("Clips", "home", { cls: "link" })}<span class="sub" aria-hidden="true">/</span><h1 class="small">${esc(name)}</h1></div></header>`;

function inboxScreen() {
  const inbox = S.data.footage.filter((f) => !f.project);
  return crumbs("New recordings") + (inbox.length ? `<div class="panel">${inbox.map((f) => `<div class="line" data-k="${esc(f.file)}">
      ${picture(recordingPicture(f))}<span class="line-text"><b title="${esc(f.name)}">${esc(recordingName(f.name))}</b><span class="sub">${f.duration ? long(f.duration) : "Length unknown"}</span></span>
      ${btn("Watch", "watch", { v: f.file })}${btn("Start a project", "newProject", { v: f.file, off: !!liveJob(f.file) })}</div>`).join("")}</div>`
    : empty("No new recordings", "Put a recording in the recordings folder and it shows up here.", recordingsFolder()));
}
ON.watch = (t) => (S.rec = t.dataset.v);
ON.newProject = async (t) => {
  const key = t.dataset.v, base = key.split("/").pop();
  const name = await ask({ title: "Start a project", text: `This moves ${base} into its own project folder.`, ok: "Start project",
    field: { label: "Project name", placeholder: "Leave empty to use the recording's name" } });
  if (!name || !(await act({ do: "project-new", file: key, text: name === true ? "" : name }, "Project started"))) return;
  await poll();
  const made = S.data.projects.find((p) => p.recording === base);
  if (made) openProject(made.slug, "moments"), render();
};

function recordingScreen() {
  const f = S.data.footage.find((x) => x.file === S.rec);
  if (!f) return S.rec = null, homeScreen();
  return crumbs(recordingName(f.name)) + `<div class="cols"><section class="col-wide">${player(f)}</section><section class="col">
    <h2>Keep this one?</h2><p class="sub">Start a project to find its best moments and turn them into clips. Moments you mark now stay marked.</p>
    ${btn("Start a project", "newProject", { cls: "primary", v: f.file })}${marksList(f)}</section></div>`;
}

// ---------- project header ----------
function projectHeader(p) {
  const loose = p.slug === UNSORTED;
  const list = [["moments", "Moments", p.moments], ["edit", "Edit", p.drafts], ["post", "Post", p.rendered], ["posted", "Posted", p.posted]];
  const menu = loose ? `<h1 class="small">${esc(p.name)}</h1>` : `<h1 class="small">${more("project", [
    ["Rename project", "rename"], p.footage && ["Show recording in Finder", "reveal", p.footage.file],
    [p.status === "archived" ? "Move out of the archive" : "Archive project", "archive"], ["Delete project", "deleteProject", "", { danger: true }],
  ], `${esc(p.name)} ${icon("down", 14)}`, true)}</h1>`;
  return `<header class="head project"><div class="row">${menuButton()}${btn("Clips", "home", { cls: "link" })}<span class="sub" aria-hidden="true">/</span>${menu}</div>${steps(list, S.step, "step")}</header>`;
}
ON.rename = async () => {
  const p = currentProject();
  const name = await ask({ title: "Rename project", ok: "Rename", field: { label: "Project name", value: p.name, required: true } });
  if (name && name !== true && name !== p.name) act({ do: "project-rename", key: p.slug, text: name }, "Renamed");
};
ON.archive = async () => {
  const p = currentProject();
  const back = p.status === "archived";
  if (await act({ do: back ? "project-unarchive" : "project-archive", key: p.slug }, back ? `${p.name} is back in your projects` : `Archived ${p.name}`)) openProject(null), poll();
};
ON.deleteProject = async () => {
  const p = currentProject();
  const text = `The recording, its moments, clips and exports move to the Trash. Videos that are ready to post stay. You can restore the project from the Trash.`;
  if (await ask({ title: `Delete ${p.name}?`, text, ok: "Delete project", danger: true }) && await act({ do: "project-delete", key: p.slug }, `Moved ${p.name} to the Trash`)) openProject(null), poll();
};

// ---------- step 1: Moments ----------
const PRESETS = [["", "Original"], ["natural", "Natural"], ["punchy", "Punchy"], ["warm", "Warm"], ["crisp", "Crisp"], ["ultra", "Ultra"]];
const SIZES = [[48, "Tiny"], [60, "Small"], [0, "Normal"], [96, "Large"], [120, "Huge"]];

// Trimming a clip moves its start, so one that shares at least half of the shorter range still counts as that moment.
const sameMoment = (m, start, end) => Math.min(m.end, end) - Math.max(m.start, start) >= Math.min(m.end - m.start, end - start) / 2 && end > start;

// Everything in one list: marks made by hand, matches for a description, and the moments the AI scored.
function momentItems(f) {
  const clips = S.data.memes.filter((c) => c.clip === f.file && !S.gone.has(c.id) && c.start).map((c) => [Draft.seconds(c.start), Draft.seconds(c.end || 0)]);
  const added = (m) => clips.some(([start, end]) => Math.abs(start - m.start) < 1 || (m.kind === "scored" && sameMoment(m, start, end)));
  const marks = flagsOf(f).map((m, i) => ({ k: "mark" + i, mark: i, kind: "mark", start: m.t, end: m.end, name: m.note || `Mark ${i + 1}`, note: "your mark" }));
  const scored = f.moments.map((m) => ({ ...m, k: `${m.kind || "m"}${m.start}`, kind: m.kind === "found" ? "found" : "scored",
    name: m.clip_reason || (m.kind === "found" ? "Match" : "Moment"), note: m.clip_score == null ? "match" : `score ${m.clip_score}` }));
  if (S.sort === "score") scored.sort((a, b) => (b.clip_score ?? -1) - (a.clip_score ?? -1) || a.start - b.start);
  else scored.sort((a, b) => a.start - b.start);
  const items = [...marks, ...scored.filter((m) => m.kind === "found"), ...scored.filter((m) => m.kind === "scored")];
  for (const m of items) if (added(m)) m.added = true, m.note = "in Edit";
  return items;
}
const floor = () => (/^\d+$/.test(S.floor) && +S.floor <= 100 ? +S.floor : 45);
const visible = (items) => items.filter((m) => m.kind !== "scored" || S.showLow || m.clip_score == null || m.clip_score >= floor());
const pickedMoment = (f) => {
  const items = visible(momentItems(f));
  return items.find((m) => m.k === S.picked[f.file]) || items[0] || null;
};
const openFootage = () => S.data?.footage.find((f) => (S.rec ? f.file === S.rec : f.project === S.project));

function momentsStep(p) {
  const f = p.footage;
  if (!f) {
    return p.slug === UNSORTED ? empty("These clips have no project", "They were made before projects, so there is no recording to look through.", btn("Go to Posted", "step", { v: "posted" }))
      : empty("The recording isn't on this Mac", `Put ${esc(p.recording)} in ${esc(p.folder)} to look for moments or make videos. You can still read and change its clips.`, btn("See its clips", "step", { v: "edit" }));
  }
  const job = liveJob(f.file);
  const items = momentItems(f), shown = visible(items);
  if (!items.length && !(S.watching === f.file)) {
    if (job) return `<div class="empty"><h2>${jobDoing(job)}</h2><p>${left(job)}. You can leave this page.</p>${bar(job)}${btn("Stop", "stop", { v: job.id })}</div>`;
    const failed = jobsFor(f.file)[0];
    return empty("No moments yet", failed && !failed.ok && !failed.canceled ? `The last try didn't work. ${esc(trouble(failed).why)}`
      : f.scanned ? "Nothing in this recording stood out. Watch it and mark the good parts yourself, or search again."
      : `The AI watches the recording and picks the parts worth clipping. For ${f.duration ? long(f.duration) + " of video" : "this recording"} it takes about ${Math.max(1, Math.round((f.duration || 3600) / 1200))} minutes.`,
    `<div class="row center">${btn(f.scanned ? "Search again" : "Find the best moments", "scan", { cls: f.scanned ? "" : "primary", v: f.file })}${btn("Watch it myself", "watchHere", { cls: f.scanned ? "primary" : "", v: f.file })}${btn("Open Shorts Studio", "studio")}</div>`);
  }
  const cur = pickedMoment(f);
  const low = items.length - shown.length;
  return `<div class="cols"><section class="col-wide">${player(f, cur)}</section>
    <section class="col">
      ${job ? `<div class="panel pad"><b>${jobDoing(job)}</b><span class="sub">${left(job)}</span>${bar(job)}${btn("Stop", "stop", { v: job.id })}</div>` : ""}
      ${marksList(f)}
      ${momentGroup(`Matches for “${esc(f.find_query)}”`, shown.filter((m) => m.kind === "found"), cur)}
      ${f.find_query && !items.some((m) => m.kind === "found") ? `<p class="sub">Nothing in the recording matches “${esc(f.find_query)}”.</p>` : ""}
      ${items.some((m) => m.kind === "scored") ? `<div class="row"><h2 class="grow">Best moments</h2>${addAllButton(f, shown)}${select("moment-sort", [["score", "Best first"], ["time", "In order"]], S.sort, 'data-in="sort" aria-label="Order" class="slim"')}</div>
        ${momentGroup("", shown.filter((m) => m.kind === "scored"), cur)}` : f.scanned ? "" : `<p class="sub">Not searched yet.</p>${btn("Find the best moments", "scan", { v: f.file, off: !!job })}`}
      ${low ? btn(S.showLow ? "Hide the low scores" : `Show ${low} that scored under ${floor()}`, "low", { cls: "link" }) : S.showLow ? btn("Hide the low scores", "low", { cls: "link" }) : ""}
      ${f.scanned ? btn("Let the AI add the best ones", "aiAdd", { v: f.file, off: !!job, tip: `Writes a caption for every moment scoring ${floor()} or more and puts it in Edit` }) : ""}
      ${f.project ? btn("Cut by what's said in Shorts Studio", "studio", { off: !!job, tip: "Find a line in the transcript, join cuts, and add subtitles and effects" }) : ""}
      <div class="field"><label class="label" for="findq">Looking for something else?</label>
        <div class="row nowrap"><input id="findq" data-enter="find" maxlength="400" autocomplete="off" placeholder="Describe it: a car lands on its roof">${btn("Find", "find", { v: f.file, off: !!job })}</div></div>
    </section></div>`;
}
// The listed best moments that aren't in Edit yet, which is what one press adds.
const notAdded = (items) => items.filter((m) => m.kind === "scored" && !m.added);
function addAllButton(f, shown) {
  const n = notAdded(shown).length, busy = S.addingAll?.file === f.file && S.addingAll.say;
  if (!f.project || (n < 2 && !busy)) return ""; // "Add to Edit" does a single one
  return btn(busy || `Add all ${n} to Edit`, "addAll", { off: S.adding, tip: "Saves every moment in this list as a clip in Edit" });
}
const momentGroup = (head, items, cur) => (items.length ? `${head ? `<h2>${head}</h2>` : ""}<ul class="items">${items.map((m) => momentRow(m, cur)).join("")}</ul>` : "");
const momentRow = (m, cur) => {
  const f = openFootage();
  return listItem({ k: m.k, a: "moment", v: m.k, on: m.k === cur?.k, img: f.duration ? thumb(f.file, m.end ? (m.start + m.end) / 2 : m.start) : "", name: m.name, sub: `${hms(m.start)}, ${m.note}` });
};

function marksList(f) {
  const marks = momentItems(f).filter((m) => m.kind === "mark");
  if (!marks.length) return "";
  const job = liveJob(f.file);
  return `${momentGroup("Your marks", marks, pickedMoment(f))}
    ${f.project ? `<details class="fold" data-k="marks-ai"><summary>Let the AI use your marks</summary><div class="stack">
      ${btn(marks.length === 1 ? "Make a clip from your mark" : `Make ${marks.length} clips, one from each mark`, "aiMarks", { v: f.file, off: !!job })}
      <div class="field"><label class="label" for="short-notes">Or one short video from all of them</label>
        <textarea id="short-notes" rows="3" maxlength="4000" placeholder="Make mark 1 a 10-second timelapse, then marks 2 to 4 with short fades"></textarea></div>
      ${btn("Make one short", "aiShort", { v: f.file, off: !!job })}</div></details>` : ""}`;
}

const zoomed = (f) => (S.zoom?.file === f.file ? S.zoom : { start: 0, end: f.duration || 1 });

function player(f, cur = pickedMoment(f)) {
  const w = zoomed(f), span = Math.max(0.5, w.end - w.start);
  const at = (t) => (100 * (t - w.start)) / span;
  const inside = (m) => (m.end ?? m.start) >= w.start && m.start <= w.end;
  const items = visible(momentItems(f)).filter(inside).sort((a, b) => (a.k === cur?.k) - (b.k === cur?.k) || (a.kind === "mark") - (b.kind === "mark")); // the picked one on top
  const mark = cur?.kind === "mark" ? flagsOf(f)[cur.mark] : null;
  return `<video id="player" class="wide" src="${esc(file(f.file))}" preload="metadata" playsinline data-a="play"></video>
    <div class="timeline" id="timeline" title="Click to jump">${items.map((m) => `<button type="button" data-k="${esc(m.k)}" class="tick ${m.kind}${m.k === cur?.k ? " on" : ""}" data-a="moment" data-v="${esc(m.k)}"
      style="left:${at(m.start)}%${m.end ? `;width:max(10px, ${(100 * (m.end - m.start)) / span}%)` : ""}" aria-label="${esc(m.name)}, ${hms(m.start)}"></button>`).join("")}<b class="playhead" data-live></b></div>
    <div class="row up">${playButton()}<span class="time grow" id="time" data-live></span>${more("moments", [
        mark && ["Set where the mark ends", "markEnd"],
        ["Good example for the AI", "example", "1"], ["Bad example for the AI", "example", "0"],
        S.zoom?.file === f.file ? ["Show the whole recording", "zoom"] : cur?.end && ["Zoom the timeline to this moment", "zoom"],
        cur?.sheet && ["See its frames side by side", "sheet", cur.sheet],
        f.scanned && f.project && ["Search the recording again", "scan", f.file, { off: !!liveJob(f.file) }],
        f.scanned && f.project && ["Export raw clips of every moment", "exportCuts", "cuts", { off: !!liveJob(f.file) }],
        flagsOf(f).length > 0 && f.project && ["Export raw clips of your marks", "exportCuts", "cuts-flags", { off: !!liveJob(f.file) }],
        ["Show recording in Finder", "reveal", f.file],
      ])}${btn("Mark this moment", "mark", { tip: "Shortcut: F" })}${f.project && cur ? (cur.added ? btn("Open in Edit", "step", { v: "edit" }) : btn(S.adding ? "Adding" : "Add to Edit", "addMoment", { cls: "primary", off: S.adding })) : ""}</div>
    ${S.example != null ? `<div class="panel pad"><div class="field"><label class="label" for="why">Why is ${hms(S.example.t)} a ${S.example.label ? "good" : "bad"} example?</label>
      <input id="why" data-enter="exampleSave" maxlength="300" autocomplete="off" placeholder="Optional: nothing happens, just talking"></div>
      <div class="row">${btn("Save", "exampleSave", { cls: "primary" })}${btn("Cancel", "exampleCancel")}</div></div>` : ""}
    ${mark ? `<div class="panel pad"><div class="row"><h2 class="grow">Your mark, ${hms(mark.t)}${mark.end ? ` to ${hms(mark.end)}` : ""}</h2>${btn(mark.end ? "Move the end here" : "Set where it ends", "markEnd", { tip: "Shortcut: E" })}${btn("Remove", "unmark", { cls: "quiet" })}</div>
      <div class="field"><label class="label" for="mark-note">What happens here</label><input id="mark-note" data-in="markNote" maxlength="300" autocomplete="off" placeholder="Becomes the caption" value="${esc(mark.note || "")}"></div>
      <div class="row"><label class="field">Color${select("mark-color", PRESETS, mark.preset || "", 'data-in="markColor"')}</label>
      <label class="field">Caption size${select("mark-size", SIZES.some(([v]) => v === (mark.size || 0)) ? SIZES : [[mark.size, `${mark.size}`], ...SIZES], mark.size || 0, 'data-in="markSize"')}</label></div></div>` : ""}`;
}

// Moves the playhead without a render; also runs after each one, for a new video or timeline.
function moveHead() {
  const v = $("#player"), f = openFootage();
  if (!v || !f || !$("#timeline")) return;
  const w = zoomed(f);
  $("#timeline .playhead").style.left = `${Math.max(0, Math.min(100, (100 * (v.currentTime - w.start)) / Math.max(0.5, w.end - w.start)))}%`;
  $("#time").textContent = `${hms(v.currentTime)} / ${hms(v.duration || f.duration)}`;
  if (S.stopAt != null && v.currentTime >= S.stopAt) v.pause(), (S.stopAt = null);
}
AFTER.push(moveHead);
document.addEventListener("timeupdate", (e) => e.target.id === "player" && moveHead(), true);
document.addEventListener("loadedmetadata", (e) => {
  if (e.target.id !== "player" || !$("#timeline")) return;
  const cur = pickedMoment(openFootage());
  if (cur && !e.target.currentTime) e.target.currentTime = cur.start;
}, true);
document.addEventListener("click", (e) => {
  const line = e.target.closest("#timeline");
  const v = $("#player"), f = openFootage();
  if (!line || e.target.closest(".tick") || !v || !f) return;
  const r = line.getBoundingClientRect(), w = zoomed(f);
  S.stopAt = null; // a jump by hand plays on
  v.currentTime = w.start + ((e.clientX - r.left) / r.width) * (w.end - w.start);
  moveHead();
});

ON.moment = (t) => {
  const f = openFootage();
  S.picked[f.file] = t.dataset.v;
  playMoment(pickedMoment(f));
};
// plays just this moment instead of running on into the rest of the recording
function playMoment(m) {
  const v = $("#player");
  if (!v || !m) return;
  v.currentTime = m.start;
  S.stopAt = m.end || m.start + 6;
  v.play().catch(() => {});
}
IN.sort = (t) => {
  S.sort = t.value;
  store.set("momentSort", S.sort);
};
ON.low = () => (S.showLow = !S.showLow);
ON.watchHere = (t) => (S.watching = t.dataset.v);
ON.sheet = (t) => show(`<img src="${esc(file(t.dataset.v))}" alt="Frames from this moment">`);
ON.zoom = () => {
  const f = openFootage(), m = pickedMoment(f);
  S.zoom = S.zoom?.file === f.file ? null : { file: f.file, start: Math.max(0, m.start - 5), end: Math.min(f.duration || Infinity, m.end + 5) };
};
ON.scan = (t) => act({ do: "scan", key: t.dataset.v }, "Looking for the best moments");
ON.exportCuts = (t) => act({ do: t.dataset.v, key: openFootage().file });
ON.aiAdd = (t) => act({ do: "automemes", key: t.dataset.v, min_score: floor() }, "The AI is choosing and captioning clips");
ON.aiMarks = async (t) => (await saveFlags(openFootage()), act({ do: "automemes-flags", key: t.dataset.v }, "The AI is making clips from your marks"));
ON.aiShort = async (t) => {
  const notes = $("#short-notes").value.trim();
  await saveFlags(openFootage());
  act({ do: "flag-edit", key: t.dataset.v, notes }, "The AI is making one short from your marks");
};
ON.find = (t) => {
  const q = $("#findq").value.trim();
  if (!q) return $("#findq").focus();
  act({ do: "find-clips", key: t.dataset.v, text: q }, `Looking for “${q}”`);
};

ON.addMoment = async () => {
  const f = openFootage(), m = pickedMoment(f), flag = m.kind === "mark" ? flagsOf(f)[m.mark] : null;
  const range = flag ? { t: flag.t, end: flag.end, note: flag.note, preset: flag.preset, size: +flag.size || 0 } : { t: m.start, end: m.end };
  const rest = visible(momentItems(f)).filter((x) => !x.added && x.k !== m.k);
  S.adding = true;
  render();
  try {
    if (flag) await saveFlags(f);
    const id = (await post({ do: "meme-make", key: f.file, text: JSON.stringify(range) })).match(/^made (\S+)/)?.[1];
    await poll();
    toast(rest.length ? "Added to Edit. Here is the next moment." : "Added. That was the last moment.", { undo: id && (async () => {
      S.picked[f.file] = m.k;
      await act({ do: "meme-delete", key: id, text: "undo" }, "Taken back out of Edit");
    }) });
    if (rest.length && openFootage()?.file === f.file) {
      const all = visible(momentItems(f)), at = all.findIndex((x) => x.k === m.k);
      const next = [...all.slice(at + 1), ...all.slice(0, at)].find((x) => !x.added);
      if (next) S.picked[f.file] = next.k, playMoment(next);
    }
  } catch (e) {
    toast(sentence(e.message), { bad: true });
  } finally {
    S.adding = false;
    render();
  }
};

// The same save as "Add to Edit", once for each best moment in the list. One that fails doesn't stop the rest.
ON.addAll = async () => {
  const f = openFootage(), todo = notAdded(visible(momentItems(f))), ids = [];
  if (S.adding || !todo.length) return;
  let failed = 0, why = "";
  S.adding = true;
  for (const [i, m] of todo.entries()) {
    S.addingAll = { file: f.file, say: `Adding ${i + 1} of ${todo.length}` };
    render();
    try {
      ids.push((await post({ do: "meme-make", key: f.file, text: JSON.stringify({ t: m.start, end: m.end }) })).match(/^made (\S+)/)[1]);
    } catch (e) {
      failed++, why = e.message;
    }
  }
  await poll();
  S.adding = false, S.addingAll = null;
  render();
  const undo = ids.length && (async () => {
    let left = 0;
    for (const id of ids) await post({ do: "meme-delete", key: id, text: "undo" }).catch(() => left++);
    await poll();
    toast(left ? `${count(left, "clip")} couldn't be taken out of Edit` : `${count(ids.length, "clip")} taken back out of Edit`, { bad: !!left });
  });
  toast(failed ? `${count(ids.length, "clip")} added, ${failed} didn't work. ${sentence(why)}` : `${count(ids.length, "clip")} added to Edit`, { bad: !!failed, undo });
};

// ---------- marks (flags.json) ----------
// The open player owns its recording's marks; saving is a moment behind the typing.
const marks = {}; // recording -> marks being edited
const flagsOf = (f) => (marks[f.file] ||= f.flags.map((x) => ({ ...x })));
const flagTimers = {}, flagTurn = {}; // flagTurn: how many saves this recording has asked for
let flagSave = Promise.resolve();
function saveFlags(f) {
  clearTimeout(flagTimers[f.file]);
  delete flagTimers[f.file];
  const turn = (flagTurn[f.file] = (flagTurn[f.file] || 0) + 1);
  const text = JSON.stringify(flagsOf(f).map((x) => ({ t: +x.t.toFixed(2), end: x.end == null ? null : +x.end.toFixed(2), note: x.note || "", preset: x.preset || "", size: +x.size || 0 })));
  return (flagSave = flagSave.then(() => post({ do: "flags", key: f.file, text })).then(poll).then(() => {
    if (!flagTimers[f.file] && turn === flagTurn[f.file]) delete marks[f.file]; // the board has the newest ones now
  }).catch((e) => toast(`Your marks were not saved. ${sentence(e.message)}`, { bad: true })));
}
const saveFlagsSoon = (f) => {
  clearTimeout(flagTimers[f.file]);
  flagTimers[f.file] = setTimeout(() => saveFlags(f), 400);
};
window.addEventListener("pagehide", () => S.data?.footage.forEach((f) => flagTimers[f.file] && saveFlags(f)));

ON.mark = () => {
  const f = openFootage(), v = $("#player");
  if (!f || !v) return;
  const mark = { t: v.currentTime, end: null, note: "", preset: "", size: 0 };
  flagsOf(f).push(mark);
  flagsOf(f).sort((a, b) => a.t - b.t);
  S.picked[f.file] = "mark" + flagsOf(f).indexOf(mark);
  if (f.project) S.watching = f.file;
  saveFlagsSoon(f);
  toast(`Marked ${hms(mark.t)}`);
};
const pickedMark = () => {
  const f = openFootage(), m = f && pickedMoment(f);
  return m?.kind === "mark" ? [f, flagsOf(f)[m.mark], m.mark] : [f, null];
};
ON.markEnd = () => {
  const [f, mark] = pickedMark(), v = $("#player");
  if (!mark) return toast("Mark where it starts first", { bad: true });
  if (v.currentTime <= mark.t + 0.5) return toast("Move past the start of the mark, then set where it ends", { bad: true });
  mark.end = v.currentTime;
  saveFlagsSoon(f);
};
ON.unmark = () => {
  const [f, mark, i] = pickedMark();
  flagsOf(f).splice(i, 1);
  saveFlagsSoon(f);
  toast("Removed your mark", { undo: () => {
    flagsOf(f).push(mark);
    flagsOf(f).sort((a, b) => a.t - b.t);
    S.picked[f.file] = "mark" + flagsOf(f).indexOf(mark);
    saveFlagsSoon(f);
    render();
  } });
};
const changeMark = (key, read = (t) => t.value) => (t) => {
  const [f, mark] = pickedMark();
  if (mark) mark[key] = read(t), saveFlagsSoon(f);
};
IN.markNote = changeMark("note");
IN.markColor = changeMark("preset");
IN.markSize = changeMark("size", (t) => +t.value);

// Good and bad examples teach the ranker what to look for. The menu asks why; K and X save straight away.
ON.example = (t) => {
  S.example = { label: +t.dataset.v, t: $("#player").currentTime };
  render();
  $("#why").focus();
};
ON.exampleCancel = () => (S.example = null);
ON.exampleSave = () => {
  saveExample(S.example.label, S.example.t, $("#why").value.trim());
  S.example = null;
};
const saveExample = (label, t, note) => act({ do: "rank-label", key: openFootage().file, text: JSON.stringify({ t: +t.toFixed(2), label, note }) },
  `Saved ${hms(t)} as a ${label ? "good" : "bad"} example`);

KEYS.push((e) => {
  const v = $("#player");
  if (!v || S.tab !== "clips" || !(S.rec || ["moments", "edit"].includes(S.step))) return false;
  const move = (d) => (v.currentTime = Math.max(0, Math.min(v.duration || 1e9, v.currentTime + d)));
  const k = e.key.toLowerCase();
  if (k === " ") ON.play();
  else if (k === "arrowleft") move(e.shiftKey ? -1 : -5);
  else if (k === "arrowright") move(e.shiftKey ? 1 : 5);
  else if (k === "j") move(-30);
  else if (k === "l") move(30);
  else if (k === ",") v.pause(), move(-1 / 30);
  else if (k === ".") v.pause(), move(1 / 30);
  else if (!openFootage() || !$("#timeline")) return false;
  else if (k === "f") ON.mark();
  else if (k === "e") ON.markEnd();
  else if (k === "k") saveExample(1, v.currentTime, "");
  else if (k === "x") saveExample(0, v.currentTime, "");
  else return false;
  return true;
});
