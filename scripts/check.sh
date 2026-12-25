#!/bin/sh
# Run from the repository root, the same way locally and in Actions.
set -eu
if [ -x .venv/bin/python ]; then
    PATH="$PWD/.venv/bin:$PATH"
fi

# Read the index directly, including unusual filenames. Never log file contents.
python - <<'PY'
import re
import subprocess

tracked = subprocess.check_output(["git", "ls-files", "-z"]).split(b"\0")
sensitive = re.compile(rb"^secrets/|\.env$|(?:token|client_secret).*\.json", re.S)
if any(sensitive.search(path) for path in tracked):
    raise SystemExit("Possible secret tracked in Git. Check secrets/, .env and credential JSON files.")
PY

unformatted=$(gofmt -l desk)
if [ -n "$unformatted" ]; then
    printf 'Run gofmt on:\n%s\n' "$unformatted" >&2
    exit 1
fi
(
    cd desk
    go vet ./...
    go run honnef.co/go/tools/cmd/staticcheck@v0.6.1 ./... # 2025.1.1
    go test ./...
)
ruff check --select E9,F storypipe tests
shellcheck scripts/*.sh desk/macos/build.sh
python -m pytest -q tests
