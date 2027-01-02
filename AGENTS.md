# storypipe

Instructions for any coding agent (Codex reads this file directly; Claude Code reads `CLAUDE.md`, which imports it).

Turns Reddit stories into vertical short-form videos (TTS over gameplay, Reddit card, word-by-word captions)
and GTA 6 gameplay into viral gameplay clips. Goal: **views**. Retention is the metric. Every decision
serves "does the viewer keep watching?" but the two formats earn that differently:
- **Reddit stories** retain through narrative buildup: escalating stakes, a hook that promises a payoff,
  holding the best line until late. The viewer stays because they want to know how it resolves.
- **GTA 6 clips** retain through immediate spectacle: the payoff must already be visible or about to happen
  in the first second. There's no narrative patience to spend; it's eye-catching, funny, or a clean failure
  (crash, ragdoll, fail) and nothing else. If it needs setup to land, it's the wrong clip.

## Definition of done
- Run `make check` yourself from the repository root. Paste the real output from the Go and Python suites, never a summary count.
- Any JSON written to work/ must have a test that feeds real Python output through Go's reader. No hand-typed fixtures for cross-layer data.
- New folder under work/ that the UI displays? Add it to the /file/ allowlist in server.go.
- Before saying done: change one line the feature depends on, confirm a test goes red, revert.
- UI changes need the verifier's marked-up screenshot from the running app.
- List what the tests do NOT cover.
- A Cursor stop hook (`.cursor/hooks/verify-on-stop.py`) runs the same `scripts/check.sh` as CI when an agent finishes and sends it back if they fail.

## Commits

Prefer many small, meaningful Git commits over a few large commits. Keep each commit focused on one reviewable change.

## Workflow (do this every time the user adds stories)

1. User drops raw posts into `content/reddit/stories/` (`.md`, title on line 1, post below). Never edit these.
2. For each story without a matching script in `content/reddit/scripts/`, **you write the script** (rules below) to
   `content/reddit/scripts/<story-file-stem>.md` (multi-part: `<stem>-p1.md`, `<stem>-p2.md`).
3. Run `.venv/bin/python -m storypipe batch`. It renders every script not yet in `output/review/` and prints each
   video's length.
4. Any video marked LONG or SHORT: edit that script, delete its `output/review/<id>.*` files, and re-run `batch`.
   Repeat until every video is **45-70 seconds**. Don't report done until all are in range.
5. Report back (short: did it work, what to open, errors one line each): what rendered, lengths, anything you cut that the user might
   care about, any story you skipped and why.

## Script file format

```
title: <original Reddit title, verbatim, goes in the post caption>
hook: <the opening line: shown on the Reddit card AND read aloud first>
voice: male               # male | female (default) | any Kokoro voice name
part: 1/2                 # only for multi-part stories
bg: gta6                  # footage pool from config.yaml; omit for `default`
speed: 2                  # optional: override the default 1.5x narration speed-up (pitch kept)
length: 60-180            # long version only: seconds range instead of 45-70
id: <stem>-long-15x       # needed when two scripts share a title, or they overwrite each other
tts: chatterbox           # optional: other TTS backend (default kokoro)
source: content/reddit/stories/<file>.md
---
<body paragraphs, blank line between them>

<ending question>
```

## Writing the script

Read `WRITING.md` first: voice, sentence, show-don't-tell and never-list rules, plus a sample. The rules
below are the format and length constraints.

**Length:** narration plays at 1.5x by default (`tts.playback` in config.yaml). 210-320 words total
(hook + body + question); aim for ~270. Measured at 1.5x: 524 words rendered at 113.3s (~4.6 words/sec
including pauses). More paragraphs = more pauses = longer.
With `speed: 2`: ~6.4 words/sec (547 words rendered at 85s), so 290-450 words, aim ~380 for a full minute.
Table in `WRITING.md`.
Count with `wc -w` before rendering.

**Hook (most important line):** the viewer decides in 1-2 seconds. Lead with the most shocking, specific
detail or the central conflict, in first person. Concrete numbers and stakes beat vague setups.
Write 5 candidates in your head, pick the strongest. Under ~20 words.
- Good: "My parents offered me $200 a month to become my 700-pound sister's full-time nurse."
- Bad: "So this happened a few months ago and I'm still not sure how to feel."

