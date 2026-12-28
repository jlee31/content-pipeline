#!/usr/bin/env python3
"""Claude Code hook: run scripts/ci.sh before Claude's `git push`, and stop the push if it fails.
It checks the commit checked out where the push runs. Pushes typed in a terminal don't pass through here."""
import json
import os
import re
import subprocess
import sys

GIT = r"\bgit\b(?:\s+-[cC]\s+(?:\"[^\"]*\"|'[^']*'|\S+))*\s+"
PATH = r"(\"[^\"]*\"|'[^']*'|[^\s;&|]+)"


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True).stdout.strip()


def push_folder(command, cwd):
    """The folder the push runs in, or None when the command doesn't push commits."""
    push = re.search(GIT + r"push\b([^;&|\n]*)", command)
    if not push or re.search(r"\s(--dry-run|-n|--delete|-d)\b", push.group(1)):
        return None
    moves = re.findall(r"(?:^|[;&|(\n])\s*cd\s+" + PATH, command[:push.start()])
    moves += re.findall(r"\s-C\s+" + PATH, push.group(0))
    for move in moves:
        cwd = os.path.join(cwd, os.path.expandvars(os.path.expanduser(move.strip("\"'"))))
    return cwd


def main():
    payload = json.load(sys.stdin)
    command = payload.get("tool_input", {}).get("command", "")
    folder = push_folder(command, payload.get("cwd") or os.getcwd())
    if folder is None:
        return 0
    root = git(folder, "rev-parse", "--show-toplevel")
    if not root:
        print("Could not tell which checkout this pushes from. Run git push on its own from the repository.",
              file=sys.stderr)
        return 2
    if not os.path.exists(os.path.join(root, "scripts/ci.sh")):
        return 0  # another repository, or a branch from before make ci
    if re.search(GIT + r"(commit|merge|rebase|cherry-pick|switch|checkout)\b", command):
        print("Run git push as its own command, so make ci checks the commit being pushed.", file=sys.stderr)
        return 2
    passed = os.path.join(root, git(root, "rev-parse", "--git-common-dir"), "ci-passed")
    if os.path.exists(passed) and open(passed).read().strip() == git(root, "rev-parse", "HEAD"):
        return 0
    result = subprocess.run(["sh", "scripts/ci.sh"], cwd=root, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        print("make ci failed, so nothing was pushed. Fix the cause without weakening checks.\n\n"
              + result.stdout[-2000:], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
