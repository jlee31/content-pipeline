# content pipeline

Turns GTA 6 gameplay recordings into captioned vertical clips, and Reddit stories into narrated short-form videos. Storydesk is the Mac app for the clip flow.

## Setup

On macOS, install the Command Line Tools, then from the repository root:

```sh
brew install ffmpeg espeak-ng go shellcheck python@3.12
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
make install
```

`make install` builds and installs `~/Applications/Storydesk.app` and the `storydesk` terminal binary. Open Storydesk.app. The app talks to a local server that only the app can use; a browser pointed at the same port is refused.

Recordings stay out of git. Put new footage in `content/gta/recordings/` (Replay Buffer clips can go in `content/gta/recordings/clips/`). Storydesk lists them under **New recordings**.

## Clip a recording

1. Open **Clips**. Choose a new recording, then **Start a project**. That moves the file into `content/gta/projects/<slug>/`.
2. On **Moments**, press **Find the best moments**. The scan finds loud and busy seconds, then each candidate is scored from 0 to 100 against `docs/guides/SCORING.md`. Moments scoring 45 or more show by default. Change the floor in **Settings → Hide moments scoring under**.
3. Watch the recording and mark anything the scan missed: **F** marks the current time, **E** sets where the mark ends. A note on the mark becomes the caption. Marks live in `content/gta/projects/<slug>/flags.json`. A mark's color and caption size carry over when you add it to Edit.
4. **Add to Edit** saves the selected moment as a draft. **Add all N to Edit** does that for every listed best moment that is not in Edit yet.
5. On **Edit**, set the caption, then **Make the video**.

The Caption tab has **Caption size** (Tiny, Small, Normal, Large, Huge) and **Caption style**:

- White with black edges (default)
- White with a shadow
- White label
- Tweet card

The Color tab bakes a look into the render: Original, Natural, Punchy, Warm, Crisp, or Ultra. Crisp is the denoise, sharpen, and grade look. Ultra is the stronger exposure, contrast, and sharpen pass. Both sharpen after the final resize.

Trim, speed, sounds, and YouTube titles are on the same Edit step. Changes save to the draft as you go.

Each project has four steps: **Moments**, **Edit**, **Post**, **Posted**. Pictures: [home](docs/images/storydesk-home.jpg), [Moments](docs/images/storydesk-moments.jpg), [Edit](docs/images/storydesk-edit.jpg), [Color](docs/images/storydesk-color.jpg), [Post](docs/images/storydesk-post.jpg), [Posted](docs/images/storydesk-posted.jpg).

## Where files go

| what | where |
|---|---|
| new recordings | `content/gta/recordings/` |
| a started project | `content/gta/projects/<slug>/` recording, `project.yaml`, `flags.json`, `memes/`, `scan/`, `cuts/` |
| clip drafts | `content/gta/projects/<slug>/memes/<name>.md` |
| finished video | `output/review/<id>.mp4`, thumbnail `.jpg`, post caption `.txt` |
| raw cuts of scanned moments | `content/gta/projects/<slug>/cuts/` |

Default caption size is `memes.size` in `config.yaml` (76 px on the 1080-wide video). A draft can override it with `size:` (36–160) and a look with `cc: ultra` (or `natural`, `punchy`, `warm`, `crisp`).

## From the terminal

Same flow, if you are not in the app:

```sh
.venv/bin/python -m storypipe project new "content/gta/recordings/<file>"
.venv/bin/python -m storypipe scan "content/gta/projects/<slug>/<file>"
.venv/bin/python -m storypipe meme content/gta/projects/<slug>/memes/<name>.md
.venv/bin/python -m storypipe memes
```

`scan` writes `content/gta/projects/<slug>/scan/`. `memes` renders every draft that is not already in `output/review/` or `posted.txt`.

Reddit stories: drop posts in `content/reddit/stories/`, write a script in `content/reddit/scripts/` (format in `AGENTS.md`), then `.venv/bin/python -m storypipe batch`. Finished story videos also land in `output/review/`.
