"""Compile the Mac shell's server-update policy and exercise it without opening a window."""
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(sys.platform != "darwin", reason="requires the macOS SDK")
def test_installed_build_only_replaces_its_own_idle_server(tmp_path):
    root = Path(__file__).resolve().parents[1]
    test = tmp_path / "check-update"
    subprocess.run(["xcrun", "swiftc", "-parse-as-library", "-D", "STORYDESK_TESTING",
                    root / "desk/macos/StorydeskApp.swift", root / "desk/testdata/ServerUpdateTest.swift",
                    "-o", test], check=True, timeout=90)
    subprocess.run([test], check=True, timeout=15)
