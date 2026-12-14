"""Expose local files at a temporary public HTTPS URL via a Cloudflare quick tunnel.

Instagram's publish API fetches the video from a public URL instead of accepting a file upload, so
`upload_instagram` serves the mp4 through a tunnel for the few seconds Meta needs to pull it, then tears
it down. trycloudflare rate-limits tunnel *creation*, so a batch of uploads shares ONE tunnel
(`public_dir`) rather than opening one per file. Needs `cloudflared` on PATH (`brew install cloudflared`)."""
import re
import shutil
import subprocess
import threading
from contextlib import contextmanager
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import unquote, urlparse

TUNNEL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def _handler(allow):
    """Serve only the filenames in `allow` (a set); 404 everything else, for both GET and HEAD. A tunnel
    over output/review/ must never expose the other videos next to the ones being posted, and `/` (not in
    the allowlist) 404s too, so there's no directory listing. HEAD is guarded as well: left open it would
    still reveal whether a file exists and its size."""

    class Handler(SimpleHTTPRequestHandler):
        def _blocked(self):
            return unquote(urlparse(self.path).path).lstrip("/") not in allow

        def do_GET(self):
            if self._blocked():
                return self.send_error(404)
            return super().do_GET()

        def do_HEAD(self):
            if self._blocked():
                return self.send_error(404)
            return super().do_HEAD()

        def log_message(self, format, *args):
            pass

    return Handler


@contextmanager
def _tunnel(directory, allow, timeout):
    if shutil.which("cloudflared") is None:
        raise SystemExit("Instagram: cloudflared not found (brew install cloudflared)")
    handler = _handler(allow)
    httpd = HTTPServer(("127.0.0.1", 0), lambda *a: handler(*a, directory=str(directory)))
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    proc = subprocess.Popen(
        ["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    reader = _CloudflaredReader(proc)
    reader.start()
    try:
        yield reader.await_url(timeout)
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
    with _tunnel(path.parent, {path.name}, timeout) as base:
        yield f"{base}/{path.name}"


@contextmanager
def public_dir(directory, allow, timeout=30):
    """Yield the https://<rand>.trycloudflare.com base URL serving the directory, but only the filenames in
    `allow` (a set); append a filename to reach each file. Used to post a batch of videos through one tunnel
    while keeping the rest of output/review/ unreachable."""
    with _tunnel(Path(directory), set(allow), timeout) as base:
        yield base


class _CloudflaredReader(threading.Thread):
    """Drain cloudflared's output continuously in the background, capturing the tunnel URL the first time
    it appears. Draining matters for two reasons:
      - On a long batch, once the URL is found nothing else would read the pipe; it fills, cloudflared
        blocks writing its logs, and the tunnel can stall mid-download. This thread keeps reading to EOF.
      - A blocking readline() on the main thread means a `while time.time() < deadline` loop never re-checks
        if cloudflared hangs without printing. Here the main thread waits on an Event, so the timeout fires."""

    def __init__(self, proc):
        super().__init__(daemon=True)
        self._proc = proc
        self._url = None
        self._found = threading.Event()  # set when the URL is seen OR the pipe hits EOF

    def run(self):
        try:
            while True:
                line = self._proc.stdout.readline()
                if not line:  # EOF: cloudflared closed stdout (it exited)
                    break
                if self._url is None:
                    m = TUNNEL_RE.search(line)
                    if m:
                        self._url = m.group(0)
                        self._found.set()
        finally:
            self._found.set()  # unblock await_url on EOF even if no URL was printed

    def await_url(self, timeout):
        if not self._found.wait(timeout):
            raise SystemExit("Instagram: timed out waiting for the cloudflared tunnel URL")
        if self._url is None:
            raise SystemExit("Instagram: cloudflared exited before publishing a tunnel URL")
        return self._url
