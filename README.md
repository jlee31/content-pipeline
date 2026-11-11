# content pipeline

to be open-source, pipeline to build clips or videos from simple prompts. built using open-sourced libraries

## Setup

```sh
brew install ffmpeg espeak-ng
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env    # optional: Reddit app credentials for URL input
```

The first voice run downloads the Kokoro model (~330 MB) from Hugging Face.

## Make videos

Drop raw posts into `stories/` (title on line 1, story below). Claude rewrites each into a 45–70s script in
`scripts/` (rules and format in `CLAUDE.md`), then:

```sh
.venv/bin/python -m storypipe batch     # renders every script in scripts/ that isn't in review/ yet
```

Or one at a time:

```sh
.venv/bin/python -m storypipe make --text sample_story.md          # text file: title on line 1, body below
.venv/bin/python -m storypipe make https://www.reddit.com/r/.../comments/abc123/...   # needs .env creds
```

Output: `review/<id>.mp4`, `review/<id>.jpg` (thumbnail: a frame with the Reddit card), and `review/<id>.txt` (caption + hashtags). Takes about 1 minute per video.

## Run one stage at a time

Each stage reads/writes files in `work/<id>/`, so you can re-run any step:

| command | writes |
|---|---|
| `add <url>` / `add --text f` | `story.json` |
| `script <id>` | `script.json` — cleaned, TTS-friendly text (edits/flair stripped, AITA/BF/(23F) expanded) |
| `voice <id>` | `voice.wav`, `words.json` (word timestamps) |
| `bg <id>` | `bg.json` — random footage segment + music track (re-run to re-roll) |
| `captions <id>` | `captions/` — caption images + timeline |
| `card <id>` | `card.png` — Reddit post card shown while the title is read |
| `render <id>` | `final.mp4` → copied to `review/` |

Tune voice, speed, caption style, footage, music volume, and abbreviations in `config.yaml`.

## Music

Gameplay goes in `videos/`. Drop tracks (.mp3/.wav/.m4a/.aac/.flac/.ogg) into `music/`. Each video picks one at random, starts at a random
point, loops it if the story is longer, mixes it under the voice (`music.volume`, default 0.12) and fades in/out.
Empty folder = no music. Use tracks you have the rights to; add required attribution under `music.credits`
in `config.yaml` and it's written into `review/<id>.txt`.

## Other TTS: Chatterbox

More expressive than Kokoro, but ~5x slower than real time on an M4. Lives in its own venv (older torch):

```sh
uv venv .venv-tts --python 3.11
uv pip install --python .venv-tts/bin/python chatterbox-tts faster-whisper soundfile "setuptools<81"
```

Pick it per script with `tts: chatterbox` (or for everything with `tts.backend` in `config.yaml`).
Word timings for captions come from faster-whisper. Options under `tts.chatterbox`.

## GTA 6 footage (OBS)

GTA 6 is console-only, so record through a capture card in OBS:

- **Output → Recording:** format `mkv` (survives crashes), 1080p60 (1440p is fine), quality "Indistinguishable".
  Point the recording path at `videos/gta6/`.
- **PS5/Xbox:** turn HDR off, or the capture looks washed out.
- **Audio:** game audio only on the recorded track (no mic/Discord), so clips are clean.
- **Replay Buffer** (Settings → Output → Replay Buffer, ~30s, set a hotkey): when something funny happens,
  hit the hotkey and the last 30s is saved. Send those to `videos/gta6/clips/`. This is the fastest way
  to get meme material; the scanner covers long sessions where you didn't press it.
- For story backgrounds, long drives/chases with the HUD/minimap hidden look best.

Then:

```sh
.venv/bin/python -m storypipe scan videos/gta6     # moments + dead seconds per recording, frame sheets in work/scan/
.venv/bin/python -m storypipe memes                # render every memes/*.md not in review/ yet
.venv/bin/python -m storypipe cuts videos/gta6     # raw 15s clip of every moment -> cuts/, to edit in Palmier
```

After uploading, mark videos posted instead of deleting them, or `batch`/`memes` will render them again:

```sh
.venv/bin/python -m storypipe posted <id>          # or: posted all
```

Story scripts use the GTA footage with `bg: gta6` in their header (pools are in `config.yaml` under `footage`).
Scanned recordings also stop story backgrounds from landing on pause menus or loading screens.

Memes: `memes/<name>.md` names a clip, in/out times, a top caption, and optional punchline text
(format in `CLAUDE.md`). Output goes to `review/` like stories: `.mp4`, `.jpg`, `.txt`.

## Tests

```sh
.venv/bin/python -m pytest -q tests
```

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
