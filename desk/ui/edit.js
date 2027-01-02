// Step 2, Edit. The clip's draft file is the only state: every control rewrites it through draft.js and it
// saves as you go. The preview plays the recording itself, so trimming needs no wait.
"use strict";

const edits = {}; // clip id -> {text, timer} not yet on the board
const previews = {}; // clip id -> {key, src, start, end, cc, error}: a cut of the recording around the clip
const draftOf = (m) => edits[m.id]?.text ?? m.draft;

function change(m, fn) {
  const before = draftOf(m), text = fn(before);
  if (text === before) return;
  clearTimeout(edits[m.id]?.timer);
  edits[m.id] = { text, timer: setTimeout(() => saveDraft(m.id), 600) };
}

const saving = {};
function saveDraft(id) {
  const edit = edits[id];
  if (!edit) return saving[id] || Promise.resolve(true);
  clearTimeout(edit.timer);
  edit.timer = null;
  return (saving[id] = (saving[id] || Promise.resolve()).then(() => post({ do: "meme-save", key: id, text: edit.text })).then(async () => {
    await poll();
    if (edits[id] === edit) delete edits[id];
    return true;
  }).catch((e) => {
    toast(`Your change was not saved. ${sentence(e.message)}`, { bad: true });
    return false;
  }));
}
window.addEventListener("pagehide", () => Object.keys(edits).forEach((id) => fetch("/api/act", { method: "POST", keepalive: true,
  headers: { "Content-Type": "application/json" }, body: JSON.stringify({ do: "meme-save", key: id, text: edits[id].text }) })));

const editList = (p) => p.memes.filter((m) => toEdit(m) || m.id === S.changing)
  .sort((a, b) => a.clip.localeCompare(b.clip) || Draft.seconds(a.start || 0) - Draft.seconds(b.start || 0) || a.id.localeCompare(b.id));
const pickedClip = () => {
  const list = editList(currentProject());
  return list.find((m) => m.id === S.picked.edit) || list[0];
};
// Live trim while a handle is being dragged.
const clipTiming = (m) => Draft.timing(draftOf(m), S.drag?.id === m.id ? S.drag.range : {});

function editStep(p) {
  const list = editList(p);
  if (!list.length) {
    return p.rendered ? empty("Nothing left to edit", "Your finished videos are waiting in Post.", btn("Review and post", "step", { cls: "primary", v: "post" }))
      : empty("Nothing to edit yet", "Pick a moment first. It shows up here as a clip you can caption and trim.", btn("Go to Moments", "step", { cls: "primary", v: "moments" }));
  }
  const m = pickedClip();
  const all = liveJob(p.slug);
  const joining = S.joining;
  return `<div class="cols edit"><section class="col-list"><h2>${joining ? "Join clips" : "Clips to edit"}</h2>
      ${joining ? `<p class="sub">Pick them in the order they should play.</p><div class="row">${btn(`Join ${joining.length || ""}`, "joinNow", { cls: "primary", off: joining.length < 2 })}${btn("Cancel", "joinStop")}</div>`
        : all ? `<div class="panel pad"><b>Making all videos</b><span class="sub">${left(all)}</span>${bar(all)}${btn("Stop", "stop", { v: all.id })}</div>`
        : list.length > 1 && p.slug !== UNSORTED ? btn("Make all videos", "makeAll", { v: p.slug, off: p.missing || busy("memes"), tip: p.missing ? "The recording isn't on this Mac" : "" }) : ""}
      <ul class="items">${list.map((c) => {
        const job = liveJob(c.id), t = Draft.timing(draftOf(c)), at = joining ? joining.indexOf(c.id) + 1 : 0;
        return listItem({ k: c.id, a: joining ? "joinPick" : "clip", v: c.id, on: joining ? at > 0 : c.id === m.id, img: clipPicture(c), tall: true, mark: at || "",
          name: clipName({ ...c, caption: Draft.fields(draftOf(c)).caption }), sub: job ? `${job.kind === "memes" ? "Making video" : "Changing"}, ${percent(job)}%` : failedTry(c) ? '<span class="warn">Didn\'t work</span>' : c.parts && !c.clip ? `${c.parts.length} clips joined` : t ? hms(t.duration) : "Needs a start and end" });
      }).join("")}</ul></section>
    ${clipPreview(m)}
    <section class="col">${studioCut(m, p)}${S.textMode ? textPane(m) : controls(m)}${clipActions(m, p)}</section></div>`;
}
// A clip cut in Shorts Studio goes back there to reorder its cuts.
const studioCut = (m, p) => (p.video && !p.missing && m.id.startsWith(`studio-${p.slug}-`) ? btn("Change the cuts in Shorts Studio", "studio", { v: m.id }) : "");
ON.studio = async (t) => {
  if (t.dataset.v && !await saveDraft(t.dataset.v)) return;
  Studio.open(currentProject().video, t.dataset.v, S.step === "moments" ? $("#player")?.currentTime : 0);
};
// Shorts Studio saved a draft: show it in Edit.
function openClip(slug, id) {
  Object.assign(S, { tab: "clips", project: slug, step: "edit", textMode: false });
  S.picked.edit = id;
  render();
}
ON.clip = (t) => {
  pauseMedia();
  S.picked.edit = t.dataset.v;
  S.exact = null;
};

