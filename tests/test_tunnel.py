import pytest

from storypipe import tunnel


class FakeProc:
    """A cloudflared stand-in: emits one line with its tunnel URL, then stays alive."""
    def __init__(self, lines):
        self._lines = list(lines)
        self.terminated = self.killed = False
        self.stdout = self

    def readline(self):
        return self._lines.pop(0) if self._lines else ""

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True


def test_public_url_parses_tunnel_and_tears_down(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\0" * 8)
    proc = FakeProc(["starting...\n", "  INF |  https://happy-wolf-12.trycloudflare.com  |\n"])
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: "/usr/local/bin/cloudflared")
    monkeypatch.setattr(tunnel.subprocess, "Popen", lambda *a, **k: proc)

    with tunnel.public_url(video) as url:
        assert url == "https://happy-wolf-12.trycloudflare.com/clip.mp4"
    assert proc.terminated  # tunnel torn down on exit


def test_public_url_requires_cloudflared(tmp_path, monkeypatch):
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit, match="cloudflared"):
        with tunnel.public_url(tmp_path / "x.mp4"):
            pass


def test_public_url_raises_if_cloudflared_dies(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\0")

    class Dead(FakeProc):
        def poll(self):
            return 1  # exited

    proc = Dead([""])
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: "/usr/local/bin/cloudflared")
    monkeypatch.setattr(tunnel.subprocess, "Popen", lambda *a, **k: proc)
    with pytest.raises(SystemExit, match="exited"):
        with tunnel.public_url(video):
            pass
    assert proc.terminated
