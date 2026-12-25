"""Rotate a staged app and terminal binary together, undoing moves on failure."""
import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

HOME = Path.home()
SUPPORT = HOME / "Library/Application Support/Storydesk"
PREVIOUS = SUPPORT / "previous"
APP = Path(os.environ.get("STORYDESK_APP_DIR") or HOME / "Applications") / "Storydesk.app"


def terminal_path():
    gobin, gopath = subprocess.check_output(["go", "env", "GOBIN", "GOPATH"], text=True).splitlines()
    folder = Path(gobin) if gobin else Path(gopath.split(os.pathsep)[0]) / "bin"
    return folder / "storydesk"


def install(stage):
    cli = terminal_path()
    app, binary = stage / APP.name, stage / cli.name
    if not (app / "Contents/Resources/storydesk").is_file() or not binary.is_file():
        raise SystemExit(f"Incomplete Storydesk build in {stage}")

    APP.parent.mkdir(parents=True, exist_ok=True)
    cli.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as undo:
        def move(src, dest):
            src.rename(dest)
            undo.callback(dest.rename, src)

        if APP.exists():
            if PREVIOUS.exists():
                # Retire the older pair without recursively deleting a bundle.
                trash = HOME / ".Trash"
                trash.mkdir(exist_ok=True)
                retired = Path(tempfile.mkdtemp(prefix="Storydesk-", dir=trash))
                move(PREVIOUS, retired / "previous")
            PREVIOUS.mkdir()
            undo.callback(PREVIOUS.rmdir)
            move(APP, PREVIOUS / APP.name)
            # A Mac-only installation has no terminal copy yet.
            source = cli if cli.is_file() else PREVIOUS / APP.name / "Contents/Resources/storydesk"
            backup = PREVIOUS / cli.name
            undo.callback(backup.unlink, missing_ok=True)
            shutil.copy2(source, backup)
        move(app, APP)
        binary.replace(cli)
        undo.pop_all()
    print(f"Installed {APP} and {cli}")


if __name__ == "__main__":
    SUPPORT.mkdir(parents=True, exist_ok=True)
    with (SUPPORT / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        install(Path(sys.argv[1]))
