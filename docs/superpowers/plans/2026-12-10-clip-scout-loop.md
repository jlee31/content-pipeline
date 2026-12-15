# Clip Scout Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. (Codex: do the tasks in order, one commit per task, run the full test suite before each commit.)

**Goal:** Replace the free-roaming `automemes` agent with a fixed Python loop that makes **better clips for fewer
tokens**: tighter cuts, more caption choice, finishing touches and examples from what got views. The loop becomes the
default only after it beats or ties the old agent in a side-by-side review.

**Architecture:** One new helper, `llm.ask()`, runs a single model call with attached images on the user's existing
Claude or Codex login, returns the reply text and appends token usage to `work/agent/usage.jsonl`. A new
`storypipe/scout.py` uses the existing `clip_review.review()` scores to pick keepers. `--drafts-only` (what Storydesk
runs) writes drafts with no extra model calls. The full mode makes two `ask()` calls per keeper (locate the payoff,
then cut + caption), validates the JSON, retries once and renders with `meme.run()`.

**Tech Stack:** Python 3 stdlib + existing storypipe modules, `claude -p` / `codex exec` CLIs, pytest.

**Spec:** this document. The design was agreed in conversation on 2026-12-10 and is summarized under "Design".

## Design

**Why:** cut the tokens clip scouting uses. Today `automemes` (`storypipe/agent.py:85`) runs in two passes.
First `clip_review.review()` scores every candidate's frame sheet. Then a full Claude Code / Codex agent re-reads
those sheets, runs `peek` as often as it likes, writes meme files and renders them. On each of its turns it also
carries the CLI's full system prompt and tool list.

**Approaches considered:**
- *LangGraph loop* (Codex's suggestion): it gives the same fixed graph, but calls the model API directly, so it needs
  an API key billed per token instead of the user's Claude/Codex login. Its extras (checkpointing, human
  interrupts) duplicate what Storydesk already does. Rejected for now.
- *Plain Python fixed loop, single-shot CLI calls* (**chosen**): same token savings, stays on the login, no new
  dependencies, fits `llm.py`.
- *Keep the agent and only trim its prompt:* smaller saving, and the exploration stays unbounded.

**Decisions:**
- Measure first: usage logging lands before the new loop, and the legacy agent stays available behind `--legacy`
  so the two can be compared on the same recording.
- `--drafts-only` adds one image call per keeper, a payoff check (the same "locate" call full mode uses), so weak
  drafts are dropped as the agent does today. Drafts keep the reviewed 30 s range and an empty caption.
- **Where it should beat the agent** (each item below is enforced in code, not just asked for in a prompt):
  - *Tighter cuts:* a third look at about 4 frames/s around the payoff. Start/end must land within 0.5 s of a
    frame the model saw. The first second must have motion according to the scan's motion signal (free, no
    tokens). AGENTS.md says "no dead lead-in", and the agent doesn't check this.
  - *Better captions:* the model writes 5 captions. A separate text-only call (cheap, no image) picks the best one,
    with the clip's events and AGENTS.md's caption rules in the prompt. A strong runner-up becomes a second meme on
    the same moment, which restores the agent's "several captions per moment".
  - *Finishing touches:* the cut call also picks `speed` (0.5 for slow-mo payoffs), `layout`, `zoom`, `audio` and
    at most one sound effect from `assets/soundeffects/`, validated against the real file list.
  - *Long-form when earned:* if the locate step reports 2+ escalating stages, 30-60 s is allowed (AGENTS.md rule).
  - *Learns from views:* when the stats table (T9) has 5+ public memes, the caption prompt includes the top 5
    captions by kept-at-3s and views as examples.
- Full mode: at most 5 `ask()` calls per keeper. Image calls: locate, cut, and a close-up of the payoff. Text calls:
  pick a caption, plus one retry of whichever call returned invalid output. That's still a fraction of the agent's
  open-ended turns.
- **Quality gate:** `automemes` keeps the legacy agent as the default until Task 8's side-by-side review on real
  recordings shows the loop is at least as good. Then the default flips.

## Global Constraints