**Body:**
- Keep the poster's facts, events, and voice. Tighten and reorder; never invent events or change who did what.
- Cut aggressively: backstory, apartment/job details that don't affect the conflict, repeated points,
  "for context", disclaimers, thank-yous, and every EDIT/UPDATE note (unless the update *is* the payoff).
  Example: a post opens "I (28F) have worked as a nurse for 6 years, I live alone in a 2-bed apartment with
  my cat Biscuit, and I've always been a people-pleaser" before the actual conflict starts. Cut all of it;
  start on the conflict. Keep only a detail if the conflict later depends on it (the cat matters if the
  villain later threatens the cat).
- Short sentences. One idea per sentence. Paragraph = one beat. 6-9 short paragraphs.
  Example: "My mother, who has never once apologized for anything in her life, showed up uninvited to my
  wedding with my estranged father in tow, which ruined the entire ceremony." -> split into "My mother
  showed up uninvited to my wedding. She brought my estranged father with her. She has never once
  apologized for anything in her life. It ruined the ceremony."
- Build to the villain moment / escalation; save the best line for late in the video: if the post's best
  line ("She told me I owe her for giving birth to me") appears early, move it later instead of opening
  with it; reorder paragraphs so each beat raises the stakes over the last one, not at random.
- Write numbers and shorthand the way they should be spoken if TTS might trip ("ten to twelve hours",
  "nursing school" instead of "BSN"). The pipeline already expands AITA/BF/MIL/(23F)-style shorthand.
- No emojis, no markdown, no parentheses, no em dashes. It has to read like a person typed it (WRITING.md "Never").

**Voice:** match the narrator. Set `voice: male` when the poster is a man or reads like one ("my wife",
"my girlfriend", "one of my buddies", (25M)). Leave it out for women and neutral stories. The male voice
(am_michael) reads ~8% slower, so keep male scripts at or under ~300 words.
When the signal is mixed or missing (e.g. the poster never states their gender and the story is about a
friend's situation, or two signals conflict, like "(25F)" appearing once but the rest of the post reads
gender-neutral), default to leaving `voice` unset (female). Only set `male` when the poster's own voice is
the one narrating and the signal is clear and about them, not a third party in the story.

**Ending:** one short question that makes people comment and pick a side ("So… am I the a-hole?",
"Would you have taken her in?"). If it can loop naturally into the hook, even better.

**Multi-part:** only if cutting to ~320 words would gut the story. Each part 45-70s on its own. End part 1 on
a cliffhanger mid-escalation ("And that's when my mom showed up at my work."), no ending question. Part 2+
opens with a one-line recap as its hook.

**Skip and tell the user** if a story is about real tragedy happening right now, targets an identifiable
private person, or is sexual/graphic. Don't render it.

**Long version** (when asked): keep most of the story, ~500-550 words (≈115s at 1.5x), `length: 60-180`,
its own `id:`. Same hook/ending rules; trim only filler.

**Background:** once `content/gta/recordings/` has recordings, set `bg: gta6` on every new story script.

## GTA 6 clips (captioned memes)

When the user adds OBS recordings to `content/gta/recordings/` (or Replay Buffer clips to `content/gta/recordings/clips/`):

1. Start only the selected recording with `.venv/bin/python -m storypipe project new "<recording>"`.
   This moves it into its own folder. Use the returned slug to run
   `.venv/bin/python -m storypipe scan "content/gta/projects/<slug>/<file>"`. Leave other recordings in New footage. Each recording gets
   frame sheets from scan signals, visual activity across the timeline, notebook candidates and hand flags.
   The vision reviewer applies `docs/guides/SCORING.md`. The scan JSON stores the five criterion scores and
   reasons in `rubric_reviews`. A moment scoring 35 or more is scored twice and averaged; `clip_looks` holds both. Its `moments` list contains scores of 45+ and confirmed must-flag events.
   Automatic edits start at `memes.min_score` (default 45). `--min-score 0`, or
   "Hide moments scoring under" set to 0 in Storydesk's Settings, drafts every saved moment and writes `score:` on the meme file so posted performance can be
   compared with the rubric. Raw signal values only suggest footage to inspect.
