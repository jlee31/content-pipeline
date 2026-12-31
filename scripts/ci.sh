#!/bin/sh
# The checks .github/workflows/ci.yml runs on main, on this Mac, against the last commit.
# A separate checkout leaves out uncommitted files and .env, so nothing passes only because of them.
set -eu
cd "$(dirname "$0")/.."
root=$PWD
# Git sets these inside hooks. They would point the new checkout back at this one.
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_PREFIX
common=$(cd "$(git rev-parse --git-common-dir)" && pwd -P)
venv=$root/.venv
[ -x "$venv/bin/python" ] || venv=$(dirname "$common")/.venv # a git worktree uses the main checkout's
if [ ! -x "$venv/bin/python" ]; then
    echo "No .venv here. See the setup steps in README.md." >&2
    exit 1
fi
if [ -n "$(git status --porcelain)" ]; then
    echo "ci: uncommitted changes are not included; checking the last commit only" >&2
fi

commit=$(git rev-parse HEAD)
tmp=$(mktemp -d)
trap 'git -C "$root" worktree remove --force "$tmp/repo" 2>/dev/null || true; rmdir "$tmp" 2>/dev/null || true' EXIT
trap 'exit 130' INT TERM
git worktree add --quiet --detach "$tmp/repo" "$commit"
cd "$tmp/repo"
ln -s "$(cd "$venv" && pwd -P)" .venv

scripts/check.sh
(cd desk && go build -o /dev/null ./...)
# Storydesk.app is Mac-only; skip the Swift type-check when xcrun isn't here (Linux agents).
if command -v xcrun >/dev/null 2>&1; then
    xcrun swiftc -parse-as-library -typecheck desk/macos/StorydeskApp.swift
fi
echo "$commit" >"$common/ci-passed" # .claude/hooks/ci-before-push.py skips a commit that passed
echo "ci: passed for $(git rev-parse --short "$commit")"