- No new dependencies. No LangChain/LangGraph.
- Every model call in clip scouting goes through `llm.ask()`; nothing else in the repo shells out to `claude`/`codex` for clip scouting.
- Providers: `claude` and `openrouter` (both via the `claude` CLI) and `codex`, chosen by `llm.choice(cfg, "automemes", use)`; `config.yaml` has `agents.automemes: codex`.
- Never overwrite an existing `content/gta/memes/*.md` file.
- Unchanged command lines and output: `automemes <rec> [--flags] [--drafts-only] [--llm X]` prints `RESULT: <name> <seconds>s` / `SKIPPED: <reason>` lines, and `agent.memes()` returns `[(kind, rest), ...]`. Storydesk (`desk/server.go:983-1003`) must not need changes.
- Draft names: `<recording stem with runs of non-alphanumerics replaced by "-">-<peak seconds as int>`, e.g. `2026-12-03-01-14-12-4122`. Collisions get `-2`, `-3`, ...
- Caption rules are copied verbatim from AGENTS.md's `**Captions:**` paragraph (lines 171-176) into the prompt.
- Tests never run real CLIs, ffmpeg or the network: monkeypatch `subprocess.run`, `scan.contact_sheet`, `clip_review.review`, `meme.run`.
- Many small commits (AGENTS.md "Commits").

## Review Focus

1. The model replies with prose around the JSON, a ```` ```json ```` fence or invalid JSON: strip fences, parse. On failure that keeper is SKIPPED with a reason, and the rest of the run continues (Task 4 test).
2. The model's start/end falls outside the reviewed window, has end <= start, or runs past the recording's end: rejected by `validate_cut`, retried once, then SKIPPED (Task 4 test).
3. A draft name already exists, or an existing meme file for the same clip already covers most of the range: never overwrite. Use a suffix for a name clash, and skip a range that overlaps an existing one by more than 50% (Task 3 test).
4. Codex and Claude both receive the images. Codex gets `--image=<path>` flags placed after the prompt, so its variadic `-i` can't swallow the prompt. Claude gets absolute paths in the prompt and the Read tool (Task 1 test).
5. Usage output that can't be parsed (an older CLI, an OpenRouter reply without `usage`) logs a row with null counts and never fails the call (Task 1 test).

---

### Task 1: `llm.ask()` single-shot call + usage log

**Files:**
- Create: `storypipe/usage.py`
- Modify: `storypipe/llm.py` (add `ask`, `claude_reply`, `codex_reply`)
- Modify: `storypipe/clip_review.py:117-150` and `storypipe/flag_window.py:28-70` to call `llm.ask()` instead of `llm.launch()` + `subprocess.run`
- Test: `tests/test_llm.py`, `tests/test_usage.py`, existing `tests/test_clip_review.py`

**Interfaces:**
- Produces: `usage.record(cfg, task: str, provider: str, model: str | None, tokens: dict | None, seconds: float) -> None`. It appends one JSON line `{"at", "task", "provider", "model", "input", "cached", "output", "cost_usd", "seconds"}` to `cfg["work_dir"]/agent/usage.jsonl`, with null counts when `tokens` is None.
- Produces: `usage.summary(cfg, days: float = 7) -> list[dict]`, one dict per task: `{"task", "calls", "input", "cached", "output", "cost_usd"}`, with nulls counted as 0.
- Produces: `llm.ask(cfg, task: str, prompt: str, images: Sequence[Path] = (), use: str | None = None, *, timeout: int = 900) -> str`. It returns the model's final text and raises `SystemExit` on a non-zero exit or an error reply.
- Produces: `llm.claude_reply(stdout: str) -> tuple[str, dict | None]` and `llm.codex_reply(jsonl: str, last_message: str) -> tuple[str, dict | None]`. The dict has keys `input`, `cached`, `output`, `cost_usd`.

- [ ] **Step 1: Capture real output fixtures.** Run once, by hand:
  `claude -p "reply ok" --output-format json > tests/fixtures/claude_reply.json` and
  `codex exec --json -o /tmp/last.txt "reply ok" > tests/fixtures/codex_reply.jsonl`. Trim nothing. If the field names differ from those assumed below, follow the fixtures.

- [ ] **Step 2: Write failing tests** in `tests/test_llm.py` / `tests/test_usage.py`:

```python
def test_claude_reply_reads_result_and_usage():
    text, tok = llm.claude_reply((FIX / "claude_reply.json").read_text())
    assert text.strip()
    assert tok["input"] > 0 and tok["output"] > 0   # input = input_tokens + cache_creation_input_tokens; cached = cache_read_input_tokens

