// Step 3, Post, and step 4, Posted. Clips, Stories and LeetCode share both: poster() describes any of them.
"use strict";

// Platform marks from Simple Icons (CC0).
const PLATFORMS = {
  youtube: { name: "YouTube", path: "M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z" },
  tiktok: { name: "TikTok", path: "M12.525.02c1.31-.02 2.61-.01 3.91-.02.08 1.53.63 3.09 1.75 4.17 1.12 1.11 2.7 1.62 4.24 1.79v4.03c-1.44-.05-2.89-.35-4.2-.97-.57-.26-1.1-.59-1.62-.93-.01 2.92.01 5.84-.02 8.75-.08 1.4-.54 2.79-1.35 3.94-1.31 1.92-3.58 3.17-5.91 3.21-1.43.08-2.86-.31-4.08-1.03-2.02-1.19-3.44-3.37-3.65-5.71-.02-.5-.03-1-.01-1.49.18-1.9 1.12-3.72 2.58-4.96 1.66-1.44 3.98-2.13 6.15-1.72.02 1.48-.04 2.96-.04 4.44-.99-.32-2.15-.23-3.02.37-.63.41-1.11 1.04-1.36 1.75-.21.51-.15 1.07-.14 1.61.24 1.64 1.82 3.02 3.5 2.87 1.12-.01 2.19-.66 2.77-1.61.19-.33.4-.67.41-1.06.1-1.79.06-3.57.07-5.36.01-4.03-.01-8.05.02-12.07z" },
  instagram: { name: "Instagram", path: "M7.0301.084c-1.2768.0602-2.1487.264-2.911.5634-.7888.3075-1.4575.72-2.1228 1.3877-.6652.6677-1.075 1.3368-1.3802 2.127-.2954.7638-.4956 1.6365-.552 2.914-.0564 1.2775-.0689 1.6882-.0626 4.947.0062 3.2586.0206 3.6671.0825 4.9473.061 1.2765.264 2.1482.5635 2.9107.308.7889.72 1.4573 1.388 2.1228.6679.6655 1.3365 1.0743 2.1285 1.38.7632.295 1.6361.4961 2.9134.552 1.2773.056 1.6884.069 4.9462.0627 3.2578-.0062 3.668-.0207 4.9478-.0814 1.28-.0607 2.147-.2652 2.9098-.5633.7889-.3086 1.4578-.72 2.1228-1.3881.665-.6682 1.0745-1.3378 1.3795-2.1284.2957-.7632.4966-1.636.552-2.9124.056-1.2809.0692-1.6898.063-4.948-.0063-3.2583-.021-3.6668-.0817-4.9465-.0607-1.2797-.264-2.1487-.5633-2.9117-.3084-.7889-.72-1.4568-1.3876-2.1228C21.2982 1.33 20.628.9208 19.8378.6165 19.074.321 18.2017.1197 16.9244.0645 15.6471.0093 15.236-.005 11.977.0014 8.718.0076 8.31.0215 7.0301.0839m.1402 21.6932c-1.17-.0509-1.8053-.2453-2.2287-.408-.5606-.216-.96-.4771-1.3819-.895-.422-.4178-.6811-.8186-.9-1.378-.1644-.4234-.3624-1.058-.4171-2.228-.0595-1.2645-.072-1.6442-.079-4.848-.007-3.2037.0053-3.583.0607-4.848.05-1.169.2456-1.805.408-2.2282.216-.5613.4762-.96.895-1.3816.4188-.4217.8184-.6814 1.3783-.9003.423-.1651 1.0575-.3614 2.227-.4171 1.2655-.06 1.6447-.072 4.848-.079 3.2033-.007 3.5835.005 4.8495.0608 1.169.0508 1.8053.2445 2.228.408.5608.216.96.4754 1.3816.895.4217.4194.6816.8176.9005 1.3787.1653.4217.3617 1.056.4169 2.2263.0602 1.2655.0739 1.645.0796 4.848.0058 3.203-.0055 3.5834-.061 4.848-.051 1.17-.245 1.8055-.408 2.2294-.216.5604-.4763.96-.8954 1.3814-.419.4215-.8181.6811-1.3783.9-.4224.1649-1.0577.3617-2.2262.4174-1.2656.0595-1.6448.072-4.8493.079-3.2045.007-3.5825-.006-4.848-.0608M16.953 5.5864A1.44 1.44 0 1 0 18.39 4.144a1.44 1.44 0 0 0-1.437 1.4424M5.8385 12.012c.0067 3.4032 2.7706 6.1557 6.173 6.1493 3.4026-.0065 6.157-2.7701 6.1506-6.1733-.0065-3.4032-2.771-6.1565-6.174-6.1498-3.403.0067-6.156 2.771-6.1496 6.1738M8 12.0077a4 4 0 1 1 4.008 3.9921A3.9996 3.9996 0 0 1 8 12.0077" },
};
const platformIcon = (p, size = 28) => `<svg class="logo" aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="currentColor"><path d="${PLATFORMS[p].path}"/></svg>`;

