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
    if sys.platform != "darwin":
        pytest.skip("make version needs plutil on macOS")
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


@pytest.mark.parametrize("status", ["204", "409", "404", "000"])
def test_restart_requests_conditional_shutdown(home, monkeypatch, status):
    support = home / "Library/Application Support/Storydesk"
    support.mkdir(parents=True)
    (support / "token").write_text("fixture")
    monkeypatch.setenv("PATH", str(home) + os.pathsep + os.environ["PATH"])
    for name, command in (("lsof", "echo 1234"), ("curl", f"""
        case "$*" in
            *fixture*) exit 1 ;;
            *'/api/stop-if-idle') echo {status} ;;
        esac
    """)):
        tool = home / name
        tool.write_text("#!/bin/sh\n" + command)
        tool.chmod(0o755)
    output = subprocess.check_output([ROOT / "scripts/restart-idle-server.sh"], text=True)
    assert ("Stopped" in output) == (status == "204")


def test_failed_build_cleans_only_its_staging_folder(home, monkeypatch):
    # Keep the test independent of the compiler and the shared system temp folder.
    monkeypatch.setenv("PATH", str(home) + os.pathsep + os.environ["PATH"])
    for name, command in (("mktemp", 'mkdir "$HOME/stage" && echo "$HOME/stage"'),
                          ("go", 'touch "$5"\nexit 42')):
        tool = home / name
        tool.write_text("#!/bin/sh\n" + command + "\n")
        tool.chmod(0o755)
    sibling = home / "storydesk-app.other"
    sibling.mkdir()
    result = subprocess.run([ROOT / "desk/macos/build.sh"], cwd=ROOT)
    assert result.returncode == 42
    assert not (home / "stage").exists()
    assert sibling.is_dir()