def test_codex_reply_sums_turn_usage():
    text, tok = llm.codex_reply((FIX / "codex_reply.jsonl").read_text(), "ok")
    assert text == "ok" and tok["output"] > 0      # sums every {"type": "turn.completed", "usage": {...}} event

def test_unparseable_usage_is_none_not_an_error():
    assert llm.claude_reply('{"result": "hi"}') == ("hi", None)
    assert llm.codex_reply("not json\n", "hi") == ("hi", None)

def test_ask_claude_puts_image_paths_in_prompt_and_logs_usage(tmp_path, monkeypatch):
    # fake subprocess.run returns the claude fixture; assert cmd has "--output-format", "json", "--tools", "Read",
    # "--system-prompt"; the prompt (cmd[2]) ends with "Images, in order:\n1. <abs path>"; one line appended to usage.jsonl

def test_ask_codex_attaches_images_after_the_prompt(tmp_path, monkeypatch):
    # cfg {"agents": {"provider": "codex"}}; assert cmd[:2] == ["codex", "exec"], "--json" in cmd, "read-only" in cmd,
    # the prompt index < index of every "--image=<abs path>"; reply text comes from the -o file

def test_ask_raises_on_nonzero_exit(tmp_path, monkeypatch): ...

def test_summary_groups_by_task_and_window(tmp_path):
    # 3 rows: two "automemes" today, one 10 days old; summary(cfg, days=7) -> one row, calls == 2
```

- [ ] **Step 3: Run** `.venv/bin/python -m pytest -q tests/test_llm.py tests/test_usage.py`. Expected: the new tests FAIL.

- [ ] **Step 4: Implement.** Command lines:
  - claude/openrouter: `["claude", "-p", prompt_with_paths, "--output-format", "json", "--tools", "Read", "--allowedTools", "Read", "--system-prompt", SCOUT_SYSTEM, *extra]`, run with `env_for(cfg, task, use)`, where `SCOUT_SYSTEM = "You review gameplay frame sheets. Open the listed images with Read. Reply with exactly the format asked for and nothing else."`
  - codex: `["codex", "exec", "--color", "never", "--sandbox", "read-only", "-C", str(ROOT), "--json", "-o", <tmp file>, *(["--model", m] if m), prompt_with_paths, *[f"--image={p}" for p in images]]`.
  - Both providers get `"\n\nImages, in order:\n" + numbered absolute paths` appended to the prompt. `ask` times the call and calls `usage.record`.

- [ ] **Step 5: Switch `clip_review.review` and `flag_window.resolve` to `llm.ask(cfg, "automemes", prompt, [sheets...], use)`.** Keep their prompts and parsing. Existing `tests/test_clip_review.py` and `tests/test_flags.py` must still pass; update their fakes if they patch `subprocess.run`.

- [ ] **Step 6: Run** `.venv/bin/python -m pytest -q tests`. Expected: all PASS.

- [ ] **Step 7: Commit** `llm.ask: single-shot model call with images and a token usage log`.

### Task 2: Legacy agent logs its usage too (baseline)

**Files:**
- Modify: `storypipe/agent.py:85-165` (`memes`), `storypipe/llm.py:119` (`launch` gains `json_out: bool = False`)
- Test: `tests/test_automemes.py`

**Interfaces:**
- Consumes: `llm.claude_reply`, `llm.codex_reply`, `usage.record` (Task 1).
- Produces: no new interface. This task only makes the current agent path record one usage row per run, with task `"automemes-legacy"`.

- [ ] **Step 1: Failing test** `test_legacy_automemes_records_usage`: fake `subprocess.run` writes the claude fixture with `result` = `"RESULT: crash-pov 12.0s"` to stdout. Assert `agent.memes(...)` returns `[("RESULT", "crash-pov 12.0s")]` and `usage.jsonl` has one `"automemes-legacy"` row. Add the same test for codex (`--json`, `-o` file).
- [ ] **Step 2: Run it, expect FAIL.**
- [ ] **Step 3: Implement.** `launch(..., json_out=True)` adds `--output-format json` (claude) or `--json -o <work/agent/memes-<stem>.last.txt>` (codex). `memes()` parses the result text from the reply for `parse_results`, still writes the raw output to the log, and records usage.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q tests`. Expected: PASS.
- [ ] **Step 5: Commit** `automemes: record the legacy agent's token usage`.

