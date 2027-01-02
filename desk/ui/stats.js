// Stats: how posted videos are doing. ST.report also feeds the views on every Posted step.
"use strict";

const ST = { report: null, error: "", loading: false, sort: "views", reverse: true, curve: null, group: "kind", metric: "views" };
const ST_FIELDS = [
  ["name", "Video"], ["platform", "Platform"], ["privacy", "Visibility"], ["age_hours", "Age"],
  ["views", "Views"], ["views_24h", "First day"], ["views_72h", "3 days"], ["views_7d", "7 days"],
  ["likes", "Likes"], ["comments", "Comments"], ["shares", "Shares"], ["source", "Source"],
];
const ST_GROUPS = { kind: "Format", voice: "Voice", speed: "Speed", words: "Word count", duration_s: "Length", score_band: "AI score", title_pattern: "YouTube title pattern" };
const ST_KINDS = { meme: "Clips", story: "Stories", leet: "LeetCode" };
const ST_METRICS = { views: "Views", engaged_views: "Engaged views", avg_view_pct: "Average viewed", kept_3s: "Watched past 3 seconds" };

async function loadStats() {
  if (ST.loading) return;
  ST.loading = true;
  ST.error = "";
  try {
    ST.report = JSON.parse(await post({ do: "stats" }));
  } catch (error) {
    ST.error = sentence(error.message);
  } finally {
    ST.loading = false;
    render();
  }
}

function statsName(row) {
  return row.hook || row.caption || row.title || row.youtube_title || row.item_id;
}

function statsNumber(key, value) {
  if (value == null || value === "") return "";
  if (key === "avg_view_pct") return value.toFixed(1) + "%";
  if (key === "kept_3s") return (100 * value).toFixed(1) + "%";
  if (key === "age_days") return value + "d";
  if (key === "age_hours") return value < 48 ? count(Math.round(value), "hour") : count(Math.round(value / 24), "day");
  if (key === "duration_s" || key === "avg_view_seconds") return value.toFixed(1) + "s";
  if (typeof value === "number") return Math.round(value).toLocaleString();
  return String(value);
}

function retentionChart(row) {
  const max = Math.max(1, ...row.retention.map((p) => p[1]));
  const y = (watch) => 100 - 90 * watch / max;
  const coords = row.retention.map(([ratio, watch]) => `${(20 + 460 * ratio).toFixed(2)},${y(watch).toFixed(2)}`).join(" ");
  return `<svg viewBox="0 0 510 120" role="img" aria-label="Audience watch ratio from start to end">
    <line class="retention-guide" x1="20" y1="${y(1)}" x2="480" y2="${y(1)}"/>
    <polyline class="retention-line" points="${coords}"/>
    <text x="488" y="${y(1) + 3}">100%</text>
    <text x="20" y="117">0s</text><text x="480" y="117" text-anchor="end">${statsNumber("duration_s", row.duration_s)}</text>
  </svg>`;
}

function statsBars(title, items, empty) {
  const max = Math.max(1e-9, ...items.map((item) => item.value));
  return `<section class="stats-chart"><h3>${title}</h3>
    ${items.length ? `<ul>${items.map(({ name, value, detail }) => `<li>
      <span class="stats-bar-label">${esc(name)}${detail ? ` <small>${esc(detail)}</small>` : ""}</span>
      <b>${statsNumber(ST.metric, value)}</b>
      <span class="stats-bar-track" aria-hidden="true"><i style="width:${100 * value / max}%"></i></span>
    </li>`).join("")}</ul>` : `<p>${empty}</p>`}</section>`;
}

