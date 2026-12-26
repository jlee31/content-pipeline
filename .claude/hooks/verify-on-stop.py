#!/usr/bin/env python3
"""Claude Code stop hook: after a code change, run the same checks as CI.
If they fail, send the agent back once with the real failure output.
Cursor's version is .cursor/hooks/verify-on-stop.py."""
import json
import os
import subprocess
import sys

# What scripts/check.sh covers. Footage, memes and docs don't need it.
CODE = ["desk", "storypipe", "tests", "scripts", "requirements.txt", "pytest.ini", "config.yaml"]


def main():
    payload = json.load(sys.stdin)
    if payload.get("stop_hook_active"):
        return  # already sent back once
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
        return  # `claude -p`: storypipe's own writing and clip agents, which don't edit code

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    changed = subprocess.run(["git", "status", "--porcelain", "--", *CODE], cwd=root,
                             capture_output=True, text=True).stdout.strip()
    if not changed:
        return

    result = subprocess.run(["sh", "scripts/check.sh"], cwd=root,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    tail = result.stdout[-2000:]
    if result.returncode == 127:  # a tool is missing here; the agent can't fix that in code
        print(json.dumps({"systemMessage": "make check could not finish, a tool is missing:\n" + tail[-300:]}))
    elif result.returncode:
        print(json.dumps({"decision": "block", "reason":
                          "make check failed. Fix the cause without weakening checks. "
                          "Rerun and paste the real output.\n\n" + tail}))


try:
    main()
except Exception as e:
    print(f"verify-on-stop: {e}", file=sys.stderr)  # a broken hook must not block the agent