### Task 3: `scout.drafts()`: keepers to draft files, no extra model calls

**Files:**
- Create: `storypipe/scout.py`
- Test: `tests/test_scout.py`

**Interfaces:**
- Consumes: `clip_review.review(cfg, video, data, use) -> dict` (its `moments` have `peak`, `start`, `end`, `clip_score`, `clip_reason`, `must_flag`), `scan.scan(cfg, video)`, `scan.scan_path`, `flags.load`, `flag_window.resolve(cfg, video, flag, duration, use) -> (start, end)`, `background.probe_duration(path)`.
- Produces: `scout.keepers(cfg, video: Path, use=None, only_flags=False) -> list[dict]`. Each dict has `{"peak": int, "start": float, "end": float, "reason": str, "note": str}`, sorted by peak.
  - Scanned and not `only_flags`: moments with `clip_score >= 70`, plus every flag (`note` from the flag). A flag matches a moment when `abs(peak - int(f["t"])) <= 3`; otherwise its window comes from `flag_window.resolve`.
  - `only_flags`, or a recording that isn't scanned: flags only, using `probe_duration` for the duration.
  - Peaks within 3 s of each other are deduplicated; a flag wins.
- Produces: `scout.draft_name(video: Path, peak: int) -> str`, and `scout.free_path(cfg, name: str) -> Path` (adds `-2`, `-3`... on a clash).
- Produces: `scout.covered(cfg, video: Path, start: float, end: float) -> bool`. True when an existing `content/gta/memes/*.md` with the same `clip` overlaps `[start, end]` by more than 50% of the new range. Use `meme.parse` and skip files that fail to parse.
- Produces: `scout.write_meme(path: Path, video: Path, start: float, end: float, caption: str = "", beats: list[tuple[float, str]] = ()) -> Path`. It writes the header `clip:` (path relative to ROOT when inside it), `start:`, `end:` (as `flags.clock`), `caption:`, then `---` and `<at> | <TEXT>` lines.
- Produces: `scout.drafts(cfg, video, use=None, only_flags=False) -> list[tuple[str, str]]`. It returns `("RESULT", f"{name} {end-start:.1f}s")` per written draft and `("SKIPPED", "<peak>: already covered by an existing meme")` per covered range, or `[("SKIPPED", "No reviewed clips reached editing priority.")]` when there are no keepers.

- [ ] **Step 1: Failing tests** in `tests/test_scout.py` (monkeypatch `clip_review.review`, `scan.scan`, `flag_window.resolve`, `probe_duration`; `cfg` with `memes_dir`, `work_dir` in `tmp_path`; monkeypatch `scout.ROOT`):

