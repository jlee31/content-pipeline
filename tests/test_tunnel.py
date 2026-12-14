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


def test_public_url_times_out_when_cloudflared_hangs_silently(tmp_path, monkeypatch):
    """#23.6: a blocking readline() can't honor the timeout; the Event-based wait must still fire when
    cloudflared neither prints a URL nor exits."""
    import threading

    release = threading.Event()

    class Hang(FakeProc):
        def readline(self):
            release.wait(timeout=5)  # stall as if cloudflared is hung mid-startup
            return ""

    proc = Hang([])
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: "/usr/local/bin/cloudflared")
    monkeypatch.setattr(tunnel.subprocess, "Popen", lambda *a, **k: proc)
    with pytest.raises(SystemExit, match="timed out"):
        with tunnel.public_url(tmp_path / "x.mp4", timeout=0.2):
            pass
    assert proc.terminated
    release.set()  # let the daemon reader thread unblock and exit


def test_handler_allowlist_hides_other_files_listing_and_head(tmp_path):
    """#23.2: the tunnel handler serves only the allowlisted files; everything else (other videos, a
    directory listing, HEAD probes) 404s."""
    import http.client
    import threading
    from http.server import HTTPServer

    (tmp_path / "keep.mp4").write_bytes(b"\0" * 5)
    (tmp_path / "secret.mp4").write_bytes(b"\0" * 9)
    handler = tunnel._handler({"keep.mp4"})
    httpd = HTTPServer(("127.0.0.1", 0), lambda *a: handler(*a, directory=str(tmp_path)))
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def status(method, path):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(method, path)
        code = conn.getresponse().status
        conn.close()
        return code

    try:
        assert status("GET", "/keep.mp4") == 200     # the posted file is reachable
        assert status("GET", "/secret.mp4") == 404    # the other video is hidden
        assert status("GET", "/") == 404              # no directory listing
        assert status("HEAD", "/secret.mp4") == 404    # HEAD is guarded too (no exists/size probe)
        assert status("HEAD", "/keep.mp4") == 200
    finally:
        httpd.shutdown()