// What pressing each button really does, from config.yaml's publish: block.
function postingTo(p) {
  const c = S.data.publish || {};
  if (p === "youtube") {
    if (c.youtube_privacy === "public") return { note: "Goes public right away.", verb: "Post", live: true };
    return { note: `Uploads as ${c.youtube_privacy || "private"}. You make it public in YouTube Studio.`, verb: "Upload" };
  }
  if (p === "tiktok") {
    if (c.tiktok_mode === "inbox") return { note: "Lands in your TikTok inbox as a draft.", verb: "Send draft" };
    if (c.tiktok_privacy === "PUBLIC_TO_EVERYONE") return { note: "Goes public right away.", verb: "Post", live: true };
    return { note: "Posts so only you can see it. You make it public in TikTok.", verb: "Upload" };
  }
  return { note: "Goes public right away.", verb: "Post", live: true };
}

const ACTS = {
  meme: { upload: "meme-upload", posted: "meme-posted", hand: "meme-hand-post", unpost: "meme-unpost" },
  story: { upload: "upload", posted: "posted", hand: "hand-post", unpost: "unpost" },
  leet: { upload: "leet-upload" },
};
function poster(kind, x) {
  const id = x.id || x.slug, track = S.data.tracking?.items?.[id] || {};
  return { kind, id, key: kind === "meme" ? x.id : kind === "story" ? x.key : x.slug, name: kind === "meme" ? clipName(x) : kind === "story" ? x.hook || x.key : x.title,
    video: x.video, thumb: x.thumb, modified: x.modified, seconds: kind === "story" ? x.rendered : x.seconds, status: x.status,
    recorded: track.recorded || x.recorded || [], posts: track.posts || {}, details: x.details_missing, source: x };
}
const ytAccount = (key) => (S.data.stories.some((s) => s.key === key) ? "stories" : S.data.leets.some((l) => l.slug === key) ? "lc" : "gta");

// ---------- Post ----------
const pickedPost = (items) => items.find((x) => x.key === S.picked.post) || items[0];
let posting = null; // the video on the Post screen, for its buttons

function postStep(p) {
  const items = p.memes.filter((m) => m.status === "rendered").sort((a, b) => b.modified - a.modified).map((m) => poster("meme", m));
  if (!items.length) {
    return p.drafts ? empty("Nothing to post yet", "Finished videos show up here. You have clips waiting in Edit.", btn("Edit clips", "step", { cls: "primary", v: "edit" }))
      : p.posted ? empty("Everything is posted", "See how your videos are doing.", btn("See your videos", "step", { cls: "primary", v: "posted" }))
      : empty("Nothing to post yet", "Finished videos show up here. Start by picking a moment.", btn("Go to Moments", "step", { cls: "primary", v: "moments" }));
  }
  const cur = pickedPost(items), m = cur.source;
  return postView(items, cur, {
    change: btn("Change this video", "changeVideo", { v: m.id }),
    menu: [["Make the video again", "remake", m.id, { off: !!m.missing_recording || !!liveJob(m.id) }], ["Show in Finder", "reveal", m.video],
      items.length > 1 && p.slug !== UNSORTED && ["Mark all as posted", "postedAll", p.slug], ["Delete video and clip", "deleteClip", m.id, { danger: true }]],
  });
}

