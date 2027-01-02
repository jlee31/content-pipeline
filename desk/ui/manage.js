// Activity: what Storydesk is doing, and what needs a person. Settings: accounts, the AI helper and the look.
"use strict";

// ---------- job names ----------
function jobThing(j) {
  const m = S.data.memes.find((x) => x.id === j.key), s = S.data.stories.find((x) => x.key === j.key), l = S.data.leets.find((x) => x.slug === j.key);
  if (m) return { name: `“${clipName(m)}”`, go: `data-a="findClip" data-v="${esc(m.id)}"` };
  if (s) return { name: `“${s.hook || s.key}”`, go: `data-a="tab" data-v="stories"` };
  if (l) return { name: `“${l.title}”`, go: `data-a="tab" data-v="leet"` };
  const f = S.data.footage.find((x) => x.file === j.key), p = S.data.projects.find((x) => x.slug === (f?.project || j.key));
  if (p) return { name: p.name, go: `data-a="project" data-v="${esc(p.slug)}" data-step="${["scan", "find"].includes(j.kind) ? "moments" : ["memes", "flag-edit"].includes(j.kind) ? "post" : "edit"}"` };
  return { name: f ? recordingName(f.name) : "", go: "" };
}
const DOING = { scan: ["Finding moments in", "Found moments in"], find: ["Looking through", "Looked through"], automemes: ["Choosing clips from", "Chose clips from"], "flag-edit": ["Making one short from", "Made one short from"],
  cuts: ["Exporting raw clips from", "Exported raw clips from"], memes: ["Making", "Made"], "meme-revise": ["Changing", "Changed"], draft: ["Writing", "Wrote"], leet: ["Making", "Made"],
  upload: ["Uploading", "Uploaded"], posted: ["Marking as posted", "Marked as posted"], stage: ["Getting ready", "Got ready"], palmier: ["Sending to Palmier Pro", "Sent to Palmier Pro"],
  studio: ["Working in Shorts Studio on", "Finished in Shorts Studio on"], "meme-open-capcut": ["Opening in CapCut", "Opened in CapCut"], "meme-open-palmier": ["Opening in Palmier Pro", "Opened in Palmier Pro"] };
const PLAIN = { fetch: ["Getting stories from Reddit", "Got stories from Reddit"], batch: ["Making every story video", "Made the story videos"], auto: ["Writing and making stories", "Wrote and made stories"],
  "stats-pull": ["Updating views", "Updated views"], "youtube-login": ["Waiting for you to sign in to YouTube", "Signed in to YouTube"] };
function jobName(j) {
  const past = j.running ? 0 : 1;
  if (PLAIN[j.kind]) return PLAIN[j.kind][past];
  if (j.kind === "posted" && j.title.startsWith("unpost ")) return `${past ? "Forgot" : "Forgetting"} a post of ${jobThing(j).name || esc(j.key)}`;
  if (!DOING[j.kind]) return sentence(j.title);
  return `${DOING[j.kind][past]} ${jobThing(j).name || esc(j.title)}`.trim();
}
const jobDoing = (j) => ({ scan: "Watching your recording", find: `Looking for “${esc(S.data.footage.find((f) => f.file === j.key)?.find_query || "that moment")}”`, automemes: "The AI is choosing clips", "flag-edit": "Making one short from your marks", cuts: "Exporting raw clips" })[j.kind] || esc(jobName(j));