// ---------- preview ----------
const LOOKS = { natural: "contrast(1.08) brightness(1.02) saturate(1.05)", punchy: "contrast(1.2) saturate(1.3)", warm: "contrast(1.1) saturate(1.15) sepia(.12)",
  crisp: "contrast(1.12) saturate(1.2)", ultra: "contrast(1.3) brightness(1.1) saturate(1.25)" };

function clipPreview(m) {
  if (m.parts && !m.clip) {
    const name = (id) => clipName(S.data.memes.find((x) => x.id === id) || { id });
    return `<section class="col"><h2>These play one after another</h2><ol class="parts">${m.parts.map((id) => `<li>${esc(name(id))}</li>`).join("")}</ol>
      <p class="sub">Making the video joins them. After that you can trim it and add sounds. To change the order, use More, then Edit as text.</p></section>`;
  }
  const f = Draft.fields(draftOf(m)), t = clipTiming(m), v = previews[m.id];
  const size = +f.size || (f.caption_style === "tweet" ? 50 : 76);
  const half = (f.layout || "").toLowerCase() === "half";
  const cues = Draft.cues(draftOf(m)).filter((c) => c.kind !== "sub");
  const at = (time) => (v ? (100 * (time - v.start)) / (v.end - v.start) : 0);
  return `<section class="col-phone"><div class="phone${half ? " half" : ""}">
      ${v?.src ? `<video id="player" data-k="p-${esc(m.id)}" src="${esc(file(v.src))}" preload="auto" playsinline data-a="play" style="transform:scale(${+f.zoom || 1})${f.cc && !v.cc ? `;filter:${LOOKS[f.cc] || "none"}` : ""}"></video>`
        : `${clipPicture(m) ? `<img class="exact" src="${esc(clipPicture(m))}" alt="">` : ""}<div class="wait"><span>${v?.error ? esc(v.error) : m.missing_recording ? "The recording isn't on this Mac, so this clip can't play." : "Getting the clip ready"}</span>${v?.error ? btn("Try again", "previewAgain") : ""}</div>`}
      ${S.exact?.id === m.id && S.exact.draft === draftOf(m) && !S.playing ? `<img class="exact" src="data:image/jpeg;base64,${S.exact.image}" alt="The first frame with its exact caption">`
        : f.caption ? `<div class="caption ${esc(f.caption_style || "auto")}" style="font-size:${(size / 10.8).toFixed(2)}cqw"><span>${esc(f.caption)}</span></div>` : ""}</div>
    ${t && v?.src ? `<div class="row nowrap phone-bar">${playButton()}<div class="trim" id="trim" title="Drag the ends to trim. Drop a sound or photo to add it there.">
        <div class="range" style="left:${at(t.start)}%;right:${100 - at(t.end)}%"><i class="grip" data-grip="start"></i><i class="grip end" data-grip="end"></i></div>
        ${t.ramps.map((r) => `<i class="ramp ${r.rate < 1 ? "slow" : "fast"}" style="left:${at(t.start + r.start)}%;width:${at(v.start + r.end - r.start)}%" title="${r.rate}× speed"></i>`).join("")}
        ${cues.map((c) => `<i class="cue ${c.kind}" style="left:${at(t.start + t.seek(c.at))}%" title="${esc(c.value)}"></i>`).join("")}<b class="playhead" data-live></b></div>
        <span class="time">${hms(t.duration)}</span></div>` : ""}</section>`;
}

// Cuts the recording from ten seconds before the clip to ten after, so the ends can move without another wait.
function windowFor(m) {
  const t = Draft.timing(draftOf(m));
  if (!t || !m.clip || m.missing_recording || (m.parts && !m.clip)) return null;
  const length = S.data.footage.find((f) => f.file === m.clip)?.duration || Infinity;
  const pad = Math.max(0, Math.min(10, (90 - t.length) / 2)); // less around a long clip, which takes longer to cut
  return { start: Math.max(0, t.start - pad), end: Math.min(t.end + pad, length) };
}
ON.previewAgain = () => delete previews[pickedClip().id];
async function loadPreview(m) {
  const t = Draft.timing(draftOf(m)), have = previews[m.id], cc = Draft.fields(draftOf(m)).cc || "";
  if (!t || S.drag) return;
  const w = windowFor(m);
  if (!w || have?.waiting) return;
  const covers = have && t.start >= have.start - 0.01 && Math.min(t.end, w.end) <= have.end + 0.01 && (!have.cc || have.cc === cc);
  if (covers) return;
  previews[m.id] = { ...have, waiting: true };
  const next = { ...w };
  try {
    next.src = await post({ do: "meme-preview", key: m.clip, text: JSON.stringify({ t: +w.start.toFixed(2), end: +w.end.toFixed(2) }) });
  } catch (e) {
    next.error = sentence(e.message);
  }
  const v = $("#player");
  if (v && have?.src) S.resume = { id: m.id, at: v.currentTime + have.start };
  previews[m.id] = next;
  render();
}
AFTER.push(() => {
  if (S.tab !== "clips" || S.step !== "edit" || !S.project) return;
  const m = pickedClip(), v = $("#player");
  if (!m) return;
  loadPreview(m);
  moveClipHead();
});