function postView(items, cur, { change = "", menu = [], below = "" }) {
  posting = cur;
  const job = liveJob(cur.key), last = jobsFor(cur.key).find((j) => j.kind === "upload");
  const failed = !job && last && !last.ok && !last.canceled ? last : null;
  const to = S.sending?.key === cur.key ? S.sending.platform : null;
  const canLog = !!ACTS[cur.kind].hand;
  return `<div class="cols edit"><section class="col-list"><h2>Ready to post</h2><ul class="items">${items.map((x) => listItem({ k: x.key, a: "postPick", v: x.key, on: x.key === cur.key, tall: true,
      img: x.thumb ? file(x.thumb, x.modified) : "", name: x.name, sub: liveJob(x.key) ? "Working on it" : x.recorded.length ? `On ${x.recorded.map((p) => PLATFORMS[p]?.name || p).join(", ")}` : x.seconds ? hms(x.seconds) : "" })).join("")}</ul></section>
    <section class="col-phone"><video id="player" class="${cur.kind === "leet" ? "wide" : "phone"}" data-k="v-${esc(cur.key)}" src="${esc(file(cur.video, cur.modified))}" ${cur.thumb ? `poster="${esc(file(cur.thumb, cur.modified))}"` : ""} controls preload="metadata" playsinline></video></section>
    <section class="col"><h2>Where to post</h2>
      ${failed ? `<div class="panel pad bad" role="alert"><b>${to ? `It didn't get to ${PLATFORMS[to].name}` : "The last upload didn't work"}</b><span>${esc(trouble(failed).why)}</span>
        <div class="row">${trouble(failed).fix}${btn("Show details", "log", { cls: "link", v: failed.id })}</div></div>` : ""}
      <div class="panel">${Object.entries(PLATFORMS).map(([p, { name }]) => {
        const { note, verb } = postingTo(p), done = cur.recorded.includes(p), going = job?.kind === "upload" && to === p, link = postLink(cur, p);
        return `<div class="line" data-k="${p}">${platformIcon(p)}<span class="line-text"><b>${name}</b><span class="sub">${done ? "Done" : note}</span>${going ? bar(job) : ""}</span>
          ${done ? (link ? `<a class="btn" href="${esc(link)}" target="_blank" rel="noreferrer">Open</a>` : `<span class="ok">${icon("check")}</span>`)
            : going ? `<b>Uploading</b>` : btn(verb, "upload", { v: p, off: !!job, tip: `${verb} to ${name}` })}</div>`;
      }).join("")}</div>
      ${job && !(job.kind === "upload" && to) ? `<div class="panel pad"><b>${esc(jobName(job))}</b><span class="sub">${left(job)}</span>${bar(job)}${btn("Stop", "stop", { v: job.id })}</div>` : ""}
      <p class="sub">When it's on all three, it moves to Posted and the next one opens.</p>
      <div class="row">${change}${canLog ? btn("I posted it myself", "handOpen") : ""}${more("post", [...unpostItems(cur), ...menu, canLog && ["Mark as posted without a link", "markPosted"]])}</div>
      ${S.hand === cur.key && canLog ? handForm(cur) : ""}${below}</section></div>`;
}
ON.postPick = (t) => {
  pauseMedia();
  S.picked.post = t.dataset.v;
};

function postLink(x, p) {
  const post = x.posts[p] || {}, row = statRows(x.id).find((r) => r.platform === p);
  const id = post.remote_id || post.id || row?.remote_id;
  return post.url || row?.url || (p === "youtube" && id ? `https://www.youtube.com/watch?v=${encodeURIComponent(id)}` : "");
}

ON.upload = async (t) => {
  const p = t.dataset.v, x = posting, { live } = postingTo(p), { name } = PLATFORMS[p];
  if (live && !await ask({ title: `Post to ${name} now?`, text: `“${x.name}” goes public right away.`, ok: `Post to ${name}` })) return;
  S.sending = { key: x.key, platform: p };
  act({ do: ACTS[x.kind].upload, key: x.key, platform: p }, `Sending it to ${name}`);
  render();
};
// A post deleted on the platform: forget it, so the video can be uploaded there again.
const unpostItems = (x) => (ACTS[x.kind].unpost ? x.recorded.filter((p) => PLATFORMS[p]).map((p) => [`I deleted it on ${PLATFORMS[p].name}`, "unpost", `${x.kind}:${p}:${x.key}`]) : []);
ON.unpost = async (t) => {
  const [, kind, platform, key] = t.dataset.v.match(/^(\w+):(\w+):(.*)$/s), { name } = PLATFORMS[platform];
  if (await ask({ title: `Forget the ${name} post?`, text: `Only do this after deleting it on ${name}. Then you can upload the video there again.`, ok: "Forget it", danger: true })) {
    act({ do: ACTS[kind].unpost, key, platform }, `Forgetting the ${name} post`);
  }
};
ON.markPosted = async () => {
  const x = posting;
  if (await ask({ title: "Mark as posted?", text: "Storydesk won't know where it is, so it can't show its views. If you have the link, use “I posted it myself” instead.", ok: "Mark as posted" })) {
    act({ do: ACTS[x.kind].posted, key: x.key }, "Marked as posted");
  }
};
ON.postedAll = async (t) => {
  const p = currentProject();
  const n = p ? p.rendered : S.data.stories.filter((s) => ["rendered", "stale"].includes(s.status)).length + S.data.memes.filter((m) => m.status === "rendered").length;
  if (await ask({ title: `Mark all ${n} as posted?`, text: p ? `Every video in ${p.name} that is ready to post.` : "Every story and clip that is ready to post. Storydesk won't know their links.", ok: "Mark all as posted" })) {
    act({ do: "posted-all", key: t.dataset.v }, "Marking them as posted");
  }
};
ON.changeVideo = (t) => {
  S.changing = S.picked.edit = t.dataset.v;
  S.step = "edit";
  pauseMedia();
};
ON.remake = (t) => act({ do: "meme-render", key: t.dataset.v }, "Making the video again");

