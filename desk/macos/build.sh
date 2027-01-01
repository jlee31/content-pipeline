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
cleanup() {
	# Remove only our known outputs. Leave unexpected files in place.
	contents="$app/Contents"
	for file in "$work/storydesk" "$contents/Info.plist" "$contents/MacOS/Storydesk" \
		"$contents/Resources/storydesk" "$contents/Resources/AppIcon.icns" \
		"$contents/_CodeSignature/CodeResources"; do
		if [ -f "$file" ]; then rm "$file"; fi
	done
	for dir in "$contents/_CodeSignature" "$contents/Resources" "$contents/MacOS" \
		"$contents" "$app" "$work"; do
		if [ -d "$dir" ]; then rmdir "$dir"; fi
	done
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"

flags="-X 'main.defaultRoot=$root' -X main.version=$version"
(cd "$desk" && go build -ldflags "$flags" -o "$app/Contents/Resources/storydesk" .)
xcrun swiftc -O -parse-as-library -module-name Storydesk -target "$(uname -m)-apple-macos13.0" \
	-o "$app/Contents/MacOS/Storydesk" "$here/StorydeskApp.swift"

"$root/.venv/bin/python" "$here/make_icon.py" "$app/Contents/Resources/AppIcon.icns"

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
plutil -insert StorydeskProjectRoot -string "$root" "$app/Contents/Info.plist"
plutil -lint "$app/Contents/Info.plist" >/dev/null
codesign --force --deep --sign - "$app"

# Stage the CLI before moving either installed binary.
(cd "$desk" && GOBIN="$work" go install -ldflags "$flags" .)
"$root/.venv/bin/python" "$here/install.py" "$work"
echo "Storydesk $version"

"$root/scripts/restart-idle-server.sh"