// ---------- Activity ----------
SCREENS.activity = () => {
  const jobs = S.data.jobs;
  const waits = (j) => j.kind === "draft" && !j.lines.length; // scripts are written three at a time
  // a failure needs someone until a later run of the same thing works, or they put it away
  const needs = jobs.filter((j, i) => !j.running && !j.ok && !j.canceled && !S.seen?.has(j.id) && !jobs.slice(0, i).some((n) => n.key === j.key && n.kind === j.kind));
  const accounts = YT_ACCOUNTS.filter(([a]) => ["expired", "signin"].includes(YT.rows[a]?.status) && !needs.some((j) => /signed you out/.test(trouble(j).why)));
  const row = (j, sub, right, extra = "") => `<div class="line" data-k="j${j.id}"><span class="line-text"><b>${esc(j.running || j.ok ? jobName(j) : `Didn't work: ${jobName({ ...j, running: true }).replace(/^./, (c) => c.toLowerCase())}`)}</b><span class="sub">${sub}</span>${extra}</span>${right}</div>`;
  const block = (head, rows) => (rows.length ? `<section class="block"><h2>${head}</h2><div class="panel">${rows.join("")}</div></section>` : "");
  const running = jobs.filter((j) => j.running), done = jobs.filter((j) => !j.running && !needs.includes(j));
  return title("Activity") + `<div class="narrow">` +
    block("Needs you", [
      ...accounts.map(([a, name]) => `<div class="line" data-k="y${a}"><span class="line-text"><b>YouTube signed you out of ${name}</b><span class="sub">Videos can't upload until you sign in again.</span></span>${btn("Sign in again", "ytLogin", { cls: "primary", v: a })}</div>`),
      ...needs.map((j) => row(j, esc(trouble(j).why), `${trouble(j).fix}${jobThing(j).go ? `<button class="btn" type="button" ${jobThing(j).go}>Open</button>` : ""}${btn("Details", "log", { v: j.id })}${btn("Dismiss", "seen", { cls: "quiet", v: j.id })}`)),
    ]) +
    block("Running now", running.filter((j) => !waits(j)).map((j) => row(j, left(j), btn("Details", "log", { cls: "quiet", v: j.id }) + btn("Stop", "stop", { v: j.id }), bar(j)))) +
    block("Waiting", running.filter(waits).map((j) => row(j, "Starts when another script is done", btn("Remove", "stop", { v: j.id })))) +
    block("Finished", done.map((j) => row(j, `${j.canceled ? "You stopped it, " : ""}${ago(j.ended)}`, btn("Details", "log", { cls: "quiet", v: j.id }) + (j.ok && jobThing(j).go ? `<button class="btn" type="button" ${jobThing(j).go}>Open</button>` : "")))) +
    (jobs.length || accounts.length ? "" : empty("Nothing running", "Videos being made, uploads and searches show up here.")) + "</div>";
};
ON.seen = (t) => (S.seen ||= new Set()).add(+t.dataset.v);

// ---------- accounts ----------
const YT_ACCOUNTS = [["gta", "Clips"], ["stories", "Stories"], ["lc", "LeetCode"]];
const YT = { rows: {}, checking: new Set() };
const IG = { status: "", message: "", checking: false };

async function ytCheck(account = "") {
  const accts = account ? [account] : YT_ACCOUNTS.map(([a]) => a);
  accts.forEach((a) => YT.checking.add(a));
  render();
  try {
    for (const row of JSON.parse(await post({ do: "youtube-status", text: account }))) YT.rows[row.account] = row;
  } catch (e) {
    for (const a of accts) YT.rows[a] = { account: a, status: "unknown", message: String(e.message || e) };
  }
  accts.forEach((a) => YT.checking.delete(a));
  render();
}
async function igCheck() {
  IG.checking = true;
  render();
  try {
    Object.assign(IG, JSON.parse(await post({ do: "instagram-status" })));
  } catch (e) {
    Object.assign(IG, { status: "unknown", message: String(e.message || e) });
  }
  IG.checking = false;
  render();
}
function checkAccounts() {
  if (!Object.keys(YT.rows).length && !YT.checking.size) ytCheck();
  if (!IG.status && !IG.checking) igCheck();
}
ON.checkAccounts = () => (ytCheck(), igCheck());
ON.ytLogin = (t) => act({ do: "youtube-login", text: t.dataset.v }, "Finish signing in in your browser");