// ---------- posted by hand ----------
ON.handOpen = () => (S.hand = S.hand === posting.key ? null : posting.key);
function handForm(x) {
  const d = new Date(); // datetime-local holds local time, so shift before formatting
  const now = new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 13) + ":00";
  const left = Object.keys(PLATFORMS).filter((p) => !x.recorded.includes(p));
  return `<div class="panel pad" data-k="hand">
    <label class="field">Where${select("hand-where", left.map((p) => [p, PLATFORMS[p].name]), left[0])}</label>
    <label class="field">Link or video ID<input id="hand-link" autocomplete="off" placeholder="https://" data-enter="handSave"></label>
    <label class="field">When it went public<input id="hand-at" type="datetime-local" value="${now}"></label>
    <label class="field">Who posted it (optional)<input id="hand-by" autocomplete="off"></label>
    <div class="row">${btn("Save", "handSave", { cls: "primary" })}${btn("Cancel", "handOpen")}</div></div>`;
}
ON.handSave = async () => {
  const link = $("#hand-link").value.trim(), at = $("#hand-at").value;
  if (!link) return $("#hand-link").focus(), toast("Paste the link first", { bad: true });
  const isLink = /^https?:\/\//i.test(link), x = posting;
  if (await act({ do: ACTS[x.kind].hand, key: x.key, platform: $("#hand-where").value, url: isLink ? link : "", remote_id: isLink ? "" : link,
    at: at ? new Date(at).toISOString() : "", by: $("#hand-by").value.trim() }, "Saved")) S.hand = null, render();
};

// ---------- Posted ----------
const statRows = (id) => (ST.report?.rows || []).filter((r) => r.item_id === id);

const postedStep = (p) => postedGrid(p.memes.filter((m) => m.status === "posted").map((m) => ({ ...poster("meme", m), picture: clipPicture(m) })),
  empty("Nothing posted yet", "Once a video is on YouTube, TikTok and Instagram, its views show up here.", p.rendered ? btn("Review and post", "step", { cls: "primary", v: "post" }) : btn("Go to Moments", "step", { cls: "primary", v: "moments" })));

function postedGrid(items, none) {
  if (!items.length) return none;
  for (const x of items) {
    x.rows = statRows(x.id);
    x.views = x.rows.reduce((n, r) => n + (r.views || 0), 0);
    x.at = x.rows.map((r) => r.public_at || r.published_at).filter(Boolean).sort()[0] || Object.values(x.posts).map((p) => p.public_at || p.at).filter(Boolean).sort()[0] || "";
  }
  const byDate = S.postedSort === "new";
  items.sort((a, b) => (byDate ? b.at.localeCompare(a.at) : b.views - a.views) || b.modified - a.modified);
  return `<div class="row"><p class="sub grow">${count(items.length, "video")}, ${count(items.reduce((n, x) => n + x.views, 0), "view")}${ST.report?.last_pulled ? `. Updated ${ago(ST.report.last_pulled)}` : ST.loading ? ". Getting the views" : ""}</p>
      ${select("posted-sort", [["views", "Most views"], ["new", "Newest"]], S.postedSort || "views", 'data-in="postedSort" aria-label="Order" class="slim"')}</div>
    <div class="grid">${items.map((x) => {
      const on = Object.keys(PLATFORMS).filter((p) => x.recorded.includes(p) || x.rows.some((r) => r.platform === p));
      return `<article class="post" data-k="${esc(x.id)}">${picture(x.picture ?? (x.thumb ? file(x.thumb, x.modified) : ""), x.name)}
        <h3 title="${esc(x.name)}">${esc(x.name)}</h3><p><b>${x.rows.length ? `${views(x.views)} ${x.views === 1 ? "view" : "views"} total` : "No views yet"}</b>${x.at ? `<span class="sub">${day(x.at)}</span>` : ""}</p>
        <p class="on">${on.map((p) => {
          const row = x.rows.find((r) => r.platform === p), link = postLink(x, p);
          const text = row?.privacy === "private" ? "Private" : row?.views != null ? views(row.views) : "";
          const inner = `${platformIcon(p, 18)}<span>${text}</span>`, label = `${PLATFORMS[p].name}${text ? ", " + text : ""}`;
          return link ? `<a href="${esc(link)}" target="_blank" rel="noreferrer" aria-label="Open on ${label}" title="Open on ${PLATFORMS[p].name}">${inner}</a>` : `<span class="flat" aria-label="${label}" title="${PLATFORMS[p].name}">${inner}</span>`;
        }).join("")}</p>${unpostItems(x).length ? more("posted-" + x.id, unpostItems(x), DOTS) : ""}</article>`;
    }).join("")}</div>`;
}
IN.postedSort = (t) => (S.postedSort = t.value);
const day = (iso) => new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", ...(new Date(iso).getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) });