```python
def test_keepers_takes_score_70_plus_and_every_flag(): ...      # moments 84 and 60 + flag at t=500 -> peaks [10, 500]
def test_flag_near_a_moment_merges_and_keeps_the_note(): ...    # flag t=11 note "lol" + moment 10 -> one keeper, note "lol"
def test_only_flags_ignores_scan_moments(): ...
def test_draft_name_matches_existing_convention():
    assert scout.draft_name(Path("2026-12-03 01-14-12.mov"), 4122) == "2026-12-03-01-14-12-4122"
def test_drafts_never_overwrite_and_skip_covered_ranges(): ...  # existing <name>.md for another range -> "<name>-2.md";
                                                                # existing meme same clip 0-30 and keeper 2-32 -> SKIPPED
def test_written_draft_parses_as_a_draft():
    # meme.parse(path) succeeds; meme.is_draft(path) is True; start/end round-trip within 0.1s
def test_drafts_make_no_model_calls(): ...                      # monkeypatch llm.ask to raise; drafts() still succeeds
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q tests/test_scout.py`. Expected: FAIL.
- [ ] **Step 3: Implement** `storypipe/scout.py` with the signatures above.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q tests`. Expected: PASS.
- [ ] **Step 5: Commit** `scout: write automemes drafts from reviewed moments without an agent`.

> **Task 3 amendment (quality):** `drafts()` runs Task 4's `locate()` per keeper. A keeper with
> `keep: false` becomes `("SKIPPED", "<peak>: <why>")` and gets no file. Add the test
> `test_drafts_drop_keepers_the_locate_check_rejects`, and replace `test_drafts_make_no_model_calls` with
> `test_drafts_make_one_call_per_keeper`. Task 4 defines `locate`, so do this amendment in Task 4's commit.

### Task 4: `scout.finish()` / `scout.run()`: locate, cut, validate, render

**Files:**
- Modify: `storypipe/scout.py`
- Test: `tests/test_scout.py`

**Interfaces:**
- Consumes: `llm.ask` (Task 1), `scan.contact_sheet(video, start, end, dest, n)`, `trending.manual_context()`, `meme.run(cfg, path) -> float`, plus Task 3's helpers.
- Produces: `scout.parse_json(text: str) -> dict`, which strips a leading/trailing ```` ``` ````/```` ```json ```` fence and raises `ValueError`.
- Produces: `scout.locate(cfg, video, keeper, use=None) -> dict`. A 12-frame sheet over `[start, end]` → `ask`. The reply is `{"keep": bool, "payoff": <absolute seconds>, "stages": int, "why": str}`. A `payoff` outside `[start, end]` counts as `keep: false`.
- Produces: `scout.validate_cut(cut: dict, lo: float, hi: float, long_ok: bool, seen: list[float], first_motion: float) -> list[str]`, which returns readable errors, with an empty list meaning valid. Rules:
  - `lo <= start < end <= hi`
  - `8 <= end - start <= 20`, or `30 <= end - start <= 60` when `long_ok`
  - `start` and `end` each within 0.5 s of a time in `seen` (the timestamps of the frames shown)
  - `first_motion` (the mean scan motion over `[start, start + 1]`, passed in by the caller) `>= MOTION_MIN`. Set `MOTION_MIN` from the scan signal's median over the recording: `first_motion >= median`. Skip this rule when the recording has no signals file.
  - `beats` has at most 2 items, each `{"at": number, "text": str}`, with `0 <= at <= end - start` and `text` of 1-3 words in ALL CAPS
  - `speed` in `[0.5, 2]`, `layout` in `{"fit", "crop"}`, `zoom` in `[1, 1.5]`, `audio` in `{"game", "music", "both"}`
  - `sfx` is null or `{"at": number, "file": <a name in assets/soundeffects/ ending .mp3/.wav>}`
- Produces: `scout.finish(cfg, video, keeper: dict, use=None) -> list[tuple[str, str]]`, returning one `("RESULT", "<name> <seconds>s")` per meme rendered (1 or 2), or `[("SKIPPED", "<peak>: <reason>")]`.
- Produces: `scout.run(cfg, video, use=None, only_flags=False) -> list[tuple[str, str]]`. It runs `finish` per keeper and continues past a keeper that fails.

Algorithm for `finish` (sheets go to `cfg["work_dir"]/scout/<stem>/`):
1. **Locate:** `locate(...)`. If `keep` is false, the result is SKIPPED with `why`. `long_ok = stages >= 2`.
2. **Cut:** take `lo = max(start, payoff - 14)` and `hi = min(end, payoff + 6)`; when `long_ok`, use the whole `[start, end]` widened to at most 60 s. A 12-frame sheet over `[lo, hi]`, plus a **close-up** 8-frame sheet over `[payoff - 2, payoff + 2]` (both images in one `ask`). The prompt includes:
   - the keeper's `reason` and `note`
   - "start 1-3 s before the payoff builds, end ~1.5 s after it lands, something moving in the first second"
   - the sound-effect file list
   - the reply format `{"start", "end", "speed", "layout", "zoom", "audio", "sfx", "beats": [{"at", "text"}], "events": "<one line describing what happens>"}`, with absolute start/end and beat/sfx `at` relative to the clip start
   - `seen` = the timestamps of both sheets
3. If `parse_json` or `validate_cut` fails, re-ask step 2 once with the errors appended. A second failure is SKIPPED with the errors.
4. **Captions:** Task 5's `captions(...)` returns 1-2 captions. If it fails, the result is SKIPPED.
5. For each caption: if `covered(...)` and this is the first caption, the result is SKIPPED. Otherwise `write_meme(free_path(...), ..., caption, beats, options)` (extend `write_meme` with `options: dict` for speed/layout/zoom/audio header lines and an `sfx:` beat line), then `meme.run(cfg, path)`, and the result is RESULT with the rendered duration.

- [ ] **Step 1: Failing tests** (fake `llm.ask` returns queued replies; fake `contact_sheet` touches the file; fake `meme.run` returns 12.0; fake `scout.captions` returns `["me when x"]` unless the test says otherwise):

```python
def test_finish_locate_cut_then_render(): ...           # 2 image ask() calls; the cut call gets 2 images; file has
                                                        # caption, "speed: 0.5", "1.5 | WAIT FOR IT", "6.0 | sfx:vine-boom.mp3"