const clipNow = () => {
  const m = S.tab === "clips" && S.step === "edit" && S.project ? pickedClip() : null;
  return m && { m, v: $("#player"), p: previews[m.id], t: clipTiming(m) };
};
// The paused spot, in seconds of the finished video.
function pausedAt() {
  const { v, p, t } = clipNow() || {};
  return v && p?.src && t ? Math.max(0, Math.min(t.duration - 0.05, t.at(v.currentTime + p.start - t.start))) : 0;
}
function moveClipHead() {
  const { v, p, t } = clipNow() || {};
  if (!v || !p?.src || !t || !$("#trim")) return;
  const rate = t.rate * Ramp.rateAt(t.ramps, v.currentTime + p.start - t.start);
  if (v.playbackRate !== rate) v.playbackRate = rate;
  const shown = Number(Draft.fields(draftOf(clipNow().m)).caption_seconds) || Infinity;
  $(".phone .caption")?.classList.toggle("gone", pausedAt() >= shown);
  $("#trim .playhead").style.left = `${(100 * v.currentTime) / (p.end - p.start)}%`;
  for (const el of document.querySelectorAll(".paused-at")) el.textContent = Draft.clock(Math.round(pausedAt() * 10) / 10);
  if (!v.paused && v.currentTime + p.start >= t.end) {
    v.pause();
    v.currentTime = t.start - p.start;
  }
}
document.addEventListener("timeupdate", (e) => e.target.id === "player" && moveClipHead(), true);
document.addEventListener("play", (e) => {
  const { v, p, t } = clipNow() || {};
  if (e.target !== v || !t) return;
  const at = v.currentTime + p.start;
  if (at < t.start - 0.05 || at >= t.end - 0.05) v.currentTime = t.start - p.start;
}, true);
document.addEventListener("loadedmetadata", (e) => {
  const { m, v, p, t } = clipNow() || {};
  if (e.target !== v || !t) return;
  const at = S.resume?.id === m.id ? S.resume.at : t.start;
  S.resume = null;
  v.currentTime = Math.max(0, at - p.start);
  moveClipHead();
}, true);

// Drag the ends of the bar, or click it to jump.
const barTime = (x) => {
  const { p } = clipNow();
  const r = $("#trim").getBoundingClientRect();
  return p.start + Math.max(0, Math.min(1, (x - r.left) / r.width)) * (p.end - p.start);
};
document.addEventListener("pointerdown", (e) => {
  const trim = e.target.closest("#trim");
  if (!trim || e.button) return;
  const { m, v, p } = clipNow(), grip = e.target.dataset.grip;
  if (!grip) {
    v.currentTime = barTime(e.clientX) - p.start;
    return;
  }
  if (liveJob(m.id)) return;
  e.preventDefault();
  v.pause();
  const move = (ev) => {
    const t = Draft.timing(draftOf(m)), at = Math.round(barTime(ev.clientX) * 10) / 10;
    S.drag = { id: m.id, range: grip === "start" ? { start: Math.min(at, t.end - 1) } : { end: Math.max(at, t.start + 1) } };
    v.currentTime = (S.drag.range.start ?? S.drag.range.end) - p.start;
    render();
  };
  const up = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    window.removeEventListener("pointercancel", up);
    const range = S.drag?.range;
    S.drag = null;
    if (range) trimTo(m, range);
    render();
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
  window.addEventListener("pointercancel", up);
});

// Trims, and says so when that takes sounds or words out with the footage they were on.
function trimTo(m, range) {
  const before = draftOf(m), count = (d) => Draft.cues(d).length;
  change(m, (d) => Draft.retime(d, range));
  const lost = count(before) - count(draftOf(m));
  if (lost) toast(lost === 1 ? "Removed the effect on the part you cut" : `Removed ${lost} effects on the part you cut`, { undo: () => (change(m, () => before), render()) });
}

// ---------- controls ----------
const TABS = [["caption", "Caption", captionTab], ["trim", "Trim", trimTab], ["sound", "Sound", soundTab], ["color", "Color", colorTab]];

function controls(m) {
  const tab = S.editTab || "caption", job = liveJob(m.id);
  return `<div class="tabs" role="tablist">${TABS.map(([id, name]) => `<button type="button" role="tab" data-a="editTab" data-v="${id}" aria-selected="${id === tab}">${name}</button>`).join("")}</div>
    <fieldset class="stack" data-k="tab-${tab}-${esc(m.id)}"${job ? " disabled" : ""}>${TABS.find(([id]) => id === tab)[2](m, Draft.fields(draftOf(m)))}</fieldset>`;
}
ON.editTab = (t) => (S.editTab = t.dataset.v);
// Buttons and fields that set one line of the draft. An empty value takes the line out.
const setLine = (name, value) => change(pickedClip(), (d) => {
  if (value !== "") return Draft.set(d, name, value);
  return Draft.remove(d, name);
});
// The pattern says what kind of title it is. Different words may be a different kind, so it has to be picked again.
IN.youtubeTitle = (t) => {
  if (t.value.trim() === (Draft.fields(draftOf(pickedClip())).youtube_title || "")) return;
  setLine("youtube_title", t.value.trim());
  setLine("title_pattern", "");
};
IN.captionSeconds = (t) => {
  const at = Draft.typedNumber(t.value);
  if (at > 0) setLine("caption_seconds", at);
  else if (!t.value && !t.validity.badInput) setLine("caption_seconds", "");
};
const TITLE_PATTERNS = [["", "Not set"], ["hidden-detail", "Hidden detail"], ["character-moment", "Character moment"], ["curiosity-warning", "Warning or why"]]; // docs/guides/TITLES.md
ON.line = (t) => setLine(t.dataset.name, t.dataset.v);
IN.line = (t) => setLine(t.dataset.name, t.value);
const lineChoices = (label, name, options, current) => choices(label, "line", options, current).replaceAll('data-a="line"', `data-a="line" data-name="${name}"`);

