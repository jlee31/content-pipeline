# Clip projects: one folder per recording

Mockup: https://claude.ai/artifact/G2FKShwSQjH4Ub53nZaUyi (approved 2026-12-22)

## Why

Scanning every recording in `content/gta/recordings/` produces hundreds of drafts in one flat list. Files are scattered the
same way: memes in `content/gta/memes/`, scans in `work/scan/`, flags in `work/flags/`, finds in `work/find/`, cuts in
`output/cuts/`. The user wants to pick which recordings to work on and keep everything made from a recording in one folder.

## Goals

- A **project** is one recording. Starting a project moves the recording into its own folder. Everything made from it
  (meme drafts, scan output, frame sheets, flags, description search results, raw cuts) is written to subfolders of that folder.
- New recordings wait in `content/gta/recordings/` (**New footage**). They are never scanned in bulk from Storydesk.
- The Clips tab opens on a home view with New footage on the left and project cards on the right. Each card shows its stage
  and counts (moments, drafts, rendered, posted). Projects can be marked active or archived.
- Opening a project shows only that recording: the stage strip (Footage, Scan, Drafts, Rendered, Posted), the timeline, and the
  Moments / Drafts / Rendered / Posted columns.
- Existing work moves into projects with one command. Nothing is lost.

## Non-goals

- Projects spanning several recordings (option B) or a separate inbox workflow (option C).
- Moving rendered videos. `output/review/` stays the single upload queue shared with stories and LeetCode. `upload`, `posted`,
  `schedule` and `work/published.json` all key on it. (Your call to revisit later.)
- Changing how scanning, scoring, captioning or rendering work.

## Anti-goals

- A meme id that exists in two projects. Ids stay globally unique because `output/review/<id>.*` and `posted.txt` are global.
- Losing the link between a meme and its recording (a stale `clip:` path after a move).
- Two programs writing project files differently. Python is the only writer of `project.yaml` and the only code that moves files.

## Folder layout

```
content/gta/
  recordings/                  New footage: recordings with no project yet
  projects/<slug>/
    <original name>.mov        the raw recording, moved here unchanged
    project.yaml               name, recording, status, created
    flags.json                 hand flags (was work/flags/<stem>.json)
    memes/                     meme drafts (was content/gta/memes/*.md)
    scan/                      scan.json, signals.npz, frame sheets, peek/, drives/, find.json
    cuts/                      raw 16:9 clips (was output/cuts/<stem>/)
  memes/                       reactions/ only, plus legacy drafts whose recording is gone
```

`project.yaml` uses the same `key: value` lines as meme files:

```
name: Dec 22 night drive
recording: 2026-12-22 02-08-41.mov
status: active
created: 2026-12-22
```

`recording` is the file name inside the project folder. `status` is `active` or `archived`. `slug` is the folder name, made
once from the name when the project is created (`slugify`, numbered `-2`, `-3` on collision) and never changed by a rename.
The default name is the recording's date and time, e.g. `Dec 22 02:08`.

## Approaches considered

1. **Registry only.** Keep files where they are and add a list mapping recordings to projects. Smallest change, but it leaves
   the clutter the user asked to remove. Rejected.
2. **One folder per recording, path resolvers (chosen).** Each layer gets one module that answers "where does this recording's
   scan / flags / find / cuts / memes go". Code inside a project writes into the project folder. Code given a recording outside
   any project keeps using the old `work/` and `output/cuts/` paths, so nothing breaks before migration.
3. **Move renders too.** Put `output/review/` files in each project. Touches upload, scheduling, stats and the stories pipeline.
   Not worth it now. Rejected for this round.

## Behavior

- **Start a project** (Storydesk `+ PROJECT` or `storypipe project new <recording> [--name]`): creates the folder, moves the
  recording, writes `project.yaml`, then moves any existing scan, flags, find and cuts for that recording into the folder. It also
  moves memes whose `clip:` names that recording into `memes/` and rewrites their `clip:` line to the new path. Starting a
  project for a recording that is already in one is an error.
- **Migrate** (`storypipe project migrate [--dry-run]`): starts a project for every recording under `content/gta/recordings/` or
  `videos/<game>/` that already has memes, a scan, flags, a find or cuts. `--dry-run` prints the moves without making them.
- **Rename / archive / unarchive** (`storypipe project rename <slug> <name>`, `archive <slug>`, `unarchive <slug>`): edit
  `project.yaml` only.
- **Storydesk scan, AI: Find Clips, find, automemes and cuts** run only on a recording inside a project. For anything else
  the server returns "Start a project for this recording first". The CLI still accepts any path you give it explicitly.
- **Meme ids** are unique across `content/gta/memes/` and every `projects/*/memes/`.
- Agents told to write memes for a recording write into that recording's `memes/` folder.

## Constraints

- Go reads `project.yaml`. A Go test feeds real Python output through the Go reader (AGENTS.md definition of done).
- `content/gta/projects/` videos, `scan/` images and `cuts/` clips are added to the `/file/` allowlist in `desk/server.go`.
- `config.yaml` gains `projects_dir: content/gta/projects`, and `desk/paths.go` gains a matching `projectsDir` checked by
  `TestPathsMatchConfig`.
- `content/gta/projects/*/*.mov|mkv|mp4`, `scan/` and `cuts/` are gitignored. `project.yaml`, `flags.json` and `memes/` are tracked.

## Left to the builder

The visual details of the home and project views beyond the mockup, the toast wording, and how the UI remembers the open project
between reloads.