def test_finish_skips_when_locate_says_no_payoff(): ... # 1 ask() call; SKIPPED contains the "why"
def test_finish_retries_once_on_invalid_cut(): ...      # first cut 25s long -> second valid -> RESULT
def test_finish_gives_up_after_second_invalid_cut(): ...# SKIPPED mentions the rule; no file written
def test_long_form_only_when_locate_reports_stages(): ...# 45s cut: invalid with stages=1, valid with stages=2
def test_cut_must_snap_to_seen_frames(): ...            # start 2s away from any seen timestamp -> error
def test_dead_first_second_rejected(): ...              # signals file with zero motion at start -> error; no signals file -> rule skipped
def test_unknown_sfx_rejected(): ...                    # sfx "airhorn.mp3" not in folder -> error
def test_two_captions_make_two_memes(): ...             # captions returns 2 -> 2 files, 2 RESULT lines, distinct names
def test_finish_handles_fenced_and_garbage_json(): ...  # "```json\n{...}\n```" parses; "sure! here" -> retry path
def test_run_continues_after_one_keeper_fails(): ...    # keeper 1 ask() raises SystemExit -> SKIPPED; keeper 2 RESULT
def test_validate_cut_rules(): ...                      # one assertion per rule above
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** (and the Task 3 amendment).
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q tests`. Expected: PASS.
- [ ] **Step 5: Commit** `scout: locate/cut loop with close-up trim, motion check, finishing options and long-form`.

### Task 5: Captions: 5 candidates, a judge, and examples from what got views

**Files:**
- Modify: `storypipe/scout.py`
- Test: `tests/test_scout.py`

**Interfaces:**
- Consumes: `llm.ask` (text only, no images), `trending.manual_context()`, and `stats.report(cfg)` (T9). Use its rows where `kind == "meme"` and privacy is `public`. Check the row keys in `storypipe/stats.py` before using them.
- Produces: `scout.examples(cfg, n=5) -> list[str]`. It returns the top `n` public meme captions ranked by kept-at-3s, then views, or `[]` when fewer than 5 public memes have stats or the stats DB is missing.
- Produces: `scout.captions(cfg, keeper: dict, events: str, use=None) -> list[str]`. It runs two text-only `ask` calls:
  1. **Write:** 5 captions, given `events`, the keeper's `reason`/`note`, AGENTS.md's caption rules verbatim, `trending.manual_context()` and `examples(cfg)` ("captions that performed well on this channel"). The reply is a JSON list of 5 strings.
  2. **Judge:** given the same `events` and rules plus the 5 captions, rank them. The reply is `{"best": i, "runner_up": i or null, "why": str}`. `runner_up` only when the model rates it nearly as strong; the prompt says so.

  It returns `[best]` or `[best, runner_up]`. Each caption is validated: non-empty, one line, at most 15 words, no names of real people. On invalid output it retries once (it counts toward the per-keeper limit of 5 calls), then raises `ValueError`.

- [ ] **Step 1: Failing tests:**

```python
def test_captions_writes_five_then_judges(): ...        # 2 ask() calls, neither with images; returns [best]
def test_captions_returns_runner_up_when_judged_close(): ...
def test_captions_prompt_includes_top_examples(): ...   # fake stats rows: 6 public memes -> top 5 by kept_3s in prompt
def test_no_examples_without_enough_public_stats(): ... # 3 public memes -> examples() == [] and no examples block
def test_caption_over_15_words_is_rejected(): ...
```

- [ ] **Step 2: Run, expect FAIL.** **Step 3: Implement.** **Step 4: Run** `.venv/bin/python -m pytest -q tests`. Expected: PASS.
- [ ] **Step 5: Commit** `scout: pick captions from 5 candidates with a judge and examples from top-performing memes`.

### Task 6: Wire `automemes` to the scout behind a mode switch

**Files:**
- Modify: `storypipe/agent.py:85` (`memes(cfg, video, use=None, only_flags=False, *, drafts_only=False, mode=None)`), `storypipe/cli.py:74-80, 124-130`, `config.yaml` (`agents:` gains `automemes_mode: legacy  # legacy | scout; flip after Task 8`)
- Test: `tests/test_automemes.py`, `tests/test_flags.py`