function dueTable(due) {
  if (!due?.length) return `<p class="sub">Every video's first day, 3 day and 7 day views are saved.</p>`;
  return `<div class="stats-table"><table><thead><tr><th>Video</th><th>On</th><th>Posted</th><th>Views to save</th><th></th></tr></thead>
    <tbody>${due.map((row) => `<tr${row.overdue ? ' class="warn"' : ""}><th scope="row">${esc(row.item_id)}</th><td>${esc(PLATFORMS[row.platform]?.name || row.platform)}</td>
    <td>${statsNumber("age_hours", row.age_hours)} ago</td><td>${esc({ "24h": "First day", "72h": "3 days", "7d": "7 days" }[row.snapshot] || row.snapshot)}</td>
    <td>${row.overdue ? "Late" : "Now"}</td></tr>`).join("")}</tbody></table></div>`;
}

const STATS_NUMBERS = [["views", "Views"], ["likes", "Likes"], ["comments", "Comments"], ["shares", "Shares"], ["saves", "Saves"], ["reach", "Reach"], ["avg_view_seconds", "Average seconds watched"]];
function statsEntryForm() {
  return `<form class="stats-entry" id="stats-entry">
    <p class="sub">For videos Storydesk can't read by itself. Copy the numbers from the TikTok or Instagram app.</p>
    <label class="field">Video name<input name="item_id" required autocomplete="off"></label>
    <label class="field">Where<select name="platform"><option value="instagram">Instagram</option><option value="tiktok">TikTok</option><option value="youtube">YouTube</option></select></label>
    <label class="field">When it went public<input name="public_at" type="datetime-local"></label>
    ${STATS_NUMBERS.map(([key, label]) => `<label class="field">${label}<input name="${key}" type="number" min="0"${key === "avg_view_seconds" ? ' step="0.1"' : ""}></label>`).join("")}
    <button class="btn primary" type="submit">Save numbers</button>
    <label class="field full">Or paste a table (CSV)<textarea name="csv" rows="3" placeholder="item_id,platform,views,likes,comments,shares,saves,reach,public_at"></textarea></label>
    ${btn("Import the table", "statsImport")}
  </form>`;
}

