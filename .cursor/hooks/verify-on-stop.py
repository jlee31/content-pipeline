#!/usr/bin/env python3
"""Cursor stop hook: when an agent finishes, rerun the Go and Python tests.
If they fail, send the agent back with the real failure output."""
import json
import os
import subprocess
import sys


def done(message=None):
    print(json.dumps({"followup_message": message} if message else {}))
    sys.exit(0)


def project_root():
    root = os.environ.get("CURSOR_PROJECT_DIR")
    if root:
        return root
    # Fall back to the repo this script lives in, not the current directory.
    here = os.path.dirname(os.path.abspath(__file__))
    return subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=here,
                          capture_output=True, text=True, check=True).stdout.strip()


def main():
    payload = json.load(sys.stdin)
    if payload.get("status") != "completed":
        done()  # aborted or errored: nothing to check

    root = project_root()
    changed = subprocess.run(["git", "status", "--porcelain"], cwd=root,
                             capture_output=True, text=True).stdout.strip()
    if not changed:
        done()  # the agent only answered a question

    venv_python = os.path.join(root, ".venv", "bin", "python")
    python = venv_python if os.path.exists(venv_python) else "python3"
    checks = [
        ("go test", ["go", "test", "./..."], os.path.join(root, "desk")),
        ("pytest", [python, "-m", "pytest", "-q", "-x"], root),
    ]

    failures = []
    for name, cmd, cwd in checks:
        result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
        if result.returncode != 0:
            output = (result.stdout + result.stderr)[-2000:]
            failures.append(f"## {name} failed\n{output}")

    if failures:
        done("Tests fail, so you're not done. Fix the cause — don't weaken, skip, or delete tests. "
             "Rerun and paste the real output.\n\n" + "\n\n".join(failures))
    done()


try:
    main()
except Exception:
    done()  # a broken hook must not block the agent; always exit 0 with valid JSON