2. Look at every sheet (Read the .jpg). Keep only moments with a clear payoff: crash, ragdoll, explosion,
   near miss, police chaos, NPC doing something dumb, a stunt landing.
   Skip: steady driving with no incident, a menu/loading screen, a near miss so minor nothing visibly
   changes on screen, or a moment that needs an on-screen explanation to read as funny/exciting (if you'd
   have to caption "this is actually really impressive because..." to sell it, it's not a clear payoff).
3. Start with a 30-second editing window (20 seconds before the peak and 10 after). Keep explicit hand-selected ranges.
   For the finished video, tighten each keeper with `peek <file> <start> <end>` (8 frames; zoom into a few seconds to find the
   exact payoff frame). Start 1-3 seconds before the payoff starts building, end ~1.5s after it lands.
   No dead lead-in: something must be moving in the first second.
   **8-20 seconds** by default (single clear payoff, no real buildup). Go **30-60 seconds (long-form)**
   only when the footage sustains it without dead time: a multi-stage escalation (chase building to a
   crash, chaos that keeps topping itself) where cutting to 20s would lose a payoff stage. Default short;
   pick long-form only when the clip would otherwise be gutted.
   Example: a police chase that goes (1) weaving through traffic, (2) clipping a car and spinning out,
   (3) rolling into oncoming traffic and exploding is long-form: cutting to 20s keeps only one of those
   three stages. A single crash with no lead-up or aftermath worth showing is 8-20s even if more footage
   exists around it.
4. Write `content/gta/projects/<slug>/memes/<short-name>.md`:

```
clip: content/gta/projects/<slug>/<file>.mkv
start: 12:31.5
end: 12:44
caption: <top caption, black on white>
layout: fit               # fit (default): gameplay band + caption box | crop: full-screen
zoom: 1.25                # fit only, 1-1.5: bigger gameplay, crops the sides
speed: 1                  # 0.5-4; 0.5 for a slow-mo payoff clip
ramp: 7-10 0.5x, 11-12 2x # optional: footage seconds into the clip (at 1x) played slower/faster; sub: follows footage, other cues use output time
audio: game               # game (default) | music | both
sound: phonk             # optional imported song, replaces random music
drop: 3.5                # optional output time for the beat drop, defaults to zero with sound
title: <post text; defaults to the caption>
youtube_title: <YouTube only, max 91 characters, 1-3 emojis; without it YouTube gets the post text>
title_pattern: curiosity-warning  # hidden-detail | character-moment | curiosity-warning
score: 78                 # rubric score for this moment; kept for comparison, never read aloud or posted
---
0-1.5 | edit:YES SIR, I  # glowing words, revealed over this range
1.5 | edit:SAW THAT      # previous line lingers behind this one
1.5 | WAIT FOR IT         # optional punchline text at 1.5s (output time), shown 2s
9-11 | NAILED IT          # or a start-end range
6.2 | sfx:vine-boom.mp3   # mixes assets/soundeffects/vine-boom.mp3 in at 6.2s instead of drawing text
```

5. `.venv/bin/python -m storypipe memes` renders every meme not in `output/review/` or `posted.txt` yet.
6. Also run `cuts "content/gta/projects/<slug>/<file>"` so the user gets raw clips of every moment to edit themselves.

**Hand flags:** the user can watch a recording in a project's Moments step in Storydesk and mark moments (F = approximate area of the event,
E = end of a range, optional note). They live in `content/gta/projects/<slug>/flags.json` (legacy `work/flags/<stem>.json`) (`storypipe/flags.py`). For a point flag, inspect at least 60 seconds before and 45 after, moving farther if the action crosses the edge. Pick the 30-second draft from the setup through the payoff and reaction. An explicit end marks the user’s chosen range. Flags beat scan
moments: clip every flag (peek it first), use its note for the caption. `automemes <rec> --flags` / `cuts <rec> --flags`
do only the flags; a flagged recording doesn't need a scan.

**Storydesk Clips:** the first page lists what to do next and the projects whose recording is on this Mac. Watch a new
recording there, then **Start a project**. A project has four steps. **Moments**: play a scan moment, or press F to mark one,
then **Add to Edit** saves it as a draft. **Add all to Edit** does that for every best moment in the list. **Let the AI add the best ones** runs `automemes --drafts-only`. **Shorts Studio**
(`docs/guides/OPENSHORTS.md`) cuts from the transcript and saves a draft. **Edit**: caption, YouTube title,
trim, speed (`speed:` and `ramp:`), sounds and voices, and color, with changes saved to the draft's `.md` as you go; **Make the video** renders it and opens the next clip.
Its More menu edits the `.md` as text, joins clips, and opens the clip in CapCut or Palmier Pro, with its edits or raw. **Post**: watch the
video and upload it, or record a hand post. After deleting a post on a platform, More → "I deleted it on …" lets it be uploaded again. **Posted**: the project's videos with their views. Click the project's name to rename,
archive or delete it. Unsorted holds legacy memes. Colors are `cc: natural`, `cc: punchy`, `cc: warm`, `cc: crisp` (denoise +
sharpen + grade, the "4K edit" look; sharpened after the final resize) or `cc: ultra`. Sounds come from `assets/soundeffects/` and
land where the video is paused. A mark's color and sounds carry over when it is added to Edit.

