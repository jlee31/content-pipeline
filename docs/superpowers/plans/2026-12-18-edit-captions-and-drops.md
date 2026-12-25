# Edit Captions and Beat Drops Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make GTA memes in the "edit" style: a song or sound clipped from YouTube with a beat drop at a chosen moment, and big glowing captions that reveal word by word with the previous line ghosted behind them.

**Architecture:** A new `storypipe/sound.py` downloads a YouTube audio range with yt-dlp, trims it with ffmpeg into `assets/sounds/<name>.m4a`, and writes a `<name>.json` sidecar (source URL, title, drop offset). `storypipe/meme.py` gets two new header fields (`sound:`, `drop:`) and one new body cue (`edit:`). It aligns the sound's drop to the clip's drop, muffles the music before the drop, ducks the game after it and flashes white on the drop. The glowing captions are Pillow PNGs overlaid with `enable=between(...)`, the same mechanism `beat_png` uses.

**Tech Stack:** Python 3, yt-dlp (Python API), ffmpeg/ffprobe (Homebrew build, no libass), Pillow, pytest.

**Spec:** This plan is the spec. It came out of a conversation where the user showed a "John Wick" edit Short (green glowing `YES SIR, I` over a ghosted purple `STRUCK MY SON.`) and asked for that caption look plus beat-drop audio "picked from YouTube".

## Global Constraints

