"""Storydesk's screens name their actions in HTML strings, so a typo is a button that does nothing.
These check every name in desk/ui against the handlers and against the server."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from storypipe import projects, titles

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "desk" / "ui"
FILES = sorted(UI.glob("*.js"))
CODE = "\n".join(f.read_text() for f in FILES)


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
@pytest.mark.parametrize("path", FILES, ids=lambda f: f.name)
def test_every_file_parses(path):
    subprocess.run(["node", "--check", path], check=True)


def test_the_page_loads_every_file_and_the_first_render_comes_last():
    scripts = re.findall(r'<script src="([^"]+)"', (UI / "index.html").read_text())
    assert sorted(scripts) == [f.name for f in FILES]
    assert scripts[-1] == "start.js"


def split(code, i=0):
    """The comma-separated parts of a call or list that starts at code[i], as source text."""
    depth, parts, start, quote = 0, [], i, ""
    while True:
        ch = code[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if depth < 0 or (depth == 0 and ch == "," and not quote):
            parts.append(code[start:i].strip())
            start = i + 1
        if depth < 0:
            return parts
        i += 1


def calls(name):
    return [split(CODE, m.end()) for m in re.finditer(rf"(?<![\w.]){name}\(", CODE)]


def test_every_button_and_field_has_a_handler():
    on = set(re.findall(r"^ON\.(\w+) =", CODE, re.M)) | {"menu"}  # menu is handled by the click listener itself
    buttons = set(re.findall(r'data-a="(\w+)"', CODE)) | set(re.findall(r'data-enter="(\w+)"', CODE))
    for args in calls("btn"):
        buttons |= set(re.findall(r'"(\w+)"', args[1]))
    for args in calls("more"):  # a menu is a list of [label, action, value], some behind a condition
        for item in split(args[1] + "]", 1) if args[1].startswith("[") else []:
            if "[" in item:
                buttons |= set(re.findall(r'"(\w+)"', split(item, item.index("[") + 1)[1]))
    assert {"addMoment", "make", "deleteClip", "archive"} <= buttons  # the search above still finds them
    assert buttons <= on, f"no handler for {sorted(buttons - on)}"
    fields = set(re.findall(r'data-in="(\w+)"', CODE))
    assert len(fields) > 10
    assert fields <= set(re.findall(r"^IN\.(\w+) =", CODE, re.M))


def test_every_action_sent_exists_on_the_server():
    sent = set(re.findall(r'\bdo: "([\w-]+)"', CODE))
    server = (ROOT / "desk" / "server.go").read_text()
    assert len(sent) > 20
    assert not [a for a in sorted(sent) if f'"{a}"' not in server]


def test_beat_drop_uses_typed_number_so_decimals_can_be_typed():
    edit = (UI / "edit.js").read_text()
    assert re.search(r"IN\.drop = \(t\) => \{[^}]*typedNumber", edit, re.S)
    assert "t.valueAsNumber >= 0 && setDrop(t.valueAsNumber)" not in edit


def test_make_blocks_every_late_cue_not_just_voice():
    edit = (UI / "edit.js").read_text()
    assert re.search(r"const lateCue = \(m\) => Draft\.late\(draftOf\(m\)\)\[0\]", edit)
    make = re.search(r"ON\.make = async \(t\) => \{(.*?)^\};", edit, re.M | re.S).group(1)
    assert "lateCue(m)" in make and "lateWords(late)" in make
    assert ".find((c) => /^[mf]$/.test(c.kind))" not in make
    assert "lateCue" in re.search(r"ON\.makeAll = async \(t\) => \{(.*?)^\};", edit, re.M | re.S).group(1)


def test_caption_tab_has_a_youtube_title_field():
    edit = (UI / "edit.js").read_text()
    caption = re.search(r"function captionTab\(m, f\) \{(.*?)^\}", edit, re.M | re.S).group(1)
    assert 'data-in="youtubeTitle"' in caption
    assert f'maxlength="{titles.LIMIT}"' in caption and f"> {titles.LIMIT} ?" in caption
    assert "f.title || f.caption" in caption  # what YouTube gets when the box is blank
    offered = re.search(r"const TITLE_PATTERNS = (.*?)\];", edit, re.S).group(1)
    assert re.findall(r'\["([\w-]+)"', offered) == list(titles.PATTERNS)
    assert "YouTube title pattern" in (UI / "stats.js").read_text()


def test_a_reworded_or_cleared_youtube_title_drops_its_pattern():
    handler = re.search(r"IN\.youtubeTitle = (\(t\) => \{.*?^\});", (UI / "edit.js").read_text(), re.M | re.S).group(1)
    draft = "caption: one\nyoutube_title: Old words\ntitle_pattern: hidden-detail\n---\n"
    script = f"""
      const Draft = require('./desk/ui/draft.js'); let d;
      const draftOf = (m) => m, pickedClip = () => d;
      const setLine = (name, v) => (d = v === "" ? Draft.remove(d, name) : Draft.set(d, name, v));
      const typed = {handler};
      console.log(JSON.stringify(["Old words ", "New words", ""].map((value) => (d = {draft!r}, typed({{ value }}), Draft.fields(d)))));"""
    same, new, blank = json.loads(subprocess.check_output(["node", "-e", script], cwd=ROOT, text=True))
    assert same == {"caption": "one", "youtube_title": "Old words", "title_pattern": "hidden-detail"}
    assert new == {"caption": "one", "youtube_title": "New words"}
    assert blank == {"caption": "one"}


def test_an_unfinished_speed_range_stays_with_its_clip():
    start = re.search(r"^const rampStart = .*$", CODE, re.M).group(0)
    begin = re.search(r"ON\.rampFrom = (.*);$", CODE, re.M).group(1)
    script = f"""
      const S = {{}}, pausedFootage = () => 12; let id = "a"; const pickedClip = () => ({{ id }});
      {start}
      ({begin})(); const own = rampStart(pickedClip()); id = "b";
      console.log(JSON.stringify([own, rampStart(pickedClip())]));"""
    assert json.loads(subprocess.check_output(["node", "-e", script], text=True)) == [12, None]
    assert "function rampList(m, t)" in CODE and "${rampList(m, t)}" in CODE
    assert CODE.count("S.rampFrom =") == 3 and CODE.count("S.rampFrom.at") == 1  # everything else reads rampStart


def test_the_studio_uses_only_functions_the_page_has():
    """Shorts Studio came from the older screens. A helper missing here would only fail when its button is pressed."""
    studio = (UI / "studio.js").read_text()
    for name in ("releaseMedia", "pauseMedia", "openClip"):
        assert f"{name}(" in studio
        assert re.search(rf"^function {name}\(", CODE, re.M)
    for old in ("openOverlay", "selectProject", "pausePreviews", "releasePreviewMedia", "S.open"):
        assert old not in CODE


def test_forgetting_a_post_asks_first():
    unpost = re.search(r"ON\.unpost = async \(t\) => \{(.*?)^\};", (UI / "post.js").read_text(), re.M | re.S).group(1)
    assert re.search(r"if \(await ask\(.*act\(", unpost, re.S)
    for action in ("unpost", "meme-unpost"):
        assert f'"{action}"' in (ROOT / "desk" / "server.go").read_text()


def test_every_sound_is_one_storydesk_makes():
    made = set(re.findall(r"^    (\w+): \(\) =>", (UI / "sfx.js").read_text(), re.M))
    assert {c[0].strip("\"") for c in calls(r"SFX\.play")} == made == {"done", "fail"}


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_a_projects_date_reads_like_a_date():
    names = [projects.default_name(f"2026-12-{day} {clock}-12") for day, clock in (("03", "01-14"), ("21", "00-02"), ("21", "16-02"))]
    code = re.search(r"^const niceDate = .*$", (UI / "clips.js").read_text(), re.M)[0]
    out = subprocess.check_output(["node", "-e", f"{code} console.log(JSON.stringify({json.dumps([*names, 'Duo night 21:30'])}.map(niceDate)))"], text=True)
    assert json.loads(out) == ["Dec 3, 1:14 AM", "Dec 21, 12:02 AM", "Dec 21, 4:02 PM", "Duo night 21:30"]


def test_show_the_folder_opens_one_the_server_makes():
    asked = set(re.findall(r'"((?:content|assets)/[\w/]+)"', CODE))
    made = set(re.findall(r'"([\w/]+)": true', re.search(r"^var dropFolders = .*$", (ROOT / "desk" / "server.go").read_text(), re.M)[0]))
    assert made <= asked
    assert asked - made <= {a for a in asked if (ROOT / a).is_dir()}


def js(name, pattern):
    return re.search(pattern, (UI / name).read_text(), re.M | re.S)[0]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_add_all_saves_each_listed_moment_that_is_not_in_edit_once():
    clips = "clips.js"
    code = "\n".join([
        js("app.js", r"^const count = .*?$"), js("app.js", r"^const sentence = .*?$"),
        js(clips, r"^const sameMoment = .*?$"), js(clips, r"^function momentItems.*?^}"), js(clips, r"^const floor = .*?$"),
        js(clips, r"^const visible = .*?$"), js(clips, r"^const notAdded = .*?$"), js(clips, r"^function addAllButton.*?^}"),
        js(clips, r"^ON\.addAll = .*?^};")])
    script = f"""
      const Draft = require('./desk/ui/draft.js'), ON = {{}}, sent = [], seen = []; let said, n = 0;
      const moment = (start, clip_score) => ({{ start, end: start + 24, clip_score }});
      const f = {{ file: "a.mov", project: "p", moments: [moment(0, 90), moment(100, 80), moment(200, 70), moment(300, 60), moment(400, 20), moment(500, 50)] }};
      // the clip at 100 was trimmed in Edit, the one at 520 only touches the last moment
      const S = {{ sort: "score", floor: "", gone: new Map(), data: {{ memes: [
        {{ id: "x", clip: "a.mov", start: "1:45.5", end: "1:53" }}, {{ id: "y", clip: "a.mov", start: "520", end: "550" }}, {{ id: "z", clip: "b.mov", start: "0", end: "24" }}] }} }};
      const flagsOf = () => [], openFootage = () => f, poll = async () => {{}}, btn = (label) => label;
      const render = () => seen.push(addAllButton(f, visible(momentItems(f))));
      const toast = (text, o) => (said = [text, o]);
      const post = async (body) => {{
        sent.push(body);
        if (body.do === "meme-make" && ++n === 2) throw new Error("disk is full");
        return `made clip-${{n}} in Memes`;
      }};
      {code}
      render();
      ON.addAll().then(async () => {{
        const added = said[0];
        await said[1].undo();
        console.log(JSON.stringify({{ seen, added, undone: said[0], sent }}));
      }});"""
    out = json.loads(subprocess.check_output(["node", "-e", script], cwd=ROOT, text=True))
    assert out["seen"][:5] == ["Add all 4 to Edit", *(f"Adding {i} of 4" for i in range(1, 5))]
    made = [json.loads(b["text"]) for b in out["sent"] if b["do"] == "meme-make"]
    assert made == [{"t": t, "end": t + 24} for t in (0, 200, 300, 500)]  # not the trimmed one, not the low score
    assert out["added"] == "3 clips added, 1 didn't work. Disk is full"
    assert [(b["key"], b["text"]) for b in out["sent"] if b["do"] == "meme-delete"] == [(f"clip-{i}", "undo") for i in (1, 3, 4)]
    assert out["undone"] == "3 clips taken back out of Edit"