function captionTab(m, f) {
  const size = f.size || "";
  const sizes = [["48", "Tiny"], ["60", "Small"], ["", "Normal"], ["96", "Large"], ["120", "Huge"]];
  return `<div class="field"><label class="label" for="caption">Words on the video</label>
      <textarea id="caption" rows="3" maxlength="500" data-in="line" data-name="caption" placeholder="Write the caption">${esc(f.caption || "")}</textarea></div>
    <div class="field"><label class="label" for="caption-style">Caption style</label>${select("caption-style", [["", "White with black edges"], ["white", "White with a shadow"], ["badge", "White label"], ["tweet", "Tweet card"]],
      (f.caption_style || "").toLowerCase().replace("auto", ""), 'data-in="line" data-name="caption_style"')}</div>
    ${lineChoices("Caption size", "size", sizes.some(([v]) => v === size) ? sizes : [...sizes, [size, size]], size)}
    <div class="field"><label class="label" for="caption-seconds">Take the words off after (seconds)</label>
      <input id="caption-seconds" type="number" min="0.1" step="0.1" data-in="captionSeconds" placeholder="They stay the whole time" value="${esc(f.caption_seconds || "")}"></div>
    ${btn(S.exact === "loading" ? "Drawing it" : "See the exact caption", "exact", { cls: "link", off: S.exact === "loading" || !f.caption || !!m.missing_recording })}
    <div class="field"><label class="label" for="youtube-title">YouTube title</label>
      <textarea id="youtube-title" rows="2" maxlength="91" data-in="youtubeTitle" placeholder="${esc(f.title || f.caption || "")}">${esc(f.youtube_title || "")}</textarea>
      ${Draft.titleLength(f.youtube_title || "") > 91 ? '<p class="warn">Too long once its dashes become commas. Shorten it or take out a dash.</p>' : ""}
      <p class="sub">YouTube only. Use 1 to 3 emojis at the end. ${f.title ? "Left blank, YouTube gets this clip's post text, like TikTok and Instagram." : "Left blank, YouTube gets the words on the video, like TikTok and Instagram."} On a rendered clip, make the video again to apply a change.</p></div>
    ${f.youtube_title ? `<div class="field"><label class="label" for="title-pattern">Kind of title, for comparing views in Stats</label>${select("title-pattern", TITLE_PATTERNS, f.title_pattern || "", 'data-in="line" data-name="title_pattern"')}</div>` : ""}
    <div class="field"><label class="label" for="ask-ai">Or ask the AI to change this clip</label>
      <textarea id="ask-ai" rows="2" maxlength="4000" data-enter="askAI" placeholder="Start two seconds later, add a laugh when she falls"></textarea></div>
    <label class="check"><input type="checkbox" id="reopen-editor">Open it in CapCut or Palmier Pro again when it's done</label>
    ${btn("Ask the AI", "askAI")}
    ${m.score != null ? `<p class="sub">The AI scored this moment ${m.score} out of 100.</p>` : ""}`;
}
ON.exact = async () => {
  const m = pickedClip(), draft = draftOf(m);
  pauseMedia();
  S.exact = "loading";
  render();
  try {
    S.exact = { id: m.id, draft, image: await post({ do: "meme-caption-preview", key: m.id, text: draft }) };
  } catch (e) {
    S.exact = null;
    toast(sentence(e.message), { bad: true });
  }
  render();
};
ON.askAI = async () => {
  const m = pickedClip(), notes = $("#ask-ai").value.trim();
  if (!notes) return $("#ask-ai").focus();
  const text = draftOf(m);
  if (await saveDraft(m.id) && await act({ do: "meme-revise", key: m.id, text, notes, reopen: $("#reopen-editor").checked }, "The AI is changing this clip") && $("#ask-ai")) $("#ask-ai").value = "";
};

