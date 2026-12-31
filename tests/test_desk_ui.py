"""Storydesk's screens name their actions in HTML strings, so a typo is a button that does nothing.
These check every name in desk/ui against the handlers and against the server."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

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


def test_every_button_and_field_has_a_handler():
    on = set(re.findall(r"^ON\.(\w+) =", CODE, re.M)) | {"menu"}  # menu is handled by the click listener itself
    buttons = set(re.findall(r'data-a="(\w+)"', CODE)) | set(re.findall(r'\bbtn\((?:"[^"]*"|[^,"]+), "(\w+)"', CODE))
    assert len(buttons) > 50
    assert buttons <= on, f"no handler for {sorted(buttons - on)}"
    fields = set(re.findall(r'data-in="(\w+)"', CODE))
    assert len(fields) > 10
    assert fields <= set(re.findall(r"^IN\.(\w+) =", CODE, re.M))


def test_every_action_sent_exists_on_the_server():
    sent = set(re.findall(r'\bdo: "([\w-]+)"', CODE))
    server = (ROOT / "desk" / "server.go").read_text()
    assert len(sent) > 20
    assert not [a for a in sorted(sent) if f'"{a}"' not in server]
