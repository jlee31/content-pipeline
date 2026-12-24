import plistlib
import sys
from types import SimpleNamespace

import pytest

from storypipe import cli, stats_schedule


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A fake home, checkout and launchctl that remembers whether the job is loaded."""
    home, root = tmp_path / "home", tmp_path / "home" / "dev" / "content-pipeline"
    (root / ".venv/bin").mkdir(parents=True)
    (root / ".venv/bin/python").touch()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(stats_schedule.Path, "home", lambda: home)
    fake = SimpleNamespace(root=root, loaded=False, calls=[], bootstrap_error="")

    def launchctl(*args):
        fake.calls.append(args[0])
        code = 0
        if args[0] == "print":
            code = 0 if fake.loaded else 113
        elif args[0] == "bootout":
            fake.loaded = False
        elif fake.bootstrap_error or fake.loaded:
            code = 5
        else:
            fake.loaded = True
        return SimpleNamespace(returncode=code, stderr=fake.bootstrap_error)

    monkeypatch.setattr(stats_schedule, "_launchctl", launchctl)
    return fake


def test_job_runs_a_command_the_cli_accepts(mac, monkeypatch):
    stats_schedule.install(mac.root)
    saved = plistlib.loads(stats_schedule.plist_path().read_bytes())
    assert saved["WorkingDirectory"] == str(mac.root)
    assert saved["StartCalendarInterval"] == {"Minute": 7} and "StartInterval" not in saved
    python, dash_m, module, *args = saved["ProgramArguments"]
    assert (python, dash_m, module) == (str(mac.root / ".venv/bin/python"), "-m", "storypipe")
    seen = {}
    monkeypatch.setattr(cli.stats, "pull", lambda cfg, **kwargs: seen.update(kwargs) or True)
    cli.main(args)
    assert seen["if_due"] is True


def test_reinstall_replaces_the_loaded_job_and_off_removes_it(mac, capsys):
    stats_schedule.install(mac.root)
    stats_schedule.install(mac.root)
    assert mac.loaded and mac.calls.count("bootout") == 1
    stats_schedule.run("status")
    assert f"are on, from {mac.root}" in capsys.readouterr().out
    stats_schedule.run("off")
    assert not mac.loaded and not stats_schedule.plist_path().exists()
    stats_schedule.run("status")
    assert "are off" in capsys.readouterr().out


def test_failed_install_leaves_nothing_behind(mac):
    mac.bootstrap_error = "Bootstrap failed: 5"
    with pytest.raises(SystemExit, match="Bootstrap failed"):
        stats_schedule.install(mac.root)
    assert not stats_schedule.plist_path().exists()


def test_needs_macos(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(SystemExit, match="needs macOS"):
        cli.main(["stats", "schedule"])
