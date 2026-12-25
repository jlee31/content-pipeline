#!/usr/bin/env python3
"""Cursor stop hook: when an agent finishes, run the same checks as CI.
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

    result = subprocess.run(["sh", "scripts/check.sh"], cwd=root,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        done("scripts/check.sh failed. Fix the cause without weakening checks. "
             "Rerun and paste the real output.\n\n" + result.stdout[-2000:])
    done()


try:
    main()
except Exception:
    done()  # a broken hook must not block the agent; always exit 0 with valid JSON
