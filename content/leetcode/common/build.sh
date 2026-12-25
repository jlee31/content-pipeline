#!/bin/sh
# Build one narrated animation: narration -> images -> render.
# Usage (from the project root): content/leetcode/common/build.sh content/leetcode/<slug>
# Output: content/leetcode/<slug>/output/<Scene>.mp4 where <Scene> is the NarratedScene subclass in scene.py.
set -e
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
DIR="$(cd "$1" && pwd)"
"$ROOT/.venv/bin/python" "$ROOT/content/leetcode/common/tts.py" "$DIR"
if [ -f "$DIR/make_images.py" ]; then "$ROOT/.venv/bin/python" "$DIR/make_images.py"; fi
SCENE="$(sed -n 's/^class \([A-Za-z0-9_]*\)(NarratedScene).*/\1/p' "$DIR/scene.py" | head -1)"
[ -n "$SCENE" ] || { echo "no NarratedScene subclass in $DIR/scene.py"; exit 1; }
cd "$DIR"
"$ROOT/content/leetcode/.venv/bin/manimgl" scene.py "$SCENE" -w --hd --video_dir output 2>&1 \
  | tr '\r' '\n' | grep -v -E 'it/s\]|pkg_resources|^\s*$' || true
[ -f "output/$SCENE.mp4" ] || { echo "render failed"; exit 1; }
echo "video: $DIR/output/$SCENE.mp4 $(ffprobe -v error -show_entries format=duration -of csv=p=0 "output/$SCENE.mp4")s"
