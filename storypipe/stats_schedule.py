"""`stats schedule [status|off]`: a macOS launchd job that runs `stats pull --if-due` every hour, so the
24h/72h/7d snapshots are taken on time while Storydesk is closed."""
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

from storypipe.config import ROOT

LABEL = "dev.storypipe.stats"
MINUTE = 7
# macOS blocks background jobs from these unless the user grants access, and the job then fails silently
PROTECTED = ("Desktop", "Documents", "Downloads", "Library/Mobile Documents")


def plist_path():
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def log_path():
    return Path.home() / "Library" / "Logs" / "storypipe-stats.log"


def job(root=ROOT):
    return {
        "Label": LABEL,
        "ProgramArguments": [str(root / ".venv/bin/python"), "-m", "storypipe", "stats", "pull", "--if-due"],
        "WorkingDirectory": str(root),
        # Not StartInterval: launchd skips those while the Mac sleeps, but runs a missed calendar time on wake.
        "StartCalendarInterval": {"Minute": MINUTE},
        "RunAtLoad": True,
        "ProcessType": "Background",
        "StandardOutPath": str(log_path()),
        "StandardErrorPath": str(log_path()),
    }


def _launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _domain():
    return f"gui/{os.getuid()}"


def loaded():
    return _launchctl("print", f"{_domain()}/{LABEL}").returncode == 0


def install(root=ROOT):
    if not (root / ".venv/bin/python").exists():
        raise SystemExit(f"stats schedule: no .venv in {root}; set it up first (see README)")
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    log_path().parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(job(root)))
    if loaded():  # replace an earlier install, maybe from another checkout
        _launchctl("bootout", f"{_domain()}/{LABEL}")
        for _ in range(20):  # bootout can return before the job is gone, and bootstrap fails until it is
            if not loaded():
                break
            time.sleep(0.25)
    result = _launchctl("bootstrap", _domain(), str(path))
    if result.returncode:
        path.unlink()
        raise SystemExit(f"stats schedule: launchctl failed: {result.stderr.strip() or result.returncode}")
    print(f"Stats now pull hourly from {root} when a snapshot is due, with Storydesk open or closed.")
    print(f"Log: {log_path()}\nTurn off: .venv/bin/python -m storypipe stats schedule off")
    if any(root.is_relative_to(Path.home() / folder) for folder in PROTECTED):
        print(f"Warning: macOS may block background jobs from reading {root}. "
              "If the log says 'Operation not permitted', move the checkout out of that folder.")


def off():
    if loaded():
        result = _launchctl("bootout", f"{_domain()}/{LABEL}")
        if result.returncode:
            raise SystemExit(f"stats schedule: launchctl failed: {result.stderr.strip() or result.returncode}")
    plist_path().unlink(missing_ok=True)
    print("Scheduled stats pulls are off.")


def status():
    if not plist_path().is_file():
        return print("Scheduled stats pulls are off.")
    root = plistlib.loads(plist_path().read_bytes())["WorkingDirectory"]
    print(f"Scheduled stats pulls are {'on' if loaded() else 'installed but not loaded'}, from {root}.")
    if log_path().is_file():
        print("\n".join(log_path().read_text().splitlines()[-10:]))


def run(action=None):
    if action not in (None, "status", "off"):
        raise SystemExit("stats schedule [status|off]")
    if sys.platform != "darwin":
        raise SystemExit("stats schedule needs macOS; elsewhere, run `stats pull --if-due` hourly from cron")
    {None: install, "status": status, "off": off}[action]()
