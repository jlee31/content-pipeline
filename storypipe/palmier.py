"""`palmier <recording> <start> <end> [--look punchy] [--name x] [--no-export]`: send one stretch of a recording to
Palmier Pro (the Mac editor) through its local MCP server, grade it there, and export the result.

Palmier must be open: its server listens on 127.0.0.1:19789 only while the app runs. Every clip becomes its own
timeline in one Palmier project ("Storydesk", in ~/Documents/Palmier Pro), so you can open it in Palmier and keep
editing by hand (wheels, curves, cuts) and re-export. The graded export lands in <cuts_dir>/palmier/<name>-<look>.mp4,
rendered at 4K with DETAIL (denoise -> clarity -> sharpen) so 1080p gameplay reads crisp. Re-running the same name
re-grades that timeline instead of adding another.

Looks are Palmier `apply_color` knobs (its own grade, not ffmpeg); keep the names in sync with meme.CC_PRESETS so a
flag's preset means the same look either way."""
import json
import time
from pathlib import Path

import requests

URL = "http://127.0.0.1:19789/mcp"
PROJECT = "Storydesk"
LOOKS = {
    "natural": {"contrast": 1.08, "saturation": 1.08, "vibrance": 0.1, "shadows": 0.05},
    "punchy": {"contrast": 1.15, "saturation": 1.3, "vibrance": 0.25, "shadows": 0.12, "blacks": -0.03},
    "warm": {"contrast": 1.1, "saturation": 1.15, "temperature": 7300, "highsHue": 40, "highsAmount": 0.12,
             "shadows": 0.08},
    "crisp": {"contrast": 1.12, "saturation": 1.2, "blacks": -0.03, "temperature": 6800, "highsHue": 40,
              "highsAmount": 0.08},
    # Palmier's apply_color approximation of the CapCut ultra pass: more contrast, crushed blacks,
    # stronger color, and cooler highlights. The ffmpeg filter in meme.CC_PRESETS is the exact grade.
    "ultra": {"contrast": 1.22, "saturation": 1.35, "vibrance": 0.3, "blacks": -0.1,
              "temperature": 5600, "highsHue": 210, "highsAmount": 0.18},
}
# Free "4K look": Palmier's own denoise + clarity/dehaze + sharpen, then a 4K export. (Its AI upscale_media is
# paid and needs a Palmier subscription, so it isn't used.)
DETAIL = [{"type": "blur.noiseReduction", "params": {"amount": 0.15}},
          {"type": "detail.clarity", "params": {"clarity": 0.45, "dehaze": 0.15}},
          {"type": "blur.sharpen", "params": {"amount": 1.0}}]
RESOLUTION = "4K"
EXTS = (".mov", ".mp4", ".m4v")  # what Palmier imports; anything else (OBS .mkv) is remuxed first


