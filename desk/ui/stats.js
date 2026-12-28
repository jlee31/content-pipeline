"use strict";

const ST = { report: null, error: "", loading: false, sort: "views", reverse: true, curve: null, group: "kind", metric: "views" };
const ST_FIELDS = [
  ["name", "Video"], ["platform", "Platform"], ["privacy", "Visibility"], ["age_hours", "Age"],
  ["views", "Views"], ["views_24h", "24h"], ["views_72h", "72h"], ["views_7d", "7d"],
  ["likes", "Likes"], ["comments", "Comments"], ["shares", "Shares"], ["source", "Source"],
];
const ST_GROUPS = { kind: "Format", voice: "Voice", speed: "Speed", words: "Word count", duration_s: "Length", score_band: "Rubric score", title_pattern: "YouTube title pattern" };
const ST_METRICS = { views: "Views", engaged_views: "Engaged views", avg_view_pct: "Average viewed", kept_3s: "3s watch ratio" };

async function loadStats() {
  if (ST.loading) return;
  ST.loading = true;
  ST.error = "";
  try {
    const response = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ do: "stats" }) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    ST.report = JSON.parse(data.message);
  } catch (error) {
    ST.error = error.message;
  } finally {
    ST.loading = false;
    if (S.tab === "stats") render();
  }
}

function statsName(row) {
  return row.hook || row.caption || row.title || row.youtube_title || row.item_id;
}

function statsNumber(key, value) {
  if (value == null || value === "") return "—";
  if (key === "avg_view_pct") return value.toFixed(1) + "%";
  if (key === "kept_3s") return (100 * value).toFixed(1) + "%";
  if (key === "age_days") return value + "d";
  if (key === "age_hours") return value.toFixed(1) + "h";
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
  if (!due?.length) return `<p class="stats-due-empty">No 24h, 72h or 7d snapshots are due.</p>`;
  return `<div class="stats-table stats-due"><table><thead><tr>
    <th>Due snapshots</th><th>Platform</th><th>Age</th><th>Bucket</th><th>State</th>
  </tr></thead><tbody>${due.map((row) => `<tr class="${row.overdue ? "stats-overdue" : ""}">
    <th scope="row">${esc(row.item_id)}</th><td>${esc(row.platform)}</td>
    <td>${statsNumber("age_hours", row.age_hours)}</td><td>${esc(row.snapshot)}</td>
    <td>${row.overdue ? "overdue" : "due"}</td></tr>`).join("")}</tbody></table></div>`;
}

function statsEntryForm() {
  return `<form class="stats-entry" id="stats-entry">
    <h3>Log Instagram or TikTok numbers</h3>
    <p>Use this when the insights API is unavailable. Age is measured from public time, not upload time.</p>
    <label>Item <input name="item_id" required></label>
    <label>Platform
      <select name="platform"><option>instagram</option><option>tiktok</option><option>youtube</option></select></label>
    <label>Public at <input name="public_at" placeholder="2026-12-20T18:00:00Z"></label>
    <label>Views <input name="views" type="number" min="0"></label>
    <label>Likes <input name="likes" type="number" min="0"></label>
    <label>Comments <input name="comments" type="number" min="0"></label>
    <label>Shares <input name="shares" type="number" min="0"></label>
    <label>Saves <input name="saves" type="number" min="0"></label>
    <label>Reach <input name="reach" type="number" min="0"></label>
    <label>Avg watch s <input name="avg_view_seconds" type="number" min="0" step="0.1"></label>
    <button class="btn primary" type="submit">SAVE STATS</button>
    <label class="stats-csv">CSV import
      <textarea name="csv" rows="3" placeholder="item_id,platform,views,likes,comments,shares,saves,reach,public_at"></textarea></label>
    <button class="btn" type="button" id="stats-import">IMPORT CSV</button>
  </form>`;
}