- Read `AGENTS.md` "Definition of done" first. In short: paste real output from `.venv/bin/pytest -q` and `cd desk && go test ./...`, run one red-on-purpose check before claiming done, and list what the tests don't cover.
- Many small commits, one per task at minimum (AGENTS.md "Commits").
- Downloaded audio is copyrighted. Never commit it: add `assets/sounds/*.m4a` and `assets/sounds/*.json` to `.gitignore` and keep `assets/sounds/.gitkeep`.
- Tests must not touch the network. The yt-dlp call goes through one function, `sound.download`, which the tests monkeypatch.
- Existing memes without `sound:`, `drop:` or `edit:` must render with exactly the same ffmpeg command as before.
- Times in a meme file are **output** seconds, as they are for beats and sfx. Times on the `sound` command line are **YouTube video** seconds. Both accept `ss`, `m:ss.s` or `h:mm:ss`; reuse `meme.seconds`.
- Edit captions: ALL CAPS, no emoji (strip them with `meme._EMOJI`), no markdown. The AGENTS.md caption rules (no real people's names, slurs or real tragedies) still apply to what agents write.
- Storydesk (Go/UI) is out of scope. Do not touch `desk/`.

## Review Focus

1. **The sound is shorter than the clip once aligned.** The video must still be full length: pad the sound with silence (`apad`) and never let the audio end the render early. This is pinned by `test_short_sound_still_renders_full_length` in Task 2.
2. **The drop is earlier in the clip than in the sound** (negative offset). The sound must be trimmed from its start, not delayed by a negative amount, which ffmpeg rejects. Pinned by `test_drop_earlier_than_sound_trims_sound_start` in Task 2.
3. **Words jump sideways as they reveal.** The layout has to come from the full line, with only the first k words drawn. Pinned by `test_reveal_keeps_word_positions` in Task 3.
4. **A long edit line overflows 1080px.** The font shrinks to fit, down to 64px, then the line wraps to two lines. Pinned by `test_long_edit_line_fits_width` in Task 3.
5. **A meme with none of the new fields.** Its command must be unchanged. Pinned by `test_plain_meme_command_unchanged` in Task 2.

---

### Task 1: `sound` command (YouTube range → trimmed sound + sidecar)

**Files:**
- Create: `storypipe/sound.py`
- Modify: `storypipe/cli.py`: add `"sound"` to the `command` choices, add a `--drop` float argument, dispatch, and a line in the module docstring
- Modify: `requirements.txt` (add `yt-dlp`), `config.yaml` (add `sounds: {dir: assets/sounds}` near `memes:`), `.gitignore`, `AGENTS.md` (a Commands entry), `README.md` (one line under setup if dependencies are listed there)
- Create: `assets/sounds/.gitkeep`
- Test: `tests/test_sound.py`

**Interfaces:**
- Produces:
  - `download(url: str, dest_dir: Path) -> tuple[Path, str]` returns the audio file path and the video title. It is the only network call and uses `yt_dlp.YoutubeDL({"format": "bestaudio/best", "outtmpl": str(dest_dir / "src.%(ext)s"), "quiet": True, "noplaylist": True})` with `extract_info(url, download=True)`.
  - `fetch(cfg, url: str, start: float, end: float, name: str | None = None, drop: float | None = None, force: bool = False) -> Path` returns the `.m4a` path.
  - `info(cfg, name: str) -> dict` returns `{"file": Path, "url": str, "title": str, "start": float, "end": float, "drop": float}`. `name` may include or omit `.m4a`. A missing file raises `SystemExit(f"sound not found: {name}")`.
  - Sidecar `assets/sounds/<name>.json` has exactly those keys except `file`. `drop` is seconds **into the trimmed file**.
- CLI: `python -m storypipe sound <url> <start> <end> [--name x] [--drop T] [--force]`. `--drop` is in YouTube-video time. It prints `sound: <dur>s, drop at <d>s -> assets/sounds/<name>.m4a`.

- [ ] **Step 1: Write the failing tests** in `tests/test_sound.py`. A fixture monkeypatches `sound.download` to write a 10 s sine (`ffmpeg -f lavfi -i sine=f=440:d=10 src.wav`) into `dest_dir` and return `(path, "Some Phonk Song (Slowed)")`, and sets `cfg["sounds"]["dir"]` to `tmp_path`.

```python
def test_fetch_trims_range_and_writes_sidecar(cfg, fake_download):
    out = sound.fetch(cfg, "https://youtu.be/x", 2.0, 7.5, name="phonk", drop=4.0)
    assert out.name == "phonk.m4a"
    assert abs(meme.media_duration(out) - 5.5) < 0.15
    assert json.loads(out.with_suffix(".json").read_text()) == {
        "url": "https://youtu.be/x", "title": "Some Phonk Song (Slowed)", "start": 2.0, "end": 7.5, "drop": 2.0}

def test_default_name_is_slug_of_title_and_drop_defaults_to_zero(cfg, fake_download):
    out = sound.fetch(cfg, "u", 0, 3)
    assert out.stem == "some-phonk-song-slowed"
    assert sound.info(cfg, out.stem)["drop"] == 0.0

def test_rejects_bad_ranges(cfg, fake_download):
    for start, end, drop in [(5, 5, None), (5, 2, None), (2, 6, 7), (2, 6, 1), (0, 61, None)]:
        with pytest.raises(SystemExit):
            sound.fetch(cfg, "u", start, end, name="x", drop=drop)

def test_refuses_overwrite_without_force(cfg, fake_download):
    sound.fetch(cfg, "u", 0, 3, name="x")
    with pytest.raises(SystemExit, match="exists"):
        sound.fetch(cfg, "u", 0, 3, name="x")
    sound.fetch(cfg, "u", 0, 4, name="x", force=True)

def test_info_accepts_name_with_or_without_extension_and_errors_when_missing(cfg, fake_download):
    sound.fetch(cfg, "u", 0, 3, name="x")
    assert sound.info(cfg, "x")["file"] == sound.info(cfg, "x.m4a")["file"]
    with pytest.raises(SystemExit, match="sound not found"):
        sound.info(cfg, "nope")

def test_end_past_video_length_is_a_clear_error(cfg, fake_download):
    with pytest.raises(SystemExit, match="past the end"):
        sound.fetch(cfg, "u", 8, 12, name="x")
```

- [ ] **Step 2: Run them and confirm they fail.** Run `.venv/bin/pytest tests/test_sound.py -q`. Expected: FAIL because `storypipe.sound` doesn't exist yet.

- [ ] **Step 3: Implement `storypipe/sound.py`.** Rules:
  - The range must satisfy `end > start` and `end - start <= 60`. `drop`, if given, must satisfy `start <= drop < end`.
  - Check `end` against the downloaded file's `meme.media_duration` and raise "past the end of the video" if it's longer.
  - Trim with `ffmpeg -ss start -to end -i src -af loudnorm=I=-14:TP=-1.5:LRA=11 -c:a aac -b:a 192k -ar 48000 -ac 2 dest`. Work in a `TemporaryDirectory` and write the output only after the trim succeeds.
  - Make the slug with `re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48]`.
  - Use `cfg["sounds"]["dir"]` relative to `ROOT` (an absolute path is used as-is) and create it if it's missing.

- [ ] **Step 4: Wire the CLI, dependencies and docs.** Install with `.venv/bin/pip install yt-dlp`. Add an AGENTS.md Commands bullet, for example: ``- `sound <youtube-url> <start> <end> [--name x] [--drop T]`: clip a song range into `assets/sounds/` for a meme's `sound:` field; `--drop` is where the beat drops (video time). Audio may get Content ID claimed or muted.``

- [ ] **Step 5: Run the tests and confirm they pass.** Run `.venv/bin/pytest tests/test_sound.py -q`. Expected: all pass. Then do one manual check with a real URL the user picks: `.venv/bin/python -m storypipe sound <url> 0:30 0:45 --name try --drop 0:36`. Listen to the file, then delete it.

- [ ] **Step 6: Commit.** Run `git add storypipe/sound.py storypipe/cli.py tests/test_sound.py requirements.txt config.yaml .gitignore assets/sounds/.gitkeep AGENTS.md README.md`, then `git commit -m "Sound: clip a YouTube audio range into assets/sounds with a drop marker"`.

---

### Task 2: `sound:` + `drop:` in memes (aligned drop, muffled build, flash)

**Files:**
- Modify: `storypipe/meme.py`: `KEYS`, `parse`, `build_cmd`, `run`, `post_text`, and the module docstring
- Modify: `AGENTS.md`: add the two fields to the meme format block under "GTA 6 clips"
- Test: `tests/test_meme_drop.py`

**Interfaces:**
- Consumes: `sound.info(cfg, name) -> {"file", "url", "title", "start", "end", "drop"}` from Task 1.
- Produces:
  - `parse` now takes an optional config: `parse(path, cfg=None)`. When the file has `sound:`, `cfg` is required, and `parse` falls back to `config.load()` if it's `None`. It adds `meme["sound"]` (the info dict, or `None`) and `meme["drop"]` (a float in output seconds, or `None`).
  - `DROP_FLASH = 0.08`, `PRE_DROP_LOWPASS = 500`, `PRE_DROP_MUSIC_VOL = 0.5` and `POST_DROP_GAME_VOL = 0.35` are module constants.
  - Callers that already pass `cfg` (`run`, `preview_caption`) now pass it to `parse`.

Behavior:
- `sound: <name>` loads `info`. `drop: <time>` sets the output time where the sound's drop lands. It defaults to `0` when `sound:` is set, and `drop:` without `sound:` is an error. Validate `0 <= drop < duration`.
- Alignment uses `offset = drop - sound["drop"]`. If `offset >= 0`, delay the sound with `adelay=ms|ms`. If it's negative, trim the sound's start with `atrim=start=-offset`. In both cases add `asetpts=PTS-STARTPTS,apad,atrim=0:dur`.
- When `drop > 0`:
  - Music before the drop: `lowpass=f=500:enable='lt(t,D)'` and `volume='if(lt(t,D),0.5,1)':eval=frame`.
  - Game after the drop: `volume='if(lt(t,D),1,0.35)':eval=frame`.
  - Video: a full-frame white `color=c=white:s=WxH` input overlaid with `enable='between(t,D,D+0.08)'` after the beats.
  - When `drop == 0`, skip all three: the music starts on the drop.
- Use `D` formatted with `:.3f` everywhere.
- Audio mixing: with `sound:` set, `audio: game` or `both` mixes game and sound, and `audio: music` plays the sound only. The sound replaces `pick_music`, so `run` must not call `pick_music` when `meme["sound"]` is set.
- `post_text` appends `Sound: <title>` when a sound is set.

- [ ] **Step 1: Write the failing tests** in `tests/test_meme_drop.py`. Write the sound fixture with `sound.fetch` and a monkeypatched `download`, as in Task 1. Build the config like `tests/test_meme_cc.py` does and add a `sounds` dir pointing at `tmp_path`.

```python
def test_parse_resolves_sound_and_drop(...):
    m = meme.parse(write("clip: x\nstart: 0\nend: 8\nsound: phonk\ndrop: 3.5\n---\n"), cfg)
    assert m["sound"]["file"].name == "phonk.m4a" and m["drop"] == 3.5

@pytest.mark.parametrize("head", ["drop: 2", "sound: phonk\ndrop: 9", "sound: nope"])
def test_parse_rejects_bad_sound_fields(head, ...): ...   # SystemExit each

def test_drop_aligns_sound_and_muffles_build(...):   # sound drop at 2.0 in file, meme drop 3.5 -> adelay=1500|1500
    graph = graph_of(build_cmd(...))
    assert "adelay=1500|1500" in graph
    assert "lowpass=f=500:enable='lt(t,3.500)'" in graph
    assert "volume='if(lt(t,3.500),1,0.35)':eval=frame" in graph
    assert "enable='between(t,3.500,3.580)'" in graph

def test_drop_earlier_than_sound_trims_sound_start(...):  # sound drop 2.0, meme drop 0.5
    assert "atrim=start=1.500" in graph and "adelay" not in sound_chain

def test_drop_zero_has_no_muffle_or_flash(...):
    assert "lowpass" not in graph and "color=c=white" not in " ".join(cmd)

def test_audio_music_with_sound_drops_game_audio(...):
    assert "[0:a:0]" not in graph

def test_plain_meme_command_unchanged(...):
    # build_cmd on a meme dict without the new keys (meme.get("sound") is None) == the command captured
    # from the pre-change code for the same dict; capture it once by running on `git stash`ed meme.py and paste it.

def test_short_sound_still_renders_full_length(tmp_path, ...):
    # Real ffmpeg: a 6 s testsrc+sine clip, a 1.5 s sound, drop 2.0, audio: music.
    # Run build_cmd's command and assert ffprobe duration of the output is within 0.1 s of 6.

def test_drop_render_runs_in_ffmpeg(tmp_path, ...):
    # Same real clip, audio: game, drop 2.0, one edit-free beat: command exits 0 (catches filter syntax).

def test_post_text_credits_sound(...):
    assert "Sound: Some Phonk Song (Slowed)" in meme.post_text(cfg, m, None)
```

- [ ] **Step 2: Run them and confirm they fail.** Run `.venv/bin/pytest tests/test_meme_drop.py -q`. Expected: FAIL. Then capture the golden command for `test_plain_meme_command_unchanged` from the unchanged code.

- [ ] **Step 3: Implement it in `meme.py`.** Put the sound input after the music block, so `next_in` ordering stays consistent. Use the asplit/sidechain code path only for sfx, as it is today. The sound is another bed: its label goes into `beds` the way `[music]` does.

- [ ] **Step 4: Run the tests.** Run `.venv/bin/pytest -q`. Expected: the whole suite passes, including `test_meme_cc.py` and `test_pipeline.py`.

- [ ] **Step 5: Do a manual render.** Write a meme with `sound:` and `drop:` on a real recording, run `.venv/bin/python -m storypipe meme <file>`, and watch the result: the music should be muffled before the drop, slam in on it, and flash white. Afterwards, delete this test render's `output/review/` files by hand (don't use `posted`, because it was never uploaded) and say so in the report.

