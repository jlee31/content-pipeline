#!/bin/sh
# The Mac app relaunches its server on the next poll or launch.
set -eu
lsof -nP -a -c storydesk -iTCP:7790 -sTCP:LISTEN -t >/dev/null || exit 0

# Only the server can check jobs and stop accepting actions atomically.
# Send the token through stdin so it never appears in process arguments.
token="$HOME/Library/Application Support/Storydesk/token"
status=000
if [ -s "$token" ]; then
    status=$(printf 'X-Storydesk-Token: %s\n' "$(cat "$token")" |
        curl -q -s --noproxy '*' -m 2 -H @- -H 'Content-Type: application/json' \
            -d '{}' -o /dev/null -w '%{http_code}' http://127.0.0.1:7790/api/stop-if-idle) || status=000
fi
case "$status" in
    204) echo "Stopped the idle server. Storydesk will restart it on the next poll or launch." ;;
    409) echo "Storydesk is busy. Run scripts/restart-idle-server.sh after the job finishes." ;;
    *) echo "Could not confirm idle shutdown. See the Storydesk upgrade notes in README." ;;
esac