function renderStats(board) {
  const data = ST.report;
  const rows = (data?.rows || []).filter((r) => matches(statsName(r), r.account, r.item_id, r.kind, r.platform));
  const sortValue = (r) => ST.sort === "name" ? statsName(r) : r[ST.sort];
  rows.sort((a, b) => {
    const x = sortValue(a), y = sortValue(b);
    if (x == null || y == null) return Number(x == null) - Number(y == null);
    return (typeof x === "number" ? x - y : String(x).localeCompare(String(y))) * (ST.reverse ? -1 : 1);
  });
  const groupBars = (data?.groups?.[ST.group] || []).filter((g) => Number.isFinite(g[ST.metric]))
    .map((g) => ({ name: g.label, value: g[ST.metric], detail: `n = ${g.n}` }));
  const videoBars = rows.filter((r) => r.privacy === "public" && Number.isFinite(r[ST.metric]))
    .sort((a, b) => b[ST.metric] - a[ST.metric]).slice(0, 5)
    .map((r) => ({ name: `${statsName(r)} · ${r.platform}`, value: r[ST.metric] }));
  const table = rows.map((r) => {
    const retention = r.retention?.length > 0;
    const name = esc(statsName(r));
    const curveKey = `${r.item_id}:${r.platform}`;
    return `<tr class="${r.privacy && r.privacy !== "public" ? "stats-muted" : ""}">
      <th scope="row">${retention ? `<button class="stats-video" data-stats-curve="${esc(curveKey)}" aria-expanded="${ST.curve === curveKey}">${name}</button>` : name}
        <small>${esc(r.account || r.platform)}${r.content_type === "SHORTS" ? " · Shorts" : ""}</small></th>
      <td>${esc(r.platform || "—")}</td><td>${esc(r.privacy || "Not pulled")}</td>
      ${ST_FIELDS.slice(3).map(([key]) => `<td>${statsNumber(key, r[key])}</td>`).join("")}</tr>
      ${retention && ST.curve === curveKey ? `<tr><td class="stats-curve" colspan="${ST_FIELDS.length}">${retentionChart(r)}</td></tr>` : ""}`;
  }).join("");
  const html = `<section class="stats-panel" aria-label="Video statistics">
    ${ST.error ? `<p class="stats-error" role="alert">${esc(ST.error)}</p>` : ""}
    ${dueTable(data?.due)}
    ${statsEntryForm()}
    ${data?.rows.length ? `<div class="stats-toolbar"><label>Chart metric
      <select id="stats-metric">${Object.entries(ST_METRICS).map(([key, label]) =>
        `<option value="${key}" ${ST.metric === key ? "selected" : ""}>${label}</option>`).join("")}</select></label>
      <label>Group by
      <select id="stats-group">${Object.entries(ST_GROUPS).map(([key, label]) =>
        `<option value="${key}" ${ST.group === key ? "selected" : ""}>${label}</option>`).join("")}</select></label>
      <span>YouTube engaged views count sustained watches. Instagram and TikTok rows use API pulls when available, otherwise manual or CSV entry.</span></div>
      <div class="stats-charts">
        ${statsBars("Top public videos", videoBars, "No public videos have this metric yet.")}
        ${statsBars("Public video averages", groupBars, "No public groups have this metric yet.")}
      </div>
      <div class="stats-table"><table><thead><tr>${ST_FIELDS.map(([key, label]) =>
        `<th scope="col" aria-sort="${key !== ST.sort ? "none" : ST.reverse ? "descending" : "ascending"}">
          <button data-stats-sort="${key}">${label}${key === ST.sort ? ST.reverse ? " ↓" : " ↑" : ""}</button></th>`).join("")}
      </tr></thead><tbody>${table || `<tr><td colspan="${ST_FIELDS.length}">No matching videos.</td></tr>`}</tbody></table></div>
      ${rows.some((r) => r.platform === "youtube" && r.privacy === "public" && r.analytics_status === "unavailable") ?
        "<p>To enable watch metrics, sign in again from YouTube Accounts.</p>" : ""}` :
      `<div class="empty">${ST.loading ? "Loading stats…" : data ? "No linked posts yet." : "Stats unavailable."}</div>`}
  </section>`;
  if (board._html !== html) board.innerHTML = board._html = html;
}

function statsFormNumber(form, name) {
  const value = form.elements[name].value;
  return value === "" ? null : Number(value);
}

async function statsAct(body) {
  const response = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data.message;
}

document.addEventListener("change", (event) => {
  if (event.target.id === "stats-group") ST.group = event.target.value;
  else if (event.target.id === "stats-metric") ST.metric = event.target.value;
  else return;
  renderBoard();
});

document.addEventListener("submit", async (event) => {
  if (event.target.id !== "stats-entry") return;
  event.preventDefault();
  const form = event.target;
  try {
    await statsAct({ do: "stats-enter", text: JSON.stringify({
      item_id: form.elements.item_id.value.trim(),
      platform: form.elements.platform.value,
      public_at: form.elements.public_at.value.trim(),
      views: statsFormNumber(form, "views"),
      likes: statsFormNumber(form, "likes"),
      comments: statsFormNumber(form, "comments"),
      shares: statsFormNumber(form, "shares"),
      saves: statsFormNumber(form, "saves"),
      reach: statsFormNumber(form, "reach"),
      avg_view_seconds: statsFormNumber(form, "avg_view_seconds"),
    }) });
    await loadStats();
  } catch (error) {
    ST.error = error.message;
    renderBoard();
  }
});

document.addEventListener("click", async (event) => {
  if (event.target.id !== "stats-import") return;
  const csv = document.querySelector("#stats-entry textarea[name=csv]")?.value || "";
  try {
    await statsAct({ do: "stats-import", text: csv });
    await loadStats();
  } catch (error) {
    ST.error = error.message;
    renderBoard();
  }
});
