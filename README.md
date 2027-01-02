# content pipeline

to be open-source, pipeline to build clips or videos from simple prompts. built using open-sourced libraries

## Setup

```sh
brew install ffmpeg espeak-ng go shellcheck python@3.12
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env    # optional: Reddit app credentials for URL input
```

The sound command uses yt-dlp from requirements.txt to import YouTube audio.

The first voice run downloads the Kokoro model (~330 MB) from Hugging Face.

## Make videos

Drop raw posts into `content/reddit/stories/` (title on line 1, story below). The agent (Claude or Codex) rewrites each into a 45-70s script in
`content/reddit/scripts/` (rules and format in `AGENTS.md`), then:

```sh
.venv/bin/python -m storypipe batch     # renders every script in content/reddit/scripts/ that isn't in output/review/ yet
```

Or one at a time:

```sh
.venv/bin/python -m storypipe make --text sample_story.md          # text file: title on line 1, body below
.venv/bin/python -m storypipe make https://www.reddit.com/r/.../comments/abc123/...   # needs .env creds
```

Output: `output/review/<id>.mp4`, `output/review/<id>.jpg` (thumbnail: a frame with the Reddit card), and `output/review/<id>.txt` (caption + hashtags). Takes about 1 minute per video.

## Run one stage at a time

Each stage reads/writes files in `work/<id>/`, so you can re-run any step:

| command | writes |
|---|---|
| `add <url>` / `add --text f` | `story.json` |
| `script <id>` | `script.json`: cleaned, TTS-friendly text (edits/flair stripped, AITA/BF/(23F) expanded) |
| `voice <id>` | `voice.wav`, `words.json` (word timestamps) |
| `bg <id>` | `bg.json`: random footage segment + music track (re-run to re-roll) |
| `captions <id>` | `captions/`: caption images + timeline |
| `card <id>` | `card.png`: Reddit post card shown while the title is read |
| `render <id>` | `final.mp4` → copied to `output/review/` |

Tune voice, speed, caption style, footage, music volume, and abbreviations in `config.yaml`.

## Music

Gameplay goes in `assets/gameplay/`. Drop tracks (.mp3/.wav/.m4a/.aac/.flac/.ogg) into `assets/music/`. Each video picks one at random, starts at a random
point, loops it if the story is longer, mixes it under the voice (`music.volume`, default 0.12) and fades in/out.
Empty folder = no music. Use tracks you have the rights to; add required attribution under `music.credits`
in `config.yaml` and it's written into `output/review/<id>.txt`.

## Other TTS: Chatterbox

More expressive than Kokoro, but ~5x slower than real time on an M4. Lives in its own venv (older torch):

```sh
uv venv .venv-tts --python 3.11
uv pip install --python .venv-tts/bin/python chatterbox-tts faster-whisper soundfile "setuptools<81"
```

Pick it per script with `tts: chatterbox` (or for everything with `tts.backend` in `config.yaml`).
Word timings for captions come from faster-whisper. Options under `tts.chatterbox`.

## GTA 6 footage (OBS)

`automemes <recording>` has the agent pick the moments of a scanned recording and write + render the memes.
Set `agents.automemes_mode` in config.yaml or use `--mode legacy|scout` for one run.
The default is `legacy` pending the blind review. Scout checks each payoff before saving a draft.
For renders it inspects a close-up, checks cut timing and motion, and picks playback, layout, audio and effects.
It writes five caption options and judges them using the visible events. A close runner-up gets its own meme.
Use `usage --days 7` for calls, uncached input, cached input, output tokens and reported cost per task.
Reaction images for memes live in `assets/reactions/`.


GTA 6 is console-only, so record through a capture card in OBS:

- **Output → Recording:** format `mkv` (survives crashes), 1080p60 (1440p is fine), quality "Indistinguishable".
  Point the recording path at `content/gta/recordings/`.
- **PS5/Xbox:** turn HDR off, or the capture looks washed out.
- **Audio:** game audio only on the recorded track (no mic/Discord), so clips are clean.
- **Replay Buffer** (Settings → Output → Replay Buffer, ~30s, set a hotkey): when something funny happens,
  hit the hotkey and the last 30s is saved. Send those to `content/gta/recordings/clips/`. This is the fastest way
  to get meme material; the scanner covers long sessions where you didn't press it.
- For story backgrounds, long drives/chases with the HUD/minimap hidden look best.