function trimTab(m, f) {
  const t = clipTiming(m);
  if (!t) return `<p class="sub">This clip has no usable start and end. Use More, then Edit as text, to set them.</p>`;
  const nudge = (label, side, at) => `<div class="field grow" role="group" aria-label="${label}"><span class="label">${label}</span><span class="big plain">${Draft.clock(at)}</span>
    <span class="row nowrap">${btn("Earlier", "nudge", { cls: "grow", v: side + ":-0.5" })}${btn("Later", "nudge", { cls: "grow", v: side + ":0.5" })}</span></div>`;
  const speeds = [["0.5", "Half"], ["0.75", "Slow"], ["1", "Normal"], ["1.5", "Fast"], ["2", "Double"], ["4", "4×"]];
  const zooms = [["1", "Normal"], ["1.25", "Closer"], ["1.5", "Closest"]], zoom = String(+f.zoom || 1);
  const s = Math.round(t.duration * 10) / 10;
  return `<div class="row top">${nudge("Starts at", "start", t.start)}${nudge("Ends at", "end", t.end)}</div>
    <p class="sub">Each press moves it half a second. You can also drag the ends of the bar under the video. Sounds and voices stay with the picture.</p>
    ${choices("Speed", "speed", speeds.some(([v]) => +v === t.rate) ? speeds : [...speeds, [t.rate, t.rate + "×"]], t.rate)}
    ${rampList(m, t)}
    ${lineChoices("Framing", "zoom", zooms.some(([v]) => v === zoom) ? zooms : [...zooms, [zoom, zoom + "×"]], zoom)}
    <div class="panel pad"><b>The video is ${s} seconds</b><span class="sub">${s < 8 ? "Short. 8 to 20 seconds usually works best." : s <= 20 ? "A good length." : s <= 60 ? "Long. Keep it only if something happens the whole way through." : "Very long for a clip."}</span></div>`;
}
ON.nudge = (t) => {
  const [side, by] = t.dataset.v.split(":"), m = pickedClip();
  const now = Draft.timing(draftOf(m));
  const at = Math.max(0, now[side] + Number(by));
  if (side === "start" ? at >= now.end - 0.5 : at <= now.start + 0.5) return toast("The clip can't get any shorter", { bad: true });
  trimTo(m, { [side]: at });
  const { v, p } = clipNow();
  if (v && p?.src) v.pause(), (v.currentTime = Math.max(0, at - p.start - (side === "end" ? 1 : 0)));
};
// Parts of the clip with their own speed.
function rampList(m, t) {
  const rates = [["0.5", "Half speed"], ["0.75", "Slow"], ["1.5", "Fast"], ["2", "Double"], ["3", "3×"], ["4", "4×"]];
  return `<div class="field"><span class="label">Slow down or speed up one part</span>
    ${t.ramps.length ? `<div class="panel cues">${t.ramps.map((r, i) => `<div class="cue-row"><span class="grow">${Draft.clock(t.at(r.start))} to ${Draft.clock(t.at(r.end))}<br><span class="sub">${r.rate}× speed</span></span>
      ${btn("Play", "rampPlay", { cls: "quiet", v: i })}${btn("Remove", "rampRemove", { cls: "quiet", v: i })}</div>`).join("")}</div>` : ""}
    <div class="row">${rampStart(m) == null ? btn("Start it where the video is paused", "rampFrom") : `<span>From ${Draft.clock(t.at(rampStart(m) - t.start))} to <span class="paused-at">${Draft.clock(Math.round(pausedAt() * 10) / 10)}</span></span>
      ${select("ramp-rate", rates, S.rampRate || "0.5", 'class="slim" data-in="rampRate" aria-label="Speed of this part"')}${btn("End it here", "rampAdd")}${btn("Cancel", "rampStop", { cls: "quiet" })}`}</div></div>`;
}
const setRamps = (ramps) => change(pickedClip(), (d) => Draft.retime(d, { ramps }));
// The paused spot, in seconds of the recording, so it stays put when the clip is trimmed.
const pausedFootage = () => {
  const { v, p, t } = clipNow();
  return Math.round(Math.max(t.start, Math.min(t.end, p?.src && v ? v.currentTime + p.start : t.start)) * 10) / 10;
};
// An unfinished range belongs to the clip it was started on.
const rampStart = (m) => (S.rampFrom?.id === m.id ? S.rampFrom.at : null);
ON.rampFrom = () => (S.rampFrom = { id: pickedClip().id, at: pausedFootage() });
ON.rampStop = () => (S.rampFrom = null);
IN.rampRate = (t) => (S.rampRate = t.value);
ON.rampAdd = () => {
  const { t } = clipNow(), [a, b] = [rampStart(pickedClip()), pausedFootage()].map((at) => Math.max(0, Math.min(t.length, at - t.start))).sort((x, y) => x - y);
  if (b - a < Ramp.SHORTEST) return toast("Move the video to where that part ends first", { bad: true });
  setRamps(Ramp.add(t.ramps, a, b, Number($("#ramp-rate").value)));
  S.rampFrom = null;
};
ON.rampRemove = (t) => setRamps(clipNow().t.ramps.filter((_, i) => i !== Number(t.dataset.v)));
ON.rampPlay = (el) => {
  const { v, p, t } = clipNow();
  if (!v || !p?.src) return;
  v.currentTime = Math.max(0, t.start - p.start + Math.max(0, t.ramps[el.dataset.v].start - 1));
  v.play().catch(() => {});
};
ON.speed = (t) => change(pickedClip(), (d) => Draft.retime(d, { rate: Number(t.dataset.v) }));

