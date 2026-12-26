#!/bin/sh
# Everything .github/workflows/ci.yml runs, on this Mac, against the last commit.
# A separate checkout leaves out uncommitted files and .env, so nothing passes only because of them.
set -eu
cd "$(dirname "$0")/.."
root=$PWD
# Git sets these inside hooks. They would point the new checkout back at this one.
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_PREFIX
if [ ! -x .venv/bin/python ]; then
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
ln -s "$(cd "$root/.venv" && pwd -P)" .venv

scripts/check.sh
(cd desk && go build -o /dev/null ./...)
xcrun swiftc -parse-as-library -typecheck desk/macos/StorydeskApp.swift
echo "ci: passed for $(git rev-parse --short "$commit")"