Then:

```sh
.venv/bin/python -m storypipe scan content/gta/recordings     # moments + dead seconds per recording, frame sheets in work/scan/
.venv/bin/python -m storypipe memes                # render every project meme (content/gta/projects/*/memes/*.md) not in output/review/ yet
.venv/bin/python -m storypipe cuts content/gta/recordings     # raw 15s clip of every moment -> output/cuts/, to edit in Palmier
```

After uploading, mark videos posted instead of deleting them, or `batch`/`memes` will render them again:

```sh
.venv/bin/python -m storypipe posted <id>          # or: posted all
```

Story scripts use the GTA footage with `bg: gta6` in their header (pools are in `config.yaml` under `footage`).
Scanned recordings also stop story backgrounds from landing on pause menus or loading screens.

Memes: `content/gta/projects/<slug>/memes/<name>.md` names a clip, in/out times, a top caption, and optional punchline text
(format in `AGENTS.md`). Output goes to `output/review/` like stories: `.mp4`, `.jpg`, `.txt`.

### Two-player dialogue

In Storydesk, open a clip in **Edit**, choose the **Sound** tab and pause where the line should start.
Pick a voice (Michael or Heart), type the line and press Enter. The voice switches after each line.
Change the seconds, voice or words in the list above it. **Hear the voices** plays them with colored
subtitles over the gameplay for clips up to 90 seconds. Making the video mixes the voices
over the other audio, lowering it during speech.

The same lines can go below `---` in a meme draft. Times are output seconds after applying speed.

```text
0.25 | M: What are you doing...
2.00 | F: I'm trying
```

Each line takes up to 120 characters. If speech overlaps or runs past the end, adjust its time
or shorten the text. Kokoro uses the male and female voice aliases in `config.yaml`.

## Trending hashtags

Meme captions get a trending-hashtag boost automatically: a YouTube search scoped to the GTA-clips
niche (highest-viewed recent Shorts) finds currently-trending hashtags and appends up to
`trending.max_tags` (default 8) of them on top of `memes.tags` in `config.yaml`, never replacing your
static tags. It's cached about a day at a time, so it doesn't call the YouTube API on every render, and
it fails open: if the API call errors (no token yet, quota, network), captions just fall back to the
static tags.

TikTok doesn't have an equivalent trending API available to this app (that needs TikTok's separate,
business-verified Research API), so TikTok-side signal is manual. Edit `assets/trending/manual.md` with any
TikTok sounds, hashtags, or clip ideas you've noticed trending; `automemes` reads it and uses it as
inspiration when picking/captioning moments. If the file is missing or over a week old, `automemes`
prints a reminder to add fresh ideas.

## Storydesk (the app)