// ---------- Settings ----------
const SIGN_IN = {
  tiktok: ["Sign in to TikTok", ["Open Terminal in the Storydesk folder.", "Run <code>.venv/bin/python -m storypipe tiktok-auth</code>", "Approve Storydesk in the browser window that opens."]],
  instagram: ["Sign in to Instagram", ["Make a new access token, following the Instagram steps in the README.", "Put it after <code>IG_ACCESS_TOKEN=</code> in the .env file in the Storydesk folder.", "Come back here and choose Check again."]],
};
ON.signInHelp = (t) => {
  const [name, list] = SIGN_IN[t.dataset.v];
  show(`<h2>${name}</h2><ol class="parts">${list.map((x) => `<li>${x}</li>`).join("")}</ol>`);
};
const HELPERS = [["claude", "Claude"], ["codex", "Codex"], ["openrouter", "OpenRouter"]];
SCREENS.settings = () => {
  const signingIn = (a) => !!liveJob("youtube-" + a);
  const state = (checking, status, message) => (checking ? '<span class="sub">Checking</span>' : status === "connected" ? '<b class="ok">Signed in</b>' : status === "unknown" ? `<span class="sub" title="${esc(message)}">Couldn't check</span>` : "");
  const line = (left, name, sub, right) => `<div class="line">${left}<span class="line-text"><b>${name}</b><span class="sub">${sub}</span></span>${right}</div>`;
  const setting = (name, sub, control) => `<label class="line"><span class="line-text"><b>${name}</b>${sub ? `<span class="sub">${sub}</span>` : ""}</span>${control}</label>`;
  const helper = (S.data.llm || "").split(":")[0] || "claude";
  const sounds = S.data.trending || [];
  return title("Settings") + `<div class="narrow">
    <section class="block"><div class="row"><h2 class="grow">Accounts</h2>${btn("Check again", "checkAccounts", { cls: "link", off: YT.checking.size > 0 || IG.checking })}</div><div class="panel">
      ${YT_ACCOUNTS.map(([a, name]) => {
        const row = YT.rows[a], out = row && ["expired", "signin"].includes(row.status);
        return line(platformIcon("youtube"), `YouTube for ${name}`, signingIn(a) ? "Finish signing in in your browser" : out ? "Signed out. Videos can't upload until you sign in again." : postingTo("youtube").note,
          state(YT.checking.has(a), row?.status, row?.message) + (signingIn(a) ? "" : btn(out ? "Sign in again" : "Switch account", "ytLogin", { cls: out ? "primary" : "quiet", v: a })));
      }).join("")}
      ${line(platformIcon("tiktok"), "TikTok", postingTo("tiktok").note, btn("How to sign in", "signInHelp", { cls: "quiet", v: "tiktok" }))}
      ${line(platformIcon("instagram"), "Instagram", IG.status === "signin" ? "Signed out. Videos can't upload until you sign in again." : postingTo("instagram").note, state(IG.checking, IG.status, IG.message) + (IG.status === "signin" ? btn("How to sign in", "signInHelp", { cls: "primary", v: "instagram" }) : ""))}</div></section>
    <section class="block"><h2>Making clips</h2><div class="panel">
      ${setting("AI helper", "Finds moments and writes captions. OpenRouter charges for each use.", select("helper", HELPERS, helper, 'data-in="helper"'))}
      ${setting("Hide moments scoring under", "Lower shows more moments, higher shows only the best.", `<input type="number" min="0" max="100" step="1" data-in="floor" value="${esc(S.floor)}">`)}
      ${line("", "Sound effects", sounds.length ? `${count(sounds.length, "sound")} to add in Edit.` : "None yet. Put sounds in this folder to add them in Edit.", btn(sounds.length ? "Show them in Finder" : "Show the folder", "reveal", { v: sounds[0]?.file || "assets/soundeffects" }))}</div></section>
    <section class="block"><h2>Look and sound</h2><div class="panel">
      ${setting("Brightness", "", select("theme", [["dark", "Dark"], ["light", "Light"]], store.get("theme", "dark"), 'data-in="theme"'))}
      ${setting("Main color", "", select("main-color", COLORS.map((c) => [c, sentence(c)]), store.get("mainColor", "cyan"), 'data-in="mainColor"'))}
      ${setting("Sounds", "Play one when a video or search finishes or fails.", `<input type="checkbox" data-in="sfx"${SFX.on ? " checked" : ""}>`)}</div></section>
    <section class="block"><h2>Testing</h2><div class="panel">${line("", "Compare two AI versions", "Watch clips without knowing which tool made them, and vote on each one.", `<button class="btn" type="button" data-blind-open>Start</button>`)}</div></section>
    <p class="sub">Storydesk ${esc(S.data.version || "")}</p></div>`;
};
IN.helper = async (t) => {
  if (!await act({ do: "llm", text: t.value }, `The AI helper is now ${HELPERS.find(([v]) => v === t.value)[1]}`)) t.value = (S.data.llm || "").split(":")[0] || "claude";
};
IN.floor = (t) => {
  if (!/^\d+$/.test(t.value) || +t.value > 100) return;
  S.floor = t.value;
  store.set("clipFloor", t.value);
};
IN.theme = (t) => (store.set("theme", t.value), applyLook());
IN.mainColor = (t) => (store.set("mainColor", t.value), applyLook());
IN.sfx = () => SFX.toggle();
