"""The zero-work guard in scripts/check.sh, run against a real pytest."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CHECK = Path(__file__).parents[1] / "scripts/check.sh"


def tool(folder, name, body="exit 0"):
    path = folder / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@pytest.fixture
def check(tmp_path):
    """Run check.sh in a throwaway repo whose tests/ holds the given files."""
    root = tmp_path / "repo"
    for folder in ("scripts", "desk", "tests", ".venv/bin"):
        (root / folder).mkdir(parents=True)
    shutil.copy(CHECK, root / "scripts/check.sh")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    tools = root / ".venv/bin"
    for name in ("gofmt", "ruff", "shellcheck"):
        tool(tools, name)
    tool(tools, "go", '[ "$1" = test ] && echo "ok  storydesk 0.1s"\nexit 0')
    tool(tools, "python", f'exec "{sys.executable}" "$@"')

    def run(addopts="", **files):
        for name, text in files.items():
            (root / "tests" / f"{name}.py").write_text(text)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PYTEST_"))}
        env["PYTEST_ADDOPTS"] = addopts
        return subprocess.run(["sh", "scripts/check.sh"], cwd=root, env=env, capture_output=True, text=True)
    return run


PASSING = "def test_a():\n    pass\n"


@pytest.mark.parametrize("addopts", ["", "-v", "-q", "--color=yes"])
def test_passing_tests_pass(check, addopts):
    result = check(addopts, test_a="import warnings\ndef test_a():\n    warnings.warn('no tests ran')\n")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("files, addopts", [
    ({}, ""),
    ({"test_a": PASSING}, "-k nothing"),
    ({"test_a": PASSING}, "--collect-only"),
    ({"test_a": PASSING}, "--setup-only"),
    ({"test_a": "import pytest\n@pytest.mark.xfail\ndef test_a():\n    pass\n"}, ""),
    ({"test_a": "import pytest\ndef test_a():\n    pytest.skip('no')\n"}, ""),
    ({"test_a": PASSING, "conftest": "def pytest_collection_modifyitems(items):\n    items.clear()\n"
      "def pytest_sessionfinish(session):\n    session.exitstatus = 0\n"}, ""),
])
def test_zero_work_fails_closed(check, files, addopts):
    result = check(addopts, **files)
    assert result.returncode == 5, result.stdout + result.stderr
    assert "zero-work" in result.stderr


@pytest.mark.parametrize("source, code", [
    ("import pytest\ndef test_a():\n    pytest.exit('stop')\n", 2),
    ("def test_a():\n    assert False, 'no tests ran'\n", 1),
])
def test_other_failures_keep_their_exit_code(check, source, code):
    result = check(test_a=source)
    assert result.returncode == code, result.stdout + result.stderr
    assert "zero-work" not in result.stderr
