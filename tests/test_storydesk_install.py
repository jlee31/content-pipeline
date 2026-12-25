import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "desk/macos/install.py"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GOBIN", str(tmp_path / "go/bin"))
    monkeypatch.delenv("STORYDESK_APP_DIR", raising=False)
    (tmp_path / ".Trash").mkdir()
    return tmp_path


def stage(home, version):
    folder = home / version
    contents = folder / "Storydesk.app/Contents"
    (contents / "Resources").mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": version}))
    (contents / "Resources/storydesk").write_text(version)
    (folder / "storydesk").write_text(version + "-cli")
    return folder


def installed(home):
    return ((home / "Applications/Storydesk.app/Contents/Resources/storydesk").read_text(),
            (home / "go/bin/storydesk").read_text())


def test_install_retains_one_matching_pair(home):
    for version in ("one", "two", "three"):
        subprocess.run([sys.executable, INSTALL, stage(home, version)], check=True)
    assert installed(home) == ("three", "three-cli")
    previous = home / "Library/Application Support/Storydesk/previous"
    assert (previous / "Storydesk.app/Contents/Resources/storydesk").read_text() == "two"
    assert (previous / "storydesk").read_text() == "two-cli"


def test_incomplete_build_preserves_installed_pair(home):
    subprocess.run([sys.executable, INSTALL, stage(home, "good")], check=True)
    bad = stage(home, "bad")
    (bad / "storydesk").unlink()
    assert subprocess.run([sys.executable, INSTALL, bad]).returncode != 0
    assert installed(home) == ("good", "good-cli")


def test_rollback_twice_swaps_both_binaries(home):
    for version in ("old", "new"):
        subprocess.run([sys.executable, INSTALL, stage(home, version)], check=True)
    for version in ("old", "new"):
        result = subprocess.run(["make", "rollback"], cwd=ROOT, check=True, text=True, capture_output=True)
        assert version in result.stdout
        assert installed(home) == (version, version + "-cli")
        assert subprocess.check_output(["make", "version"], cwd=ROOT, text=True).strip() == version


def test_rollback_without_backup_preserves_current(home):
    subprocess.run([sys.executable, INSTALL, stage(home, "first")], check=True)
    assert subprocess.run(["make", "rollback"], cwd=ROOT).returncode != 0
    assert installed(home) == ("first", "first-cli")


@pytest.mark.parametrize("jobs", ['[{"running": true}]', '[{}]', 'null', 'invalid', '[]'])
def test_restart_only_stops_confirmed_idle_listener(home, monkeypatch, jobs):
    support = home / "Library/Application Support/Storydesk"
    support.mkdir(parents=True)
    (support / "token").write_text("fixture")
    monkeypatch.setenv("PATH", str(home) + os.pathsep + os.environ["PATH"])
    with subprocess.Popen(["sleep", "10"]) as listener:
        try:
            for name, output in (("lsof", str(listener.pid)),
                                 ("curl", f'{{"pid":{listener.pid},"jobs":{jobs}}}')):
                tool = home / name
                tool.write_text(f"#!/bin/sh\necho '{output}'\n")
                tool.chmod(0o755)
            subprocess.run([ROOT / "scripts/restart-idle-server.sh"], check=True)
            if jobs == '[]':
                assert listener.wait(timeout=2) < 0
            else:
                assert listener.poll() is None
        finally:
            listener.terminate()
