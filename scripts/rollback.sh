#!/bin/sh
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
python3 "$root/desk/macos/install.py" --rollback
"$root/scripts/restart-idle-server.sh"