**Interfaces:**
- Consumes: `scout.drafts`, `scout.run`.
- Produces: `agent.memes` uses `mode`, which is `mode or cfg["agents"].get("automemes_mode", "legacy")`:
  - `"legacy"` takes today's agent path, unchanged apart from Task 2.
  - `"scout"` with `drafts_only` calls `scout.drafts`; otherwise it calls `scout.run`.
  - It keeps the existing "isn't scanned / has no flags" checks, prints each result line, and returns the list.
- Produces: CLI flag `--mode legacy|scout`, which overrides the config for one run.

- [ ] **Step 1: Update tests.** The existing prompt and codex tests stay on the default (legacy). Add `test_automemes_scout_mode_routes_to_scout`, which monkeypatches `scout.run` / `scout.drafts` and asserts which one is called for each flag combination, with mode set via config and via argument.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q tests` and `cd desk && go test ./...`. Expected: PASS. Storydesk's `automemes --drafts-only` command line is unchanged.
- [ ] **Step 5: Commit** `automemes: add the scout loop behind agents.automemes_mode`.

### Task 7: `usage` command, docs

**Files:**
- Modify: `storypipe/cli.py` (command `usage [--days N]` prints `usage.summary` as a table: task, calls, input, cached, output, cost)
- Modify: `AGENTS.md` (GTA "Commands" bullets for `automemes` and the new `usage` command), `README.md` (the same)
- Test: `tests/test_usage.py`

- [ ] **Step 1: Failing test** `test_usage_command_prints_a_row_per_task` (call `cli.main(["usage", "--days", "7"])` or its equivalent entry point, and capture stdout).
- [ ] **Step 2: Implement; run** `.venv/bin/python -m pytest -q tests`. Expected: PASS.
- [ ] **Step 3: Update AGENTS.md/README.** Cover `agents.automemes_mode`, `--mode`, what the scout loop does (locate, cut with a close-up, 5 captions and a judge, finishing options) and `usage`.
- [ ] **Step 4: Commit** `usage: token totals per task; document the scout loop`.

### Task 8: Side-by-side quality review, then flip the default

**Ask the user before starting: it spends real tokens and needs their judgment.**

- [ ] **Step 1: Generate both sets.** On the 2 scanned recordings in `content/gta/recordings/`, run `automemes <rec> --mode legacy` and `automemes <rec> --mode scout`. Move each run's new `content/gta/memes/*.md` and `output/review/` files into `work/compare/<mode>/` so neither run sees the other's files.
- [ ] **Step 2: Measure** with `usage --days 1`: the tokens per mode and per meme produced.
- [ ] **Step 3: Blind review sheet.** Write `work/compare/review.md`, which pairs memes by overlapping range (each unpaired meme gets its own row). Columns: A / B (randomized, with the key kept in `work/compare/key.json`), with paths to both mp4s. The user watches each pair and marks A, B or tie on four points:
  - Is the cut tight, with no dead lead-in?
  - Is the caption funnier?
  - Would they post it?
  - Overall preference.
- [ ] **Step 4: Decide with the user.** If scout wins or ties overall and uses fewer tokens per meme, set `agents.automemes_mode: scout` in `config.yaml` and commit `automemes: scout loop is the default`. Otherwise, report which points legacy won, and leave the default as is.
- [ ] **Step 5 (only if scout won and the user agrees):** remove the legacy path and `--mode`, keeping the usage logging, and commit separately.

## Out of scope

- LangGraph/LangChain, API-key billing.
- Converting `auto` (story scripts) or `leet` to fixed loops. If this one saves a lot, those are candidates next.