class Palmier:
    """Minimal MCP client for Palmier's streamable-HTTP server (JSON-RPC over POST, replies as JSON or SSE)."""

    def __init__(self, url=URL):
        self.url, self.n = url, 0
        self.headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                        "MCP-Protocol-Version": "2025-06-18"}
        try:
            r = self._post("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                          "clientInfo": {"name": "storypipe", "version": "1"}})
        except requests.ConnectionError:
            raise SystemExit("Palmier Pro isn't running (open it first; its server is on 127.0.0.1:19789)")
        if sid := r.headers.get("mcp-session-id"):
            self.headers["Mcp-Session-Id"] = sid
        requests.post(self.url, headers=self.headers, timeout=10,
                      json={"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, method, params):
        self.n += 1
        r = requests.post(self.url, headers=self.headers, timeout=600,
                          json={"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        r.raise_for_status()
        return r

    @staticmethod
    def _reply(r):
        if r.headers.get("content-type", "").startswith("text/event-stream"):
            for line in r.text.splitlines():
                if line.startswith("data:") and line[5:].strip().startswith("{"):
                    return json.loads(line[5:])
            raise SystemExit("palmier: empty reply")
        return r.json()

    def call(self, tool, **args):
        msg = self._reply(self._post("tools/call", {"name": tool, "arguments": args}))
        if "error" in msg:
            raise SystemExit(f"palmier {tool}: {msg['error'].get('message', msg['error'])}")
        res = msg["result"]
        text = next((c["text"] for c in res.get("content", []) if c.get("type") == "text"), "{}")
        if res.get("isError"):
            raise SystemExit(f"palmier {tool}: {text}")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"text": text}


def open_project(p, project=PROJECT, aspect="16:9"):
    listed = p.call("manage_project", action="list").get("projects", [])
    if any(x["name"] == project for x in listed):
        return p.call("manage_project", action="open", name=project)
    return p.call("manage_project", action="create", name=project, fps=60, aspectRatio=aspect, quality="1080p")


def media_ref(p, video):
    """The library id of this recording, importing it (referenced in place, not copied) the first time."""
    for a in p.call("get_media").get("assets", []):
        if a.get("name") == video.stem and a.get("type") == "video":
            return a["id"]
    return p.call("import_media", source={"path": str(video)})["mediaRef"]


def wait_export(p, job, timeout=900):
    t = time.time()
    while time.time() - t < timeout:
        for e in p.call("manage_exports", action="list").get("exports", []):
            if e.get("jobId") == job:
                if e.get("status") == "completed":
                    return e
                if e.get("status") in ("failed", "cancelled", "canceled"):
                    raise SystemExit(f"palmier export {e.get('status')}: {e.get('result') or e.get('warnings')}")
        time.sleep(1.5)
    raise SystemExit("palmier export still running; check Palmier's Export dialog")


def timeline_clip(p, name, ref, start, end):
    """-> (timeline id, clip id): the existing timeline called `name` (re-graded), else a new one with the clip."""
    for t in p.call("get_media").get("timelines", []):
        if t.get("name") == name:
            p.call("set_active_timeline", timelineId=t["timelineId"])
            clips = [c for tr in p.call("get_timeline").get("tracks", []) for c in tr.get("clips", [])
                     if c.get("mediaRef") == ref]
            if clips:
                return t["timelineId"], clips[0]["id"]
    tl = p.call("create_timeline", name=name)["timelineId"]
    clip = p.call("add_clips", entries=[{"mediaRef": ref, "startFrame": 0, "source": [start, end]}])["clips"][0]["id"]
    return tl, clip


def send(cfg, video, start, end, look="punchy", name=None, export=True, client=None, sharp=True):
    """Put [start, end) of `video` on a Palmier timeline, grade it with `look`, sharpen it, export it at 4K.
    -> {"timeline": id, "clip": id, "out": path or None}"""
    video = Path(video).resolve()
    if video.suffix.lower() not in EXTS:
        raise SystemExit(f"Palmier imports {', '.join(EXTS)} only; remux {video.name} to .mov first")
    if look and look not in LOOKS:
        raise SystemExit(f"unknown look {look!r}; one of {', '.join(LOOKS)}")
    if end <= start:
        raise SystemExit("end must be after start")
    name = name or f"{video.stem}-{int(start)}"
    p = client or Palmier()
    open_project(p)
    ref = media_ref(p, video)
    tl, clip = timeline_clip(p, f"{name}-{look}" if look else name, ref, start, end)
    if look:
        p.call("apply_color", clipIds=[clip], reset=True, **LOOKS[look])
    if sharp:
        p.call("apply_effect", clipIds=[clip], effects=DETAIL)
    out = None
    if export:
        dest = cfg["cuts_dir"] / "palmier" / f"{name}-{look or 'raw'}.mp4"
        dest.parent.mkdir(parents=True, exist_ok=True)
        job = p.call("export_project", timelineId=tl, outputPath=str(dest), codec="H.264",
                     resolution=RESOLUTION if sharp else "Match Timeline")["jobId"]
        out = wait_export(p, job)["path"]
    return {"timeline": tl, "clip": clip, "out": out}
