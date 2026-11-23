# Plan: autonomous storypipe agent

## Goal

A loop that runs unattended on this Mac and turns new inputs (stories in `stories/`, recordings in
`videos/gta6/`) into finished, captioned videos, asks for approval on the phone, uploads approved videos
on a schedule, and uses real retention data to improve the writing rules. **Nothing publishes without a
human approval.**

## What exists (no change needed)

| Piece | Where | Used by the agent as |
| --- | --- | --- |
| Story writing + render + length fixing | `agent.py` (`auto`), `claude -p` | the story step, unchanged |
| Rendering stories / memes | `cli.batch`, `meme.batch` | called directly |
| Recording scan, signals cache, sheets, cuts, drives | `scan.py` | the clip step's input |
| Upload to YouTube / TikTok, `published.json` | `publish.py` | the publish step |
| Review UI | `desk/` (Go) | the approval UI on the Mac |

State today lives in files: `posted.txt`, `review/*.mp4`, `work/published.json`, `work/seen.json`.

## Problems found this session that block autonomy

1. **Scan false positives.** 37 of 48 "moments" in the 3h recording were the map, pause menu or loading
   screen: opening a menu makes a whoosh and a big frame change, so it scores high. An agent judging
   these sheets would waste tokens on them.
2. **Death/fail lead-in.** WASTED/FAILED screens are the loudest second, but the action is the 15–20s
   before. Today a human has to peek backwards.
3. **Clip judging is manual.** I built overview grids, read them, peeked, and wrote `memes/*.md` by hand.
4. **No approval or schedule.** `upload` posts immediately; `u` in storydesk uploads right away.

## Design

```
launchd (daily 03:00) ─► storypipe agent ── lock, budget, run log ──┐
                                                                  │
  1 intake    new stories? new/changed recordings?                │
  2 stories   auto (existing)                                     │   state: work/pipeline.db
  3 clips     scan (with UI detector + lead-ins) → judge → memes  │   (SQLite)
  4 digest    one daily ntfy digest: everything ready            │
  5 approvals read replies from the ntfy reply topic + storydesk  │
  6 publish   approved items upload into the next free slot       │
  daily:  stats   YouTube Analytics → stats table                 │
  weekly: learn   Claude proposes a WRITING.md diff → approval ───┘
```

**Tech choices**

- **Orchestrator:** plain Python module (`storypipe/agentloop.py`), a fixed list of idempotent steps. No
  framework: every step is "find work in the DB/filesystem, do it, record it".
- **AI:** headless Claude Code (`claude -p`) on the user's login, as `auto` already does. Judging returns
  JSON (`--output-format json`, schema in the prompt), validated in Python before anything is written.
  Tool allow/deny lists stay locked to `scripts/`, `memes/` and storypipe commands.
- **State:** SQLite (`work/pipeline.db`, stdlib `sqlite3`), tables `items`, `uploads`, `stats`, `runs`.
  Files stay the source of media; the DB is the source of status.
- **Notifications and approval:** ntfy.sh. One random, unguessable topic for pushes. Action buttons publish
  `approve <id> <token>` / `reject <id> <token>` to a second reply topic. The poll job reads that topic
  (`/json?poll=1&since=<last id>`), so the Mac needs no open port. `token` = HMAC(secret, id + action +
  sha256 of the mp4), with the secret in `.env`. Tokens are bound to the file and the action, so a visible
  reject token can't approve, and a re-render after approval invalidates it (approval is cleared when the
  hash changes). **The phone only confirms; the real review is watching the video** (see T7).
