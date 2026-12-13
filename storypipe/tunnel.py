"""Expose local files at a temporary public HTTPS URL via a Cloudflare quick tunnel.

Instagram's publish API fetches the video from a public URL instead of accepting a file upload, so
`upload_instagram` serves the mp4 through a tunnel for the few seconds Meta needs to pull it, then tears
it down. trycloudflare rate-limits tunnel *creation*, so a batch of uploads shares ONE tunnel
(`public_dir`) rather than opening one per file. Needs `cloudflared` on PATH (`brew install cloudflared`)."""
import re
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import unquote, urlparse

TUNNEL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def _handler(only):
    """Serve files from the directory; if `only` is set, 404 everything except that one filename so a
    single-file tunnel over output/review/ never exposes the other videos next to it."""

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            if only is not None and unquote(urlparse(self.path).path).lstrip("/") != only:
                return self.send_error(404)
            return super().do_GET()

        def log_message(self, format, *args):
            pass

    return Handler


@contextmanager
def _tunnel(directory, only, timeout):
    if shutil.which("cloudflared") is None:
        raise SystemExit("Instagram: cloudflared not found (brew install cloudflared)")
    handler = _handler(only)
    httpd = HTTPServer(("127.0.0.1", 0), lambda *a: handler(*a, directory=str(directory)))
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    proc = subprocess.Popen(
        ["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        yield _await_url(proc, timeout)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        httpd.shutdown()


@contextmanager
def public_url(path, timeout=30):
    """Yield an https://<rand>.trycloudflare.com/<name> URL serving just `path`, torn down on exit."""
    path = Path(path)
    with _tunnel(path.parent, path.name, timeout) as base:
        yield f"{base}/{path.name}"


@contextmanager
def public_dir(directory, timeout=30):
    """Yield the https://<rand>.trycloudflare.com base URL serving a whole directory, torn down on exit.
    Append a filename to reach each file. Used to post a batch of videos through one tunnel."""
    with _tunnel(Path(directory), None, timeout) as base:
        yield base


def _await_url(proc, timeout):
    """Read cloudflared's output until it prints its public URL (or it dies / times out)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                raise SystemExit("Instagram: cloudflared exited before publishing a tunnel URL")
            continue
        m = TUNNEL_RE.search(line)
        if m:
            return m.group(0)
    raise SystemExit("Instagram: timed out waiting for the cloudflared tunnel URL")
