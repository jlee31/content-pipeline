"""The Claude Code hook that runs make ci before a push."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).parents[1] / ".claude/hooks/ci-before-push.py"


def git(repo, *args):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          check=True, capture_output=True, text=True, env=env).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "my repo"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts/ci.sh").write_text("echo ran >> ran.txt\necho broken test\nexit 1\n")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "one")
    return root


def hook(command, cwd):
    return subprocess.run([sys.executable, str(HOOK)], capture_output=True, text=True,
                          input=json.dumps({"cwd": str(cwd), "tool_input": {"command": command}}))


@pytest.mark.parametrize("command", ["git push", "rtk git push -u origin x 2>&1 | tail -3", "make ci; git push"])
def test_failing_checks_stop_the_push(repo, command):
    result = hook(command, repo)
    assert result.returncode == 2
    assert "broken test" in result.stderr


def test_push_from_another_folder_is_checked_there(repo, tmp_path):
    for command in (f'cd "{repo}" && git push', f'git -C "{repo}" push'):
        assert hook(command, tmp_path).returncode == 2
    assert (repo / "ran.txt").read_text() == "ran\nran\n"


def test_passing_checks_allow_the_push(repo):
    (repo / "scripts/ci.sh").write_text("exit 0\n")
    assert hook("git push", repo).returncode == 0


@pytest.mark.parametrize("command", ["git status", "git stash push", "git push --dry-run", "git push origin --delete x"])
def test_other_commands_do_not_run_the_checks(repo, command):
    assert hook(command, repo).returncode == 0
    assert not (repo / "ran.txt").exists()


def test_commit_and_push_together_are_split(repo):
    result = hook("git commit -m x && git push", repo)
    assert result.returncode == 2 and "its own command" in result.stderr
    assert not (repo / "ran.txt").exists()


def test_only_the_commit_that_passed_is_skipped(repo):
    (repo / ".git/ci-passed").write_text(git(repo, "rev-parse", "HEAD") + "\n")
    assert hook("git push", repo).returncode == 0
    git(repo, "commit", "-q", "--allow-empty", "-m", "two")
    assert hook("git push", repo).returncode == 2