function soundTab(m, f) {
  const tracks = S.data.music || [], name = (f.sound || "").replace(/\.m4a$/, "");
  const list = [["", "None"], ...tracks.map((t) => [t.name, t.title || t.name])];
  if (name && !tracks.some((t) => t.name === name)) list.push([name, `${name} (missing)`]);
  const late = Draft.late(draftOf(m)).map((c) => c.line);
  const label = { sfx: "Sound", reaction: "Photo", fx: "Effect", edit: "Glowing words", text: "Big words", m: "Voice", f: "Voice" };
  const all = Draft.cues(draftOf(m)).sort((a, b) => a.at - b.at), cues = all.filter((c) => c.kind !== "sub"), spoken = all.length - cues.length;
  const nice = (v) => sentence(v.replace(/\.\w+$/, "").replaceAll("-", " "));
  return `<div class="field"><label class="label" for="music">Music</label>${tracks.length || name ? `<div class="row nowrap">${select("music", list, name, 'data-in="music"')}${name ? btn("Listen", "listen") : ""}</div>`
      : `<p class="sub">No songs yet. Put an MP3 in the music folder and it shows up here.</p>${btn("Show the folder", "reveal", { v: "assets/music" })}`}</div>
    ${name ? `<div class="field"><label class="label" for="drop">The beat drops at (seconds)</label><div class="row nowrap"><input id="drop" type="number" min="0" step="0.1" data-in="drop" value="${esc(f.drop || "0")}">${btn("Use the paused spot", "dropHere")}</div></div>
      <label class="check"><input type="checkbox" id="keep-game" data-in="music"${(f.audio || "").toLowerCase() === "music" ? "" : " checked"}>Keep the game sound</label>` : ""}
    <div class="field"><label class="label" for="mic">Your microphone, if you recorded it</label>${select("mic", [["", "Off"], ["normal", "Your voice"], ["chipmunk", "Chipmunk voice"]], (f.mic || "").toLowerCase().replace("off", ""), 'data-in="line" data-name="mic"')}</div>
    <div class="field"><span class="label">Added to this clip</span>${cues.length ? `<div class="panel cues">${cues.map((c) => `<div class="cue-row" data-k="c${c.line}">
        <input type="number" min="0" step="0.1" data-in="cueAt" data-line="${c.line}" value="${c.at}" aria-label="Starts at, in seconds">
        ${/^[mf]$/.test(c.kind) ? `${select(`who${c.line}`, [["m", "Michael"], ["f", "Heart"]], c.kind, `data-in="cueWho" data-line="${c.line}" class="slim" aria-label="Voice"`)}<input class="grow" data-in="cueText" data-line="${c.line}" maxlength="120" value="${esc(c.value)}" aria-label="Spoken line">`
          : `<span class="grow">${esc(["sfx", "reaction"].includes(c.kind) ? nice(c.value) : c.kind === "fx" ? c.value.split(" ")[0].replaceAll("_", " ") : c.value)}<br><span class="sub">${label[c.kind]}</span></span>`}
        ${btn("Remove", "cueRemove", { cls: "quiet", v: c.line })}${late.includes(c.line) ? '<p class="warn full">Starts after the video ends.</p>' : ""}</div>`).join("")}</div>` : '<p class="sub">Nothing yet. Pick something below.</p>'}
      ${spoken ? `<p class="sub">Plus ${count(spoken, "line")} of spoken words from Shorts Studio. Change those in the Studio.</p>` : ""}</div>
    ${cues.some((c) => /^[mf]$/.test(c.kind)) ? btn(S.voices ? "Making the voices" : "Hear the voices", "voices", { off: !!S.voices }) : ""}
    <h2>Add at <span class="paused-at">${Draft.clock(Math.round(pausedAt() * 10) / 10)}</span>, where the video is paused</h2>
    ${adder("Sounds", S.data.trending, "sfx", nice)}${adder("Reaction photos", S.data.reactions, "reaction", nice)}
    <div class="field"><label class="label" for="voice-text">A voice line</label><div class="row nowrap">${select("voice-who", [["m", "Michael"], ["f", "Heart"]], S.voiceWho || "m", 'class="slim" data-in="voiceWho" aria-label="Voice"')}
      <input id="voice-text" class="grow" data-enter="voiceAdd" maxlength="120" autocomplete="off" placeholder="What are you doing">${btn("Add", "voiceAdd")}</div></div>`;
}
const adder = (label, items, kind) => (items?.length ? `<div class="field"><span class="label">${label}</span><div class="adds">${items.map((x) => `<span class="add" draggable="true" data-drag="${kind}:${esc(x.file.split("/").pop())}">
    ${kind === "sfx" ? `<button type="button" class="icon-btn" data-a="hear" data-v="${esc(x.file)}" aria-label="Listen to ${esc(x.name)}">${PLAY}</button>` : `<img src="${esc(file(x.file))}" alt="" draggable="false">`}
    <button type="button" data-a="cueAdd" data-v="${kind}:${esc(x.file.split("/").pop())}" aria-label="Add ${esc(x.name)}">${esc(sentence(x.name))}</button></span>`).join("")}</div></div>` : "");