**Captions:** read `docs/guides/CAPTIONS.md` and pick one format the frames support. The on-screen line is a hook, a reaction, or a setup the picture answers. It does not describe what happened. Set `format:` to that slug. Drop the clip when none of the formats fits. Several memes can use the same moment when they are different formats; give each its own file. Beats: at most 2, 1-3 words, ALL CAPS, timed on the payoff that format is about. No real people's names, no slurs, nothing about real tragedies.

**YouTube titles:** read `docs/guides/TITLES.md`, pick the one pattern the footage supports, and write a new `youtube_title:` with its slug in `title_pattern:`. It must be true of the clip and must not repeat the caption or an example. Every title has 1-3 emojis at the end, chosen by the guide's emoji rules. TikTok and Instagram still get the post text. Storydesk's Edit Caption tab has a YouTube title box; titles typed there are not checked for emojis. Rewording a title there clears its `title_pattern`; pick it again below the box.

The same no-names, no-slurs and no-real-tragedies rules apply to plain-text `edit:` lines. Use output seconds for their ranges. Without an end they last up to 2.5 seconds or until the next edit.

## Editing an open clip

When no id is given, read `work/editor-export/current.json` for the last successful handoff, its meme file,
editor and Palmier timeline. Check the file still matches. Unsaved Storydesk fields can differ from disk.
Apply every supported edit to the meme Markdown first, including `size:` for caption size.
Run `.venv/bin/python -m storypipe palmier-edit "<file>"` or
`.venv/bin/python -m storypipe editor-export "<file>"` and reopen the returned video with
`open -a CapCut "<video>"`. CapCut receives a flattened video. Changes there never sync back.
Palmier’s optional `--export` writes to cuts/palmier/ and leaves Review alone.

Use Palmier MCP only for edits without a meme field. Name each live-only edit in your reply.
Rebuilding replaces Storydesk tracks named `sd:…`, including manual changes on them. Keep hand edits
on untagged tracks. Without track controls, each changed draft opens a separate flattened timeline.
For Claude run `claude mcp add --transport http palmier http://127.0.0.1:19789/mcp`.
For Codex the equivalent entry in `~/.codex/config.toml` is

```toml
[mcp_servers.palmier]
url = "http://127.0.0.1:19789/mcp"
```

## Commands

- `make check` runs the tracked secret guard, Go formatting, vet, Staticcheck, Go tests, Ruff, pytest and ShellCheck.
  Install Go, macOS Command Line Tools, ffmpeg, ShellCheck and the Python requirements first.
- `make ci` runs what GitHub Actions runs (`make check`, the Go build and the Swift type-check) on this Mac, against a clean
  checkout of the last commit. Actions runs only on main, so run it before every push. Claude Code runs it by itself
  before `git push` (`.claude/hooks/ci-before-push.py`) and stops the push when it fails. Other agents and people: `make ci && git push`.
- `make install` checks the checkout and installs Storydesk.app and the terminal binary together.
  `make version` reports the installed app build. The running server's build is at the bottom of Settings.
- `make rollback` swaps both binaries with the previous pair. Python and work files stay on the current checkout.
  For incompatible formats, see README before changing versions.

- `fetch [n]`: pull top Reddit self-posts (subreddits in `config.yaml` → `fetch:`), score them, write the best
  `n` into `content/reddit/stories/<MMDD>-NN.md`; picks are remembered in `work/seen.json`
- `auto [n]`: for each story without a script, run a headless agent (`claude -p` or `codex exec`, your login) to write,
  render and fix it per this file until it's 45-70s; transcripts in `work/agent/<stem>.log`
