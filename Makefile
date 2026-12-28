.PHONY: check ci install rollback version

check:
	./scripts/check.sh

ci:
	./scripts/ci.sh

install: check
	./desk/macos/build.sh

rollback:
	./scripts/rollback.sh

version:
	@plutil -extract CFBundleShortVersionString raw -o - "$${STORYDESK_APP_DIR:-$$HOME/Applications}/Storydesk.app/Contents/Info.plist"