IN.music = () => {
  const mute = $("#keep-game") ? !$("#keep-game").checked : false;
  change(pickedClip(), (d) => Draft.music(d, $("#music").value, Draft.seconds(Draft.fields(d).drop || 0), mute));
};
IN.drop = (t) => {
  const at = Draft.typedNumber(t.value); // "3." stays in the field; only real numbers are saved
  if (at !== null) setDrop(at);
};
const setDrop = (at) => change(pickedClip(), (d) => {
  const f = Draft.fields(d);
  return Draft.music(d, f.sound, at, (f.audio || "").toLowerCase() === "music");
});
ON.dropHere = () => setDrop(Math.round(pausedAt() * 10) / 10);
ON.listen = () => {
  const track = S.data.music.find((t) => t.name === $("#music").value);
  if (track) playSound(track.file, Math.max(0, track.drop - 3));
};
ON.hear = (t) => playSound(t.dataset.v);
function addCue(kind, value, at = pausedAt()) {
  change(pickedClip(), (d) => Draft.addCue(d, { at: Math.round(at * 100) / 100, kind, value }));
}
ON.cueAdd = (t) => {
  const [kind, name] = t.dataset.v.split(/:(.*)/s);
  addCue(kind, name);
};
ON.cueRemove = (t) => {
  const m = pickedClip(), before = draftOf(m);
  change(m, (d) => Draft.editCue(d, Number(t.dataset.v), null));
  toast("Removed", { undo: () => (change(m, () => before), render()) });
};
const editCue = (key, read) => (t) => {
  const value = read(t);
  if (value !== null) change(pickedClip(), (d) => Draft.editCue(d, Number(t.dataset.line), { [key]: value }));
};
IN.cueAt = editCue("at", (t) => Draft.typedNumber(t.value)); // mid-typing: keep the saved time
IN.cueText = editCue("value", (t) => (t.value.trim() ? t.value : null));
IN.cueWho = editCue("kind", (t) => t.value);
IN.voiceWho = (t) => (S.voiceWho = t.value);
ON.voiceAdd = () => {
  const words = $("#voice-text").value.trim().replace(/\s+/g, " ");
  if (!words) return $("#voice-text").focus();
  const who = $("#voice-who").value;
  addCue(who, words);
  $("#voice-text").value = "";
  S.voiceWho = who === "m" ? "f" : "m"; // conversations alternate
};
ON.voices = async () => {
  const m = pickedClip(), text = draftOf(m);
  pauseMedia();
  S.voices = true;
  render();
  try {
    const path = await post({ do: "meme-dialogue-preview", key: m.clip, text });
    show(`<video src="${esc(file(path, Date.now()))}" controls autoplay playsinline></video>`);
  } catch (e) {
    toast(sentence(e.message), { bad: true });
  }
  S.voices = false;
  render();
};
document.addEventListener("dragstart", (e) => {
  const item = e.target.closest?.("[data-drag]");
  if (!item) return;
  e.dataTransfer.setData("text/clip-effect", item.dataset.drag);
  e.dataTransfer.effectAllowed = "copy";
});
document.addEventListener("dragover", (e) => {
  const trim = e.target.closest?.("#trim");
  if (!trim || !e.dataTransfer.types.includes("text/clip-effect")) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "copy";
});
document.addEventListener("drop", (e) => {
  if (!e.target.closest?.("#trim") || !e.dataTransfer.types.includes("text/clip-effect")) return;
  e.preventDefault();
  const { t } = clipNow(), [kind, name] = e.dataTransfer.getData("text/clip-effect").split(/:(.*)/s);
  addCue(kind, name, Math.max(0, Math.min(t.duration - 0.05, t.at(barTime(e.clientX) - t.start))));
  render();
});

function colorTab(m, f) {
  const t = Draft.timing(draftOf(m)), here = t && m.clip && !m.missing_recording;
  return `<div class="colors" role="group" aria-label="Color">${PRESETS.map(([v, name]) => `<button type="button" data-a="line" data-name="cc" data-v="${v}" aria-pressed="${(f.cc || "") === v}">
      ${picture(here ? thumb(m.clip, (t.start + t.end) / 2, v) : "")}<span>${name}</span></button>`).join("")}</div>
    ${f.cc && here ? btn(S.coloring ? "Coloring the clip" : previews[m.id]?.cc === f.cc ? "Playing in this color" : "Play the clip in this color", "playColor", { off: !!S.coloring || previews[m.id]?.cc === f.cc }) : ""}`;
}
ON.playColor = async () => {
  const m = pickedClip(), t = Draft.timing(draftOf(m)), cc = Draft.fields(draftOf(m)).cc;
  S.coloring = true;
  render();
  try {
    const { corrected } = JSON.parse(await post({ do: "cc-preview", key: m.clip, text: JSON.stringify({ t: t.start, end: t.end, preset: cc }) }));
    previews[m.id] = { src: corrected, start: t.start, end: t.end, cc };
    S.coloring = false;
    render();
    $("#player")?.play().catch(() => {});
  } catch (e) {
    S.coloring = false;
    toast(sentence(e.message), { bad: true });
  }
};

// The whole draft, for anything the controls don't cover: big words, glowing words, halves.
function textPane(m) {
  return `<div class="field"><label class="label" for="draft">The clip as text</label><textarea id="draft" class="mono" rows="16" spellcheck="false" data-in="draft"${liveJob(m.id) ? " disabled" : ""}>${esc(draftOf(m))}</textarea></div>
    <div class="row">${btn("Back to the controls", "textMode")}${btn("Open in your text editor", "openEditor")}</div>`;
}
ON.textMode = () => (S.textMode = !S.textMode);
IN.draft = (t) => change(pickedClip(), () => t.value);
ON.openEditor = async () => {
  const id = pickedClip().id;
  if (await saveDraft(id)) act({ do: "meme-edit", key: id }, "Opened in your text editor");
};

