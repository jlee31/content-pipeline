#!/bin/sh
# Builds Storydesk.app (Command Line Tools only: swiftc + go) and installs it to ~/Applications.
#   desk/macos/build.sh            build + install, restart an idle `storydesk serve` so it runs the new code
set -eu
here=$(cd "$(dirname "$0")" && pwd)
desk=$(dirname "$here")
root=$(dirname "$desk")
version=$(git -C "$root" describe --always --dirty)
work=$(mktemp -d /tmp/storydesk-app.XXXXXX)
app="$work/Storydesk.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"

flags="-X 'main.defaultRoot=$root' -X main.version=$version"
(cd "$desk" && go build -ldflags "$flags" -o "$app/Contents/Resources/storydesk" .)
xcrun swiftc -O -parse-as-library -module-name Storydesk -target "$(uname -m)-apple-macos13.0" \
	-o "$app/Contents/MacOS/Storydesk" "$here/StorydeskApp.swift"

"$root/.venv/bin/python" "$here/make_icon.py" "$work/icon.png"
mkdir "$work/AppIcon.iconset"
for px in 16 32 128 256 512; do
	sips -z $px $px "$work/icon.png" --out "$work/AppIcon.iconset/icon_${px}x${px}.png" >/dev/null
	sips -z $((px * 2)) $((px * 2)) "$work/icon.png" --out "$work/AppIcon.iconset/icon_${px}x${px}@2x.png" >/dev/null
done
iconutil -c icns "$work/AppIcon.iconset" -o "$app/Contents/Resources/AppIcon.icns"

cat >"$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Storydesk</string>
  <key>CFBundleDisplayName</key><string>Storydesk</string>
  <key>CFBundleIdentifier</key><string>dev.josephlee.storydesk</string>
  <key>CFBundleExecutable</key><string>Storydesk</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSPrincipalClass</key><string>NSApplication</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST
plutil -replace CFBundleShortVersionString -string "$version" "$app/Contents/Info.plist"
plutil -lint "$app/Contents/Info.plist" >/dev/null
codesign --force --deep --sign - "$app"

# Stage the CLI before moving either installed binary.
(cd "$desk" && GOBIN="$work" go install -ldflags "$flags" .)
"$root/.venv/bin/python" "$here/install.py" "$work"
echo "Storydesk $version"

# A running server still has the old code; restart it unless it's in the middle of a job.
# /api/board is app-only, so send the app's token; if the check fails for any other reason, play it safe.
token="$HOME/Library/Application Support/Storydesk/token"
if pgrep -f 'storydesk.*serve' >/dev/null; then
	if ! curl -sf -m 1 -H "X-Storydesk-Token: $(cat "$token" 2>/dev/null)" http://127.0.0.1:7790/api/board -o "$work/board.json" ||
		grep -q '"running":true' "$work/board.json"; then
		echo "storydesk serve is running a job; restart it later (pkill -f 'storydesk.*serve') to pick up changes"
	else
		pkill -f 'storydesk.*serve' || true
		echo "restarted storydesk serve (the app starts it on launch)"
	fi
fi

rm "$work/icon.png" "$work/AppIcon.iconset/"*.png
if [ -f "$work/board.json" ]; then rm "$work/board.json"; fi
rmdir "$work/AppIcon.iconset" "$work"