- [ ] **Step 6: Commit.** Run `git commit -m "Memes: sound: and drop: fields align a clipped song's drop with the clip"`.

---

### Task 3: `edit:` glowing word-by-word captions with a ghosted previous line

**Files:**
- Modify: `storypipe/meme.py`: parse the `edit:` body cue, add `edit_frames`, `edit_png` and the overlays in `build_cmd`, and include edits in the thumbnail time in `run`
- Modify: `config.yaml` (`memes:`), `AGENTS.md` (the meme body example and a note in "Captions" that `edit:` lines follow the same no-names/no-tragedy rules)
- Test: `tests/test_meme_edit.py`

**Interfaces:**
- Consumes: `meme["drop"]` from Task 2 (only for the docs example. Edits don't depend on it).
- Produces:
  - Body syntax `a[-b] | edit:YES SIR, I` adds `(a, b, text)` to `meme["edits"]`. `text` is uppercased and emoji are stripped. `b` defaults to the next edit's start or `a + EDIT_HOLD` (`EDIT_HOLD = 2.5`), whichever comes first, capped at the duration. `parse` always sets `meme["edits"]`, using `[]` when there are none.
  - `edit_frames(edits: list[tuple[float, float, str]]) -> list[tuple[float, float, int, str, str | None]]` returns `(t0, t1, words_shown, line_text, ghost_text)`. Line k with n words reveals word i (0-based) at `a + i * step`, where `step = min(0.3, (b - a) * 0.6 / n)`. Each frame lasts until the next reveal, and the last one lasts until `b`. `ghost_text` is the previous edit's text when that edit ended at or after `a - 0.5`, otherwise `None`.
  - `edit_png(cfg, line_text: str, words_shown: int, ghost_text: str | None, dest: Path) -> None` draws a transparent W×H canvas.
- Config, added under `memes:`:

```yaml
  edit_font: /System/Library/Fonts/Supplemental/Arial Black.ttf  # edit: captions (glowing, word by word)
  edit_size: 110
  edit_color: "#B6FF8A"   # letter fill
  edit_glow: "#39FF14"    # neon glow behind the letters
  edit_ghost: "#C77DFF"   # previous line, faded behind the current one
```

Drawing rules for `edit_png`, which the tests can't fully pin down:
- **Layout comes first, from the full `line_text`.** Space the letters out by drawing each character and advancing by `textlength(ch) + size * 0.06`. Shrink by 6px steps until the line fits `W - 2*PAD`. At 64px, wrap into two lines at the word boundary closest to the middle. Lines are centered on `x = W/2`, and the block's middle sits at `y = H * 0.48`.
- **Then draw only the first `words_shown` words**, at their full-layout positions.
- **Glow:** draw the visible letters in `edit_glow` on their own layer, blur it with `ImageFilter.GaussianBlur(size * 0.18)`, and alpha-composite it twice. Then add the crisp letters in `edit_color`.
- **Ghost:** draw the full `ghost_text` with the same layout rules, in `edit_ghost` at alpha 110. Center it at `y + size * 0.55`, blur it with `GaussianBlur(2)`, and composite it **below** the current line.

- [ ] **Step 1: Write the failing tests.**

```python
def test_parse_edit_lines_uppercase_strip_emoji_and_default_ends(...):
    m = parse("...---\n1 | edit:yes sir, i 😭\n2.2 | edit:struck my son.\n")
    assert m["edits"] == [(1.0, 2.2, "YES SIR, I"), (2.2, 4.7, "STRUCK MY SON.")]

def test_edit_frames_reveal_words_and_ghost_previous_line():
    f = meme.edit_frames([(0.0, 2.0, "YES SIR, I"), (2.0, 4.0, "STRUCK MY SON.")])
    assert [x[2] for x in f[:3]] == [1, 2, 3]
    assert f[0][:2] == (0.0, 0.3) and f[2][1] == 2.0
    assert f[3][4] == "YES SIR, I" and f[0][4] is None

def test_no_ghost_after_a_gap():
    f = meme.edit_frames([(0.0, 1.0, "A"), (2.0, 3.0, "B")])
    assert f[-1][4] is None

def test_edit_png_glows_green_and_ghosts_purple(tmp_path):   # count pixels near edit_glow hue and edit_ghost hue
def test_reveal_keeps_word_positions(tmp_path):            # leftmost lit column for words_shown=1 == for words_shown=3
def test_long_edit_line_fits_width(tmp_path):              # 12-word line: no opaque pixel in the outer PAD columns
def test_build_cmd_overlays_each_edit_frame(...):          # one -loop input per frame; enable='between(t,0.000,0.300)' present
def test_edit_render_runs_in_ffmpeg(tmp_path, ...):        # real 4 s clip with two edit lines exits 0
```

- [ ] **Step 2: Run them and confirm they fail.** Run `.venv/bin/pytest tests/test_meme_edit.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement it.** Overlay the edit frames after the beats and before the reactions and the drop flash, so the flash covers the text for its 80 ms.

- [ ] **Step 4: Run the tests.** Run `.venv/bin/pytest -q`. Expected: all pass.

- [ ] **Step 5: Do a manual check.** Render one meme with two `edit:` lines plus `sound:`/`drop:`. Extract a frame mid-reveal with `ffmpeg -ss <t> -i out.mp4 -frames:v 1 frame.png` and look at it next to the reference screenshot at `~/Downloads/The name John Wick terrifies them #foryou #shorts #edits - YouTube.png`. Check for green glow, a readable ghost line below it, and no jitter between frames.

- [ ] **Step 6: Commit.** Run `git commit -m "Memes: edit: captions glow and reveal word by word over a ghosted previous line"`.

---

## Finish

- Run `cd desk && go test ./...` and `.venv/bin/pytest -q`. Paste the real output.
- Red check: change `step = min(0.3, ...)` to `0.4`, confirm `test_edit_frames_reveal_words_and_ghost_previous_line` goes red, then revert.
- Things the tests do not cover, to list in the report:
  - Real YouTube downloads (yt-dlp is mocked).
  - Content ID or muting on upload.
  - How the glow looks (only pixel counts are checked).
  - Storydesk's Memes editor: it has no UI for `sound:`, `drop:` or `edit:` yet. Those fields are edited in the `.md` by hand.
  - Automatic beat detection: edit words are timed by hand with ranges.
  - The `automemes` and scout agents don't know about these fields. `CAPTIONS.md` is unchanged.