// ---------- the bottom row ----------
const EDITORS = ["meme-open-capcut", "meme-open-palmier"]; // jobs that hand the edited clip to another app
// The last try, if it failed and the clip hasn't been changed since.
const failedTry = (m) => {
  const last = jobsFor(m.id)[0];
  return last && !last.running && !last.ok && !last.canceled && Date.parse(last.ended) > m.modified / 1e6 && ["memes", "meme-revise", ...EDITORS].includes(last.kind) ? last : null;
};
function clipActions(m, p) {
  const job = liveJob(m.id), last = failedTry(m);
  const range = m.clip && !m.missing_recording;
  return `${last ? `<div class="panel pad bad" role="alert"><b>${last.kind === "memes" ? "The video wasn't made" : EDITORS.includes(last.kind) ? "It didn't open in the other editor" : "The AI couldn't change this clip"}</b><span>${esc(trouble(last).why)}</span><div class="row">${trouble(last).fix}${btn("Show details", "log", { cls: "link", v: last.id })}</div></div>` : ""}
    <div class="foot"><div class="row">${job ? `<div class="grow stack tight"><b>${job.kind === "memes" ? "Making the video" : EDITORS.includes(job.kind) ? "Getting it ready for the other editor" : "The AI is changing this clip"}</b><span class="sub">${left(job)}</span>${bar(job)}</div>${btn("Stop", "stop", { v: job.id })}`
      : btn(m.status === "rendered" ? "Make the video again" : "Make the video", "make", { cls: "primary grow", v: m.id, off: !!m.missing_recording })}
      ${more("clip", [
        !S.textMode && ["Edit as text", "textMode"],
        range && ["Open in CapCut with its edits", "openEdited", "meme-open-capcut"], range && ["Open in Palmier Pro with its edits", "openEdited", "meme-open-palmier"],
        range && ["Open the raw clip in CapCut", "tool", "open-capcut"], range && ["Open the raw clip in Palmier Pro", "tool", "palmier"],
        !m.parts && p.memes.length > 1 && ["Join with other clips", "joinStart", m.id],
        range && ["Show in Finder", "reveal", m.clip],
        ["Delete clip", "deleteClip", m.id, { danger: true }],
      ])}</div>
    <p class="sub">${m.missing_recording ? "The recording isn't on this Mac, so the video can't be made here. Your changes still save." : "Changes save as you go. The next clip opens while this one is made."}</p></div>`;
}

const lateCue = (m) => Draft.late(draftOf(m))[0];
const lateWords = (c) => (/^[mf]$/.test(c.kind) ? `“${c.value}”` : ({ sfx: "That sound", reaction: "That reaction", text: "That text", edit: "Those words" }[c.kind] || "That cue"));
ON.make = async (t) => {
  const p = currentProject(), m = p.memes.find((x) => x.id === t.dataset.v);
  const late = lateCue(m);
  if (late) return S.editTab = "sound", S.textMode = false, toast(`${lateWords(late)} starts after the video ends. Move it or remove it.`, { bad: true });
  pauseMedia();
  if (!await saveDraft(m.id) || !await act({ do: "meme-render", key: m.id }, "")) return;
  const list = editList(p), at = list.findIndex((x) => x.id === m.id);
  const next = [...list.slice(at + 1), ...list.slice(0, at)].find((x) => !liveJob(x.id));
  toast(next ? "Making the video. Here is the next clip." : "Making the video.");
  if (next) S.picked.edit = next.id, S.editTab = "caption", S.textMode = false;
  render();
};
ON.makeAll = async (t) => {
  const saved = await Promise.all(Object.keys(edits).map((id) => saveDraft(id)));
  if (saved.includes(false)) return; // saveDraft said why; rendering now would use the old version
  const p = currentProject(), bad = p.memes.find(lateCue);
  if (bad) {
    const late = lateCue(bad);
    return S.picked.edit = bad.id, S.editTab = "sound", S.textMode = false, toast(`${lateWords(late)} starts after the video ends. Move it or remove it.`, { bad: true }), render();
  }
  act({ do: "memes", key: t.dataset.v }, "Making all videos");
};
ON.tool = (t) => {
  const m = pickedClip(), time = Draft.timing(draftOf(m));
  if (time) act({ do: t.dataset.v, key: m.clip, text: JSON.stringify({ t: time.start, end: time.end, preset: Draft.fields(draftOf(m)).cc || "" }) });
};
ON.openEdited = (t) => {
  const m = pickedClip();
  act({ do: t.dataset.v, key: m.id, text: JSON.stringify({ draft: draftOf(m) }) }, "Getting it ready. The other app opens when it's done.");
};
ON.joinStart = (t) => (S.joining = [t.dataset.v]);
ON.joinStop = () => (S.joining = null);
ON.joinPick = (t) => {
  const id = t.dataset.v, at = S.joining.indexOf(id);
  if (at >= 0) return S.joining.splice(at, 1);
  if (S.data.memes.find((m) => m.id === id)?.parts) return toast("That one is already a joined clip", { bad: true });
  S.joining.push(id);
};
ON.joinNow = async () => {
  try {
    const id = (await post({ do: "meme-merge", key: S.joining[0], text: JSON.stringify(S.joining) })).match(/^made (\S+)/)?.[1];
    S.joining = null;
    await poll();
    if (id) S.picked.edit = id.replace(/:$/, "");
    toast("Joined. Make the video to see it.");
  } catch (e) {
    toast(sentence(e.message), { bad: true });
  }
  render();
};
ON.deleteClip = (t) => {
  const m = S.data.memes.find((x) => x.id === t.dataset.v);
  pauseMedia();
  saveDraft(m.id); // Undo brings the clip back with its last change
  deleteSoon(m.id, `“${clipName(m)}”`, () => {
    clearTimeout(edits[m.id]?.timer);
    delete edits[m.id];
    return act({ do: "meme-delete", key: m.id }, "");
  });
};
