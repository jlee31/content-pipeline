#!/bin/sh
# The Mac app relaunches its server on the next poll or launch.
set -eu
pid=$(lsof -nP -a -c storydesk -iTCP:7790 -sTCP:LISTEN -t) || exit 0
case "$pid" in
    ''|0|1|*[!0-9]*) exit 0 ;;
esac

# Keep credentials out of command arguments. Leave the process alone on
# timeouts, malformed boards, an unexpected PID, or any unfinished job.
token="$HOME/Library/Application Support/Storydesk/token"
if [ -s "$token" ] &&
    printf 'X-Storydesk-Token: %s\n' "$(cat "$token")" |
    curl -q -sf --noproxy '*' -m 2 -H @- http://127.0.0.1:7790/api/board |
    python3 -c '
import json, sys
try:
    board = json.load(sys.stdin)
    jobs = board["jobs"]
    idle = (board["pid"] == int(sys.argv[1]) and isinstance(jobs, list)
            and all(job["running"] is False for job in jobs))
except (KeyError, ValueError, TypeError):
    idle = False
sys.exit(0 if idle else 1)
' "$pid"
then
    kill "$pid" || exit 0
    echo "Stopped the idle server. Storydesk will restart it on the next poll or launch."
else
    echo "Storydesk is busy or its status is unknown. Left the server running."
fi