- `--llm claude|codex|openrouter|<provider>:<model>` on `auto`/`automemes`/`leet`: Claude and Codex both use your CLI login
  (Codex runs `codex exec` in the workspace-write sandbox; its never-edit/never-run limits are appended to the prompt
  since it has no per-path rules). OpenRouter (OPENROUTER_API_KEY in `.env`, per-token) is the backup for when usage runs out;
  per-task defaults in config.yaml `agents:` (`draft` = storydesk `w`/`f`). `llm codex` / `llm openrouter` / `llm claude` (or AI helper in Storydesk's Settings) flips every
  agent at once (work/llm.txt); `--llm` on a run still wins. Code: `storypipe/llm.py`
- `storydesk` (Go app in `desk/`, installed to `~/go/bin`): terminal UI over all of this: story list with rule
  checks, `F` fetch, `a` auto, `w` write, `f` fix, `b` batch, `p` posted. Reinstall with `make install`.
- `Storydesk.app` (`~/Applications`): the same board as a Driver-style Mac app: `storydesk serve` (desk/server.go,
  UI in `desk/ui/`, app-only: a token in ~/Library/Application Support/Storydesk/ keeps browsers out) in a frameless WKWebView (`desk/macos/`). Rebuild after changes to
  desk/ with `make install`. The app restarts an idle server. Active jobs survive closing the window.
- `leet "<question>" [--notes "..."]`: a headless agent makes a narrated LeetCode explainer (ManimGL + Kokoro) in
  `content/leetcode/<slug>/` per `content/leetcode/GUIDE.md`; `leet <slug> --notes "..."` revises one. Video in
  `content/leetcode/<slug>/output/`, result in `result.json`, transcript `work/agent/leet-<slug>.log`. A finished
  video is staged as `output/review/leet-<slug>.*` (caption from `caption.txt`) so `upload leet-<slug>` posts it as a
  normal YouTube video (not a Short, category Education) + TikTok; `leet <slug> --stage` re-stages. In storydesk:
  `l` switches to the LeetCode view (`n` new question → notes, `i` add notes, `o` open, `s` stage, `u` upload)
- `.venv/bin/python -m storypipe batch`: render all new scripts
- `.venv/bin/python -m storypipe make --text content/reddit/scripts/<file>.md`: one script
- Single stages: `script|voice|bg|captions|card|render <id>` (ids are in `work/`); `bg <id>` re-rolls footage/music
- `project new <recording> [--name N]` moves a recording and its existing work into a project.
  `project list` shows slugs. `project rename <slug> <name>`, `project archive <slug>` and
  `project unarchive <slug>` change metadata only. Preview `project migrate --dry-run` and ask before
  running `project migrate`, which moves recordings with existing work.
- `scan [file|folder] [--force]`: find moments in recordings; `peek <file> <start> <end>`: one frame sheet
- `find <recording> --notes "..."`: search that recording for a described moment (Storydesk: "Looking for something else?" in Moments). The description is text, including a leading dash. A long activity stays one range. The same description on an unchanged file reuses the last result; `--force` searches again. When the OpenRouter switch is a text-only model, frame search uses `agents.openrouter.vision`.
- `sound <youtube-url> <start> <end> [--name x] [--drop T] [--force]` saves up to 60 seconds in assets/sounds/: YouTube blocks a Short over a minute long that has claimed music. Use source video time for the drop. Audio may get Content ID claimed or muted.
- `sound` with no arguments imports every new song in `assets/music/` (its loudest minute, starting 10s before the biggest jump in loudness). Storydesk runs it by itself when a new song appears, so dropping an mp3 there is enough. `sound <file>` without times does the same for one file.
- `memes [slug]`: render all new memes, or only one project's; `meme content/gta/projects/<slug>/memes/<name>.md`: one
- `winners`: rank recent GTA-clip Shorts against each account's own median (`assets/trending/accounts.md`), write `assets/trending/briefs/YYYY-MM-DD.md`. A brief changes captions only after it is applied to "From winners" in `docs/guides/CAPTIONS.md`. TikTok and Instagram handles in the accounts file are seeds, not measured.
- `automemes <recording> [--min-score N]`: a headless agent does steps 2-5 of "GTA 6 clips" for one scanned recording (reads the
  sheets, peeks, writes `content/gta/projects/<slug>/memes/*.md`, renders); transcript `work/agent/memes-<stem>.log`. N is the rubric
  floor (default `memes.min_score`, 45). `0` drafts every saved moment, low scores included, and stamps `score:` on
  each file. Storydesk uses `--drafts-only` to put the selected clips in a project's Edit step.
  Set `agents.automemes_mode` in config.yaml or use `--mode legacy|scout` for one run.
  The default is `legacy` pending the blind review. Scout checks each payoff before saving a draft.
  For renders it inspects a close-up, checks cut timing and motion, and picks playback, layout, audio and effects.
  It writes five caption options and judges them using the visible events. A close runner-up gets its own meme. Each meme gets its own YouTube title.
  Use `usage --days 7` for calls, uncached input, cached input, output tokens and reported cost per task.
- `finish-memes [recording]`: a headless agent captions, trims to 8-20s, and adds a YouTube title, one sound and one reaction
  on every caption-less draft (or only that recording's). It does not render. Run `memes` after to move them to review.
- `cuts [file|folder]`: raw 16:9 clip (30s initially, source quality) of every scanned moment -> `content/gta/projects/<slug>/cuts/` (legacy `output/cuts/<stem>/`),
  for the user to edit in Palmier Pro
- `posted <id ...>` | `posted all`: flag these as posted with details missing. Review files stay, and the ids are
  not added to `posted.txt` yet. Log each hand post with
  `posted <id> --platform youtube|tiktok|instagram --url URL` (or `--remote-id`), optional `--at` and `--by`.
  Review files leave and the id is added to `posted.txt` only after every `publish.intended` platform is recorded.
  `posted-check` reports mismatches among SQLite uploads, `work/published.json`, and `posted.txt`.
- `schedule`: gives every `rendered` story (fetch-scored stories already filtered by `auto.min_score`) a
  spaced YouTube `publishAt` slot, capped at `publish.daily_cap`/day (default 10, window `publish.window`).
  Safe to re-run; never exceeds the cap or double-books a slot. Only YouTube has API scheduling; TikTok and
  Instagram publish immediately, so `schedule` leaves them alone and `output/review/` files are untouched —
  post those by hand (`upload <id> --tt` / `--ig`). Cron it roughly daily to keep pushing newly rendered stories
  into the queue.
- `upload <id ...> [--yt|--tt|--ig] [--at ISO8601]`: post `output/review/<id>.mp4` to YouTube, TikTok and/or
  Instagram (no flag = YouTube + TikTok, both private; Instagram is public-only, so `--ig` is required for it)
  with the `<id>.txt` caption, record in `work/published.json`, mark posted.
  One-time setup per platform in README. Instagram needs `cloudflared` (`brew install cloudflared`) — it serves
  the mp4 over a temporary Cloudflare tunnel because Instagram pulls the video from a public URL. TikTok's
  `mode: direct` posts to the account at `publish.tiktok.privacy` (unaudited apps only allow `SELF_ONLY`).
- `stats schedule [status|off]`: launchd job (macOS) that runs `stats pull --if-due` hourly, so 24h/72h/7d snapshots
  are on time with Storydesk closed. `--if-due` skips platforms with nothing new to record; tries are kept in
  `work/stats-pull.json`. One job per Mac: installing from another checkout replaces it
- Run `make check` before finishing. For focused debugging use `.venv/bin/python -m pytest -q tests` or run `go test ./...` in `desk/`.

## Layout

- `content/leetcode/` narrated LeetCode videos: `common/` shared base/TTS/build (own ManimGL venv in `content/leetcode/.venv`), one folder per problem
- `content/reddit/stories/` raw posts (user's) · `content/reddit/scripts/` rewritten scripts (yours) · `content/gta/unsorted/` legacy memes with no project ·
  `content/gta/recordings/` new footage · `content/gta/projects/<slug>/` recording, project.yaml, flags.json, memes/, scan/ and cuts/ · `assets/gameplay/` story backgrounds · `assets/music/` tracks ·
  `assets/soundeffects/` meme sound cues · `assets/trending/manual.md` trending notes
- `output/review/<id>.mp4|.jpg|.txt` finished video, thumbnail, post caption (includes required music credits) · `posted.txt` already uploaded · `output/cuts/` legacy raw clips
- `config.yaml` voice, speed, captions, music volume + credits, length target
- GTA clips render on the Mac's hardware encoder (`memes.encoder`, `memes.bitrate`). `encoder: software` goes back to x264. Stories always use x264.
- Homebrew ffmpeg has no libass: captions are Pillow PNGs overlaid via the concat demuxer, not `.ass`.