SCREENS.stats = () => {
  const data = ST.report, pulling = S.data.jobs.find((j) => j.running && j.kind === "stats-pull");
  const rows = (data?.rows || []).filter((r) => matches(statsName(r), r.account, r.item_id, r.kind, r.platform));
  const sortValue = (r) => ST.sort === "name" ? statsName(r) : r[ST.sort];
  rows.sort((a, b) => {
    const x = sortValue(a), y = sortValue(b);
    if (x == null || y == null) return Number(x == null) - Number(y == null);
    return (typeof x === "number" ? x - y : String(x).localeCompare(String(y))) * (ST.reverse ? -1 : 1);
  });
  const groupBars = (data?.groups?.[ST.group] || []).filter((g) => Number.isFinite(g[ST.metric]))
    .map((g) => ({ name: ST_KINDS[g.label] || g.label, value: g[ST.metric], detail: count(g.n, "video") }));
  const videoBars = rows.filter((r) => r.privacy === "public" && Number.isFinite(r[ST.metric]))
    .sort((a, b) => b[ST.metric] - a[ST.metric]).slice(0, 5)
    .map((r) => ({ name: statsName(r), detail: PLATFORMS[r.platform]?.name || r.platform, value: r[ST.metric] }));
  const fields = ST_FIELDS.filter(([key], i) => i < 3 || rows.some((r) => r[key] != null && r[key] !== "")); // no empty columns
  const table = rows.map((r) => {
    const retention = r.retention?.length > 0;
    const name = esc(statsName(r));
    const curveKey = `${r.item_id}:${r.platform}`;
    return `<tr data-k="${esc(curveKey)}"${r.privacy && r.privacy !== "public" ? ' class="stats-muted"' : ""}>
      <th scope="row">${retention ? `<button class="stats-video" data-a="statsCurve" data-v="${esc(curveKey)}" aria-expanded="${ST.curve === curveKey}">${name}</button>` : name}</th>
      <td>${esc(PLATFORMS[r.platform]?.name || r.platform || "")}</td><td>${esc(sentence(r.privacy || "") || "Not known")}</td>
      ${fields.slice(3).map(([key]) => `<td>${statsNumber(key, r[key])}</td>`).join("")}</tr>
      ${retention && ST.curve === curveKey ? `<tr data-k="${esc(curveKey)}-curve"><td class="stats-curve" colspan="${fields.length}">How many are still watching ${retentionChart(r)}</td></tr>` : ""}`;
  }).join("");
  const search = data?.rows.length ? `<input id="search" type="search" data-in="search" aria-label="Search videos" placeholder="Search videos" autocomplete="off" value="">` : "";
  return title("Stats", `${search}${btn(pulling ? "Updating" : "Update now", "act", { cls: "primary", v: "stats-pull", off: !!pulling })}`) + `
    ${ST.error ? `<p class="notice" role="alert">${esc(ST.error)}</p>` : ""}
    ${data?.last_pulled ? `<p class="sub">Updated ${ago(data.last_pulled)}.</p>` : ""}
    ${data?.rows.length ? `<div class="row">
        <label class="field">Show${select("stats-metric", Object.entries(ST_METRICS), ST.metric, 'data-in="statsMetric"')}</label>
        <label class="field">Compare by${select("stats-group", Object.entries(ST_GROUPS), ST.group, 'data-in="statsGroup"')}</label></div>
      <div class="stats-charts">
        ${statsBars("Top public videos", videoBars, "No public videos have this number yet.")}
        ${statsBars("Average for public videos", groupBars, "Nothing to compare yet.")}
      </div>
      <div class="stats-table"><table><thead><tr>${fields.map(([key, label]) =>
        `<th scope="col" aria-sort="${key !== ST.sort ? "none" : ST.reverse ? "descending" : "ascending"}">
          <button data-a="statsSort" data-v="${key}">${label}${key === ST.sort ? ST.reverse ? " ↓" : " ↑" : ""}</button></th>`).join("")}
      </tr></thead><tbody>${table || `<tr><td colspan="${fields.length}">No video matches that.</td></tr>`}</tbody></table></div>
      ${rows.some((r) => r.platform === "youtube" && r.privacy === "public" && r.analytics_status === "unavailable") ?
        `<div class="row"><p class="sub">YouTube isn't sharing watch time. Signing in again turns it on.</p>${go("settings", "Open Settings")}</div>` : ""}` :
      ST.loading || !data && !ST.error ? '<p class="sub">Getting your numbers</p>' : empty("No numbers yet", "Post a video and its views show up here.")}
    <details class="fold"><summary>Add numbers by hand</summary>${statsEntryForm()}</details>
    <details class="fold"><summary>Views still to save${data?.due?.length ? ` (${data.due.length})` : ""}</summary>${dueTable(data?.due)}</details>`;
};
IN.statsMetric = (t) => (ST.metric = t.value);
IN.statsGroup = (t) => (ST.group = t.value);
ON.statsSort = (t) => {
  ST.reverse = ST.sort === t.dataset.v ? !ST.reverse : t.dataset.v !== "name";
  ST.sort = t.dataset.v;
};
ON.statsCurve = (t) => (ST.curve = ST.curve === t.dataset.v ? null : t.dataset.v);

document.addEventListener("submit", async (event) => {
  if (event.target.id !== "stats-entry") return;
  event.preventDefault();
  const form = event.target, field = (name) => form.elements[name].value;
  const numbers = Object.fromEntries(STATS_NUMBERS.map(([key]) => [key, field(key) === "" ? null : Number(field(key))]));
  const at = field("public_at");
  if (await act({ do: "stats-enter", text: JSON.stringify({ item_id: field("item_id").trim(), platform: field("platform"),
    public_at: at ? new Date(at).toISOString() : "", ...numbers }) }, "Saved the numbers")) loadStats();
});
ON.statsImport = async () => {
  if (await act({ do: "stats-import", text: $("#stats-entry textarea").value }, "Imported the table")) loadStats();
};