`storydesk` is a terminal UI over everything below; `Storydesk.app` is the same board as a Mac app. It opens on
what to do next. Each clip project has four steps (**Moments**, **Edit**, **Post**, **Posted**); **Menu** opens
Stories, LeetCode, Stats, Activity (what's running and what failed) and Settings (accounts, the AI helper, colors).
Pictures: [home](docs/images/storydesk-home.jpg), [Moments](docs/images/storydesk-moments.jpg),
[Edit](docs/images/storydesk-edit.jpg), [Color](docs/images/storydesk-color.jpg), [Post](docs/images/storydesk-post.jpg),
[Posted](docs/images/storydesk-posted.jpg).

On macOS, install the Command Line Tools and follow Setup above. CI uses Python 3.12. Run these commands
from the repository root.

```sh
make check       # run the same checks as CI
make install     # check, build and install the app and terminal binary
make version     # print the installed app version
make rollback    # swap both binaries with the previous installation
```

The installer stages both builds before replacing `~/Applications/Storydesk.app` and the Go executable
(`~/go/bin/storydesk` by default). Both use `git describe --always --dirty`, including the `-dirty` suffix
for uncommitted changes to tracked files. Compare `storydesk --version` with `make version` and the
running server's build at the bottom of **Settings**. The app restarts an idle server on its next poll
or launch. A busy server stays up. Once its jobs finish, run `scripts/restart-idle-server.sh`.
A server from before this update lacks the idle shutdown endpoint. For that first upgrade, quit the app
after the queue drains, stop the old Storydesk server in Activity Monitor, then reopen the app.

The previous pair lives in `~/Library/Application Support/Storydesk/previous/`. Older backups go to Trash.
Run `make rollback` again to return to the newer build. Rollback restores only the Go server, terminal binary
and Swift shell. Python runs from the checkout and `work/` data stays in place. If JSON formats changed,
save local changes and back up the data first, then use `git checkout <sha> && make install` to install a
compatible revision. Switching revisions does not convert existing data.

Jobs run in the app's background server, so they keep going after the window closes. It's app-only: the server
holds a secret token only the app reads (`~/Library/Application Support/Storydesk/token`), so a browser is refused.
Sounds: a chime when a job finishes and `desk/ui/sfx/fail.mp3` when one fails. Turn them off in Settings.

## LeetCode explainer videos

```sh
uv venv content/leetcode/.venv --python 3.11 && uv pip install --python content/leetcode/.venv/bin/python -r content/leetcode/requirements.txt
.venv/bin/python -m storypipe leet "853. Car Fleet" --notes "mention the monotonic stack"
```

A headless agent writes a narrated ManimGL video in `content/leetcode/<slug>/` (rules in `content/leetcode/GUIDE.md`) and stages
it as `output/review/leet-<slug>.*`; `upload leet-<slug>` posts it as a normal YouTube video + TikTok.

## Tests

`make check` runs `scripts/check.sh`, also used by the Cursor stop hook and the GitHub Actions `ci` job.
It checks tracked paths for likely secrets, verifies Go formatting, runs vet, Staticcheck and the Go suite,
then runs Ruff, pytest and ShellCheck. The first run downloads Staticcheck through Go. Keep the project
virtual environment at `.venv` so Go can exercise Python integration tests.

Pull requests and pushes to `main` also compile Storydesk and type-check the Swift shell on macOS.
CI uses synthetic test media and performs no production renders, LLM calls, uploads, signing or installation.
After the first successful run, a repository admin can require the `ci` status check for `main` in GitHub
branch protection.

## Notes

- Homebrew's ffmpeg has no libass, so captions are drawn with Pillow and overlaid instead of using an `.ass` file.

## Reddit API credentials (for `fetch` and URL ingest)

Reddit blocks anonymous listing requests, so `fetch` needs a free app-only token:

1. Open https://www.reddit.com/prefs/apps → **create another app** → type **script**, redirect URI `http://localhost`.
2. Put the id (under the app name) and secret in `.env`:
   ```
   REDDIT_CLIENT_ID=...
   REDDIT_CLIENT_SECRET=...
   ```
3. `.venv/bin/python -m storypipe fetch 5`

## Uploading to YouTube, TikTok and Instagram (`upload`)

`.venv/bin/python -m storypipe upload <id ...>` (or `upload all`, or `u` in storydesk) posts `output/review/<id>.mp4`
with the caption from `output/review/<id>.txt`, records the result in `work/published.json`, and marks the id posted
once every `publish.intended` platform is recorded. A hand post is logged with
`posted <id> --platform youtube|tiktok|instagram --url URL` (or `--remote-id`), optional `--at` and `--by`.
`posted <id>` without those flags marks details missing and keeps the review files. `posted-check` reports store mismatches.
No platform flag posts to all three; `--yt` / `--tt` / `--ig` pick a subset; `--at 2026-11-20T18:00:00Z` schedules the
YouTube publish time. Settings in `config.yaml` → `publish:`.

## Shorts Studio

Open a project in **Clips** and open **Shorts Studio** from **Moments** to select speech,
combine cuts, follow the action, add subtitles and effects, and preview the
whole sequence. See the [Studio guide](docs/guides/OPENSHORTS.md) for editing,
local transcription, optional AI actions, offline tests and OpenShorts credits.

## Comparing gameplay clips with OpusClip

In **Settings → Compare two AI versions**, choose one recording, mark the moments you wanted to find, then select up to three Storydesk renders and import up to three OpusClip exports from the same footage. Use exports without visible branding. Score each shuffled cut, check the marked moments it contains, and time any editing. Reopen the comparison to resume after a saved vote. Results reveal the sources and compare postable clips per recording, total editing minutes per postable clip, and unique marked moments missed. Comparisons stay on this device. You can repeat the review for additional recordings.

## Platform stats

Open **Stats** in Storydesk to sort posts by views (each project's **Posted** step shows its own) and compare public YouTube videos by format, voice, speed, word count, or length. Instagram and TikTok posts appear in the same table. Select a YouTube video with retention data to see its curve. The tab pulls on opening when the last pull is at least 20 hours old. **Update now** refreshes YouTube, then tries Instagram and TikTok.

YouTube covers every video on each signed-in channel, whoever posted it and from whichever computer. A video with no upload record here is listed by its YouTube title, and its 24h, 72h and 7d snapshots stay empty for marks more than a day in the past when it is first seen. Instagram and TikTok cover only posts recorded here. A post deleted from YouTube or Instagram shows as `gone` and is no longer due for snapshots.

Each video × platform keeps a latest pull plus write-once snapshots at 24h, 72h and 7d. Age is measured from the actual public time, not the upload clock. Private YouTube videos are stored with `privacy = private` and do not start that clock. TikTok `SELF_ONLY` posts likewise wait until you record `public_at` after flipping them public. PR #41's publish snapshots are not on `main`; until that lands, public time comes from YouTube `publishedAt` when the video is public, Instagram upload receipts, and any `public_at` you record.

To take those snapshots on time while Storydesk is closed, turn on the hourly background pull (macOS):

```sh
.venv/bin/python -m storypipe stats schedule          # turn on
.venv/bin/python -m storypipe stats schedule status   # is it on, plus the last log lines
.venv/bin/python -m storypipe stats schedule off
```

It checks every hour and contacts a platform only when a post has passed 24h, 72h or 7d, or its last pull is 20 hours old. A failed pull is tried again after 1, 2, 4 hours and so on. If the Mac is asleep, the check runs when it wakes; if it is off or logged out, it runs at the next login. It reads the checkout you ran the command from, so run it from the one Storydesk uses, and run it again if you move the folder. Log: `~/Library/Logs/storypipe-stats.log`.

```sh
.venv/bin/python -m storypipe stats pull
.venv/bin/python -m storypipe stats
.venv/bin/python -m storypipe stats due
.venv/bin/python -m storypipe stats link --dry-run
.venv/bin/python -m storypipe stats enter --item CLIP --platform instagram --views 120 --likes 8 --public-at 2026-12-20T18:00:00Z
.venv/bin/python -m storypipe stats import stats.csv
.venv/bin/python -m storypipe stats link --platform tiktok --item CLIP --remote 7123 --public-at 2026-12-20T18:00:00Z
```

CSV columns: `item_id,platform,views,likes,comments,shares,saves,reach,avg_view_seconds,avg_view_pct,public_at,privacy`.

Run `stats link` after reviewing the proposed matches. YouTube matching prefers the saved post caption and unique titles. Instagram matching uses captions when `IG_USER_ID` / `IG_ACCESS_TOKEN` can list media. TikTok hand posts need `--item` and `--remote` with the video id from the app.

YouTube Data API failures print the real error. Instagram insights need `instagram_manage_insights` on the token (step 5 of the Instagram setup below). TikTok video stats need a public video and `video.list` (step 4 of the TikTok setup). If those APIs are unavailable, log the numbers from each app's insights screen in Storydesk or import a CSV. Missing credentials never invent counts.

The Data API provides views, likes, comments, visibility and duration on existing YouTube logins. To add watch metrics, enable the **YouTube Analytics API** in the Google Cloud project and sign in again for each channel from **YouTube Accounts**. Fresh public videos can have empty retention reports while YouTube processes the data. Shorts views include starts and replays. **Engaged** is YouTube's engaged-views metric. **3s watch ratio** estimates audience watch ratio at three seconds and can exceed 100% with replays.

### YouTube, TikTok and Instagram setup

**YouTube (one-time setup)**
1. https://console.cloud.google.com → new project → *APIs & Services* → enable **YouTube Data API v3**.
2. *OAuth consent screen*: External, add yourself as a test user.
3. *Credentials* → Create → **OAuth client ID** → type **Desktop app** → download the JSON to
   `secrets/youtube_client_secret.json`.
4. Three accounts share this one client: `stories`, `gta` (memes), `lc` (`leet-*`). Log each in once, picking the
   right Google account/channel each time (add all three as test users):
   `.venv/bin/python -m storypipe youtube-auth stories` (then `gta`, `lc`). Tokens: `secrets/youtube_token_<account>.json`.

Google forces videos from unverified API apps to **private**. Until you submit the app for verification, uploads
land private with full title/description/tags, and you flip them to public in YouTube Studio (or use `--at` to
schedule). Quota is 10,000 units/day; an upload costs ~1,600, so about 6 a day.

**TikTok (one-time setup)**
1. https://developers.tiktok.com → create an app → add the **Content Posting API** product and the **Login Kit**.
2. Add a redirect URI (must be https; any page you control works) and put it in `.env` with the keys:
   ```
   TIKTOK_CLIENT_KEY=...
   TIKTOK_CLIENT_SECRET=...
   TIKTOK_REDIRECT_URI=https://your-site.example/tiktok
   ```
3. `.venv/bin/python -m storypipe tiktok-auth` → log in, approve, paste the URL you land on. Token cached in
   `secrets/tiktok_token.json` (refreshes itself).
4. Optional, for automatic stats: add the `video.list` scope to the same app (app page → **Scopes** → **Add
   Scopes**). In a [sandbox](https://developers.tiktok.com/docs/en/add-a-sandbox), click **Apply changes** and check
   that your account is under **Target users**; no app review is needed. A live app needs a revision and TikTok's
   review, and the [guidelines](https://developers.tiktok.com/docs/en/app-review-guidelines) turn down apps for
   personal use. Then run `.venv/bin/python -m storypipe tiktok-auth --stats` and approve every permission. If TikTok
   shows an error instead, close the page: the saved login is unchanged and posting keeps working.

The default `mode: direct` posts the video straight to the account at `tiktok.privacy`. **Unaudited apps can
only use `SELF_ONLY`** — the video lands on the account as private and you flip it public in the app; set
`privacy: SELF_ONLY` in `config.yaml` until the app is audited, then `PUBLIC_TO_EVERYONE` is a one-line change.
(The old `mode: inbox` only sends an expiring app notification — no draft is created — so it's no longer the
default.)

**Instagram (one-time setup)**

Instagram publishes through a Meta app with an **Instagram-login configuration** — no Facebook Page needed.
It pulls the video from a public URL rather than a file upload, so the pipeline serves the mp4 over a
short-lived Cloudflare tunnel while publishing: `brew install cloudflared`.

1. Switch the Instagram account to **professional (Creator)**: app → Settings → Account type and tools →
   Switch to professional account → Creator.
2. https://developers.facebook.com → create an app (type **Business**) → add **Instagram** → **Set up** →
   **API setup with Unified login** → **Create a new configuration** (this is "Instagram login compatible";
   it includes the `instagram_content_publish` permission).
3. App Roles → add the account as an **Instagram Tester** and accept the invite from the IG side
   (instagram.com → Settings → Apps and websites → Tester invites). This lets the app publish in development
   mode without Meta app review (skip the Webhooks and App review sections).
4. In the configuration's **"Create an access token"** step, click **Add account**, log in, and copy the
   account's **Instagram user ID** and its **non-expiring access token** into `.env`:
   ```
   IG_USER_ID=...
   IG_ACCESS_TOKEN=...
   ```
5. Optional, for automatic stats: the default configuration leaves out `instagram_manage_insights`. Open the
   configuration's preview, choose **Edit permissions**, add it, and save. Then repeat step 4 and replace
   `IG_ACCESS_TOKEN`, because a token only has the permissions it was created with. An account with a role on the
   app needs no app review.

That's it — no auth command and no token refresh (the token doesn't expire). `upload --ig` publishes via the
Facebook Graph API with those two values. Check the connection any time with
`.venv/bin/python -m storypipe instagram-status`. Limit: 100 API posts per 24h per account.

### Search recorded speech

Run from the repository root with a recording inside a Storydesk project.

```sh
.venv/bin/python -m storypipe transcript "content/gta/projects/<slug>/<recording>"
.venv/bin/python -m storypipe transcript "content/gta/projects/<slug>/<recording>" --query "I can see you"
```

The first run downloads the English `base.en` model if needed. FFmpeg and
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) process audio locally.
The ignored project `scan/` folder stores word timings and recognized text.
Use `--track 2` for a separate OBS mic when present (default 1), or `--force` to
refresh the cache. Source size or modification time changes trigger a refresh.

Search matches consecutive words, ignoring case and punctuation and stopping
at pauses over two seconds. Times mark the matching phrase in the recording.
Surrounding words provide context. Game dialogue and player speech can both
appear, and background noise can cause missed or invented words.

The transcript-first workflow was inspired by [ClipsAI](https://github.com/ClipsAI/clipsai).
