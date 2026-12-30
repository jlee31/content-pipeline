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
    # Resolve the pinned tool from Go's module cache first, even when offline.
    GOPROXY="file://$(go env GOMODCACHE)/cache/download,$(go env GOPROXY)" \
        go run honnef.co/go/tools/cmd/staticcheck@v0.6.1 ./... # 2025.1.1
    # Fail closed if go test runs zero packages or only "[no test files]" packages.
    go_out=$(mktemp)
    trap 'rm -f "$go_out"' EXIT
    set +e
    go test ./... >"$go_out" 2>&1
    go_rc=$?
    set -e
    cat "$go_out"
    if [ "$go_rc" -ne 0 ]; then
        exit "$go_rc"
    fi
    if ! grep -qE '^(ok|FAIL)[[:space:]]' "$go_out"; then
        echo "go test ran 0 packages with tests (zero-work). Failing closed." >&2
        exit 1
    fi
)
ruff check --select E9,F storypipe tests
# Fail closed if pytest collects/runs 0 tests (exit 5, or exit 0 with no passed tests).
pytest_out=$(mktemp)
trap 'rm -f "$pytest_out"' EXIT
set +e
python -m pytest -q --color=no tests >"$pytest_out" 2>&1
pytest_rc=$?
set -e
cat "$pytest_out"
# Other failures can also print "no tests ran"; keep their own exit code.
if [ "$pytest_rc" -ne 0 ] && [ "$pytest_rc" -ne 5 ]; then
    exit "$pytest_rc"
fi
# Only pytest's closing summary counts: "12 passed, 1 skipped in 3.20s".
pytest_summary=$(grep -E '^([0-9]+ |no tests ).* in [0-9.]+s' "$pytest_out" | tail -n 1 || true)
if [ "$pytest_rc" -eq 5 ] || ! printf '%s\n' "$pytest_summary" | grep -qE '(^|, )[1-9][0-9]* passed(,| in )'; then
    echo "pytest ran 0 passing tests (zero-work). Failing closed." >&2
    exit 5
fi
rm -f "$pytest_out"
trap - EXIT
if ! command -v shellcheck >/dev/null 2>&1; then
    echo "ShellCheck is required. Install it with: brew install shellcheck" >&2
    exit 127
fi
shellcheck scripts/*.sh desk/macos/build.sh