- **Single source of truth:** the DB is status, files are media. Every run starts with a *reconcile* step
  (generalised from T1's import): files win. `review/*.mp4` present and no DB row -> rendered; item in
  `posted.txt` -> posted; `published.json` entries -> uploads; DB says rendered but the mp4 is gone ->
  flagged, not silently dropped.
- **Schedule:** two `launchd` user agents. `com.storypipe.agent` runs the heavy work (intake, stories, clips,
  stats) daily at 03:00. `com.storypipe.poll` runs every 20 min and does only approvals + publish (cheap, no
  Claude calls), so a tap at 8am is read within minutes, well inside ntfy's ~12h message retention. The
  digest is sent at a fixed morning time (`notify.digest_at: "08:00"`) by the poll job, not at 03:00.
  Both need the Mac awake: launchd runs a missed job on wake. No `pmset` wake until the first real run
  shows it's needed.
- **Analytics:** YouTube Analytics API v2 (`yt-analytics.readonly` scope added to the existing OAuth).
- **Usage limits:** if `claude -p` reports a usage/rate limit, the run stops cleanly (remaining work stays
  pending, one log line), instead of marking every remaining story FAIL.

## Dependency graph

```
T1 SQLite state ─┬─► T4 judge ─► T5 orchestrator ─► T6 launchd
                 │                     │
T2 UI detector ──┤                     ├─► T7 notify + approvals ─► T8 scheduled publish
T3 lead-ins ─────┘                     │
                                       └─► T9 stats ─► T10 weekly proposals

T11 scraper ─► (feeds T5 intake; independent, any time after T1)
```

T2 and T3 are independent of T1 and can go first or in parallel. T4 needs T1 (to record drafts) and is
only worth running after T2/T3.

## Tasks

Each task is one vertical slice: code + CLI + test + a real-data check.

### Phase 1: foundation and better clips

**T1. SQLite state store**
- `storypipe/db.py`: schema + helpers (`upsert_item`, `set_status`, `items(status=...)`, `record_upload`).
  Statuses: `draft → rendered → approved → scheduled → posted`, plus `rejected`, `failed`.
- One-time import: `posted.txt` → posted, `review/*.mp4` → rendered, `published.json` → uploads.
- `batch`, `memes`, `upload`, `posted` write status; `posted.txt` keeps being written so nothing breaks.
- `storypipe status` prints counts and the queue.
- `import_existing` is reused as the per-run reconcile step (see Design); T5 calls it first.
- *Accept:* after import, `status` matches the files on disk (7 memes + 4 TTS variants + 6 stories
  rendered, 9+ posted). Rendering a script flips it to `rendered`; `posted <id>` flips it to `posted`.
- *Verify:* unit tests on a temp DB; `storypipe status` on the real project.

**T2. Map / menu / loading detector in `scan` — DROPPED (2026-11-23)**
- Tried on the 48 labelled moments (`tests/fixtures/scan_labels.json`: 7 real, 31 menu, 10 gameplay):
  block flatness, brightness, minimap presence, scene-return similarity. Best safe result: 16 of 31 menus
  removed. Menus look too varied (purple settings, bright/dark maps, blurred pause) and real death screens
  are plain black like many menu fades. The T4 judge skips menus with a reason instead; expect ~31 menu
  moments per 3h to cost tokens. Original spec kept below for reference.
- Keyframe-only pass (`ffmpeg -skip_frame nokey`, fast) at ~320px colour: flag frames that are mostly
  flat colour (map) or blurred with a UI sidebar (pause menu), via low edge density plus colour
  uniformity. Flagged seconds join `dead`, so they're never picked as moments or story backgrounds.
- *Accept:* re-scan of `2026-11-19 23-54-41.mov` drops at least 30 of the 37 menu/map moments I
  identified, and keeps all 7 real ones (4 WASTED, FAILED, highway crash, cop chase). Extra time is
  under 5 minutes for 3h of footage.
- *Verify:* timestamp fixtures from this session as a test; before/after moment list.

**T3. Death/fail lead-ins**
- Detect WASTED/FAILED screens (red-tinted or black frame plus a loud stinger at the moment's peak). For
  those moments, tag `kind: death` and set the window to `[last red keyframe - 32s, + 4s]` (36s; anchored on the red WASTED/FAILED screen because the canal drop is ~38s before the peak, outside `peak - 18s`). That is a 20s *scan*
  window for judging; T4 always trims the final meme to 8-20s, and validation enforces it.
- *Accept:* on the 3h recording, the 4 WASTED + 1 FAILED moments come out with windows that contain
  the action I found by hand (e.g. 1:14:40 → canal drop is inside the 1:15:10 death's window).
- *Verify:* test with the five known timestamps.

**Checkpoint A.** Re-scan the recording and show the new moment list and sheets. The user confirms that
quality is good enough to hand to the judge.

### Phase 2: the judge and the loop

**T4. `storypipe judge <recording>`: Claude picks and captions clips**
- **Two passes.** Pass 1: overview grids (6 moments per image, 5 frames each) for unjudged moments; Claude
  picks keepers and a rough window. Pass 2: for each keeper, `storypipe peek` an 8-frame sheet of the
  rough window so Claude can tighten exact start/end (5 frames can't place exact times).
- `claude -p` with Read access to those images only, plus WRITING/CLAUDE.md caption rules. It returns
  JSON `[{moment, keep, start, end, caption, beats[], layout, reason}]`.
- Python validates the JSON: times inside the recording, 8–20s (up to 60s for compilations), at most 2
  beats, lowercase caption, no flagged words. It writes `memes/<recording>-<n>.md`, records them as
  `draft`, then renders, which makes them `rendered`.
- Skip rules: sexual content, real people, the strip club. Claude must give a `reason` for every skip.
- *Accept:* on the 3h recording it produces at least 5 memes that include the canal and highway crashes;
  invalid JSON or out-of-range times write nothing and log why; a second run judges nothing new.
- *Verify:* JSON validation unit tests; real run; I watch the output sheets.

**T5. `storypipe agent`: the orchestrator**
- Steps: intake → stories (`auto`) → clips (scan + judge for new recordings) → notify → approvals → publish.
- Starts with the reconcile step. Lock file (`work/agent.lock` holding the PID, stale-lock check); budget from `config.yaml`
  (`agent: {stories_per_run: 5, recordings_per_run: 1, max_minutes: 120}`); run log in
  `work/agent/runs/<ts>.log` plus a `runs` row with counts and duration.
- `--dry-run` prints what each step would do. `--only <step>` runs one step.
- *Accept:* `agent --dry-run` on the current project lists the 6 unscripted stories and "recording
  already judged"; a second concurrent `agent` exits immediately; a failing step is logged and the rest
  still run.
- *Verify:* tests with stubbed steps; one real run with `stories_per_run: 1`.

**T6. launchd schedule**
- `storypipe schedule install|uninstall|status` writes or removes both plists (heavy job daily 03:00, poll
  job every 20 min; the poll job runs only `agent --only approvals,publish,digest`), with logs in
  `work/agent/launchd.log`.
- *Accept:* `launchctl list | grep storypipe` shows the job; `launchctl kickstart` triggers a run that
  appears in `storypipe status`; uninstall removes it cleanly.

**Checkpoint B.** One full unattended cycle on real inputs: drop a story and a short recording, kickstart
the job, and confirm rendered videos show up in `status` without touching anything.

### Phase 3: approval and publishing

**T7. Notifications + approve/reject**
- `.env`: `NTFY_TOPIC`, `NTFY_REPLY_TOPIC`, `APPROVAL_SECRET`. **One review a day:** at `notify.digest_at`
  (morning, sent by the poll job so attachments are fresh), send a single digest ("4 ready: 2 stories,
  2 clips"), then one push per item with title, length, a **low-res preview under 15 MB** attached (so the
  video can actually be watched on the phone; ntfy keeps attachments ~3h) and Approve / Reject buttons.
  The desktop review (storydesk plays the real mp4) is the primary review; the phone is for confirming. The buttons post a signed message to the reply
  topic. Final review is always yours: nothing moves past `rendered` without a tap.
- An approvals step polls the reply topic since the last seen message id, checks the HMAC, and sets
  `approved` / `rejected`. Tokens are checked against the current mp4 hash. Rejected items have their review files moved to `review/rejected/`.
- storydesk: `u` becomes "approve" (no immediate upload); add `x` reject; show the status column from
  the DB.
- *Accept:* tapping Approve on the phone flips the item within one run; a message with a wrong token
  is ignored and logged; storydesk approve and phone approve behave identically.
- *Verify:* HMAC and parsing tests; a real push to your phone.

**T8. Scheduled publishing**
- `config.yaml`: `publish.daily_cap: 1`, `publish.slot: "18:00"`, platforms. **One upload a day.**
- The publish step takes the oldest `approved` item and uploads it (YouTube now; TikTok drafts once set
  up). The rest wait in an approved backlog, one per day. Marks `posted` and pushes the YouTube link.
- **Uploads stay private by decision (2026-11-23).** The user watches each one in YouTube Studio and
  publishes it by hand. Unaudited API projects are likely locked to private anyway (YouTube API Services
  audit needed for public API uploads); one test upload will confirm. The push says "uploaded (private),
  watch it in Studio and publish if good". If the audit is ever done, set `privacy: public` + `publishAt`.
- The `publish.slot` time is when the poll job uploads (private uploads can't use `publishAt`).
- *Accept:* approving 3 items uploads exactly 1 per day over 3 days; a failed upload goes back to
  `approved` with the error recorded and retries the next day.

**Checkpoint C.** Approve 2 real videos from the phone in the morning; confirm one uploads at the slot
that day (poll job) and the other the next day, both private in YouTube Studio with correct metadata.

### Phase 4: learning loop

**T9. Stats pull**
- Add `yt-analytics.readonly` to the OAuth scopes (one re-consent). A daily step stores views, average
  view duration, average percentage viewed and likes per posted video in `stats`. Private videos have no
  meaningful numbers, so only videos whose `videos.list` privacy is `public` (the user flipped them in
  Studio) are pulled; the rest are skipped.
- storydesk gets a stats view: per video, plus averages by format, voice, length bucket and hook type.
- *Accept:* after 48h, every posted video has a stats row; the numbers match YouTube Studio within a day's lag.

**T10. Weekly WRITING.md proposals**
- Weekly: `claude -p` gets a table of every posted video (hook, format, voice, words, length, retention)
  plus the current WRITING.md, and writes `tasks/proposals/<date>.md`: an evidence table and a unified
  diff. Push notification; Approve applies the diff and commits, Reject archives it.
- Nothing runs until there are at least 15 *public* videos with 72h+ of stats; fewer is noise.
- *Accept:* a proposal cites specific videos for each change; applying it is a single commit you can revert.

### Phase 5: story intake

**T11. Article-site scraper (`fetch --web`)**
- Reddit blocks us directly, so pull reposted Reddit stories from sites that reprint them in full or
  near-full (Newsweek's Reddit coverage, Bored Panda, narration-site episode pages). Per article:
  extract the story text, subreddit, upvotes and source URL. Reuse `fetch.score` and `work/seen.json`
  (deduped by source URL and title). Write `stories/<MMDD>-NN.md` with the source URL at the bottom.
- Wired into the agent's intake step with `fetch: {web_per_run: 3}`.
- Check each site's terms/robots before scraping and honor them; prefer sites that allow reuse or an RSS
  feed. Throttle requests.
- Skip when the article lacks the story itself (summary-only pages); never invent detail to fill gaps.
- *Accept:* one run adds 3 new stories that each contain the poster's events in order and a source URL;
  a re-run adds none; pages that are summaries only are skipped and logged.
- *Verify:* parser tests on saved HTML fixtures; one live run.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Claude usage limits hit mid-run | budget per run; steps are idempotent, so the next run resumes |
| Judge approves something unpostable | approval gate; skip rules with reasons; weekly review of rejects |
| ntfy topic guessed | HMAC token per approval, random topic names |
| Mac asleep / laptop closed | launchd catches up on wake; nothing is time-critical except slots |
| YouTube uploads stay private | intended: user reviews and publishes by hand; stats only for videos the user made public |
| Mac asleep at 03:00 | launchd runs on wake; poll job every 20 min; no `pmset` until first real run shows a need |
| Long recordings tie up the machine | `recordings_per_run: 1`, scan runs at low priority (`nice`) |
| Footage runs out before tokens | the agent reports "no new inputs" instead of padding with weak clips |

## Decisions (2026-11-23)

1. Notifications: **ntfy**.
2. Uploads: **1 per day**.
3. Review: **user gives final approval on everything, once a day** → nightly run + morning digest.
4. Story intake: **add the site scraper** (T11).
5. Google verification: **not yet**, until the pipeline proves itself and the content is interesting.
   Uploads stay private until then.
