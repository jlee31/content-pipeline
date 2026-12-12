"""Expose one local file at a temporary public HTTPS URL via a Cloudflare quick tunnel.

Instagram's publish API fetches the video from a public URL instead of accepting a file upload, so
`upload_instagram` serves the mp4 through `public_url` for the few seconds Meta needs to pull it, then
tears the tunnel down. Needs `cloudflared` on PATH (`brew install cloudflared`)."""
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


def _only(filename):
    """A request handler that serves `filename` from its directory and 404s everything else, so a
    tunnel over output/review/ never exposes the other videos sitting next to the one being posted."""

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            if unquote(urlparse(self.path).path).lstrip("/") != filename:
                return self.send_error(404)
            return super().do_GET()

        def log_message(self, format, *args):
            pass

    return Handler


@contextmanager
def public_url(path, timeout=30):
    """Yield an https://<rand>.trycloudflare.com/<name> URL serving `path`, torn down on exit."""
    path = Path(path)
    if shutil.which("cloudflared") is None:
        raise SystemExit("Instagram: cloudflared not found (brew install cloudflared)")
    handler = _only(path.name)
    httpd = HTTPServer(("127.0.0.1", 0), lambda *a: handler(*a, directory=str(path.parent)))
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    proc = subprocess.Popen(
        ["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        yield f"{_await_url(proc, timeout)}/{path.name}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        httpd.shutdown()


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
