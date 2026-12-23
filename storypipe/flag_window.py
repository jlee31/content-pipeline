"""Locate the event near a point flag before choosing its initial editing window."""
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

from storypipe import flags, llm, projects, scan
from storypipe.config import ROOT, read_json, write_json


def cache_path(cfg, video, t):
    folder = (projects.sheets_dir(cfg, video) / "flag-windows" if projects.of_video(cfg, video)
              else cfg["work_dir"] / "flag-windows" / Path(video).stem)
    return folder / f"{t}.json"


def save(cfg, video, flag, start, duration):
    start, end = flags.initial_window(start, duration)
    path = cache_path(cfg, video, flag["t"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    write_json(temp, dict(video=str(Path(video).resolve()), mtime=Path(video).stat().st_mtime_ns,
                          note=flag["note"], start=start, end=end))
    temp.replace(path)
    return start, end


def resolve(cfg, video, flag, duration, use=None):
    """Find the event on a contact sheet with this checkout's primary. A usage limit retries on OpenRouter."""
    if flag["end"] is not None:
        return flags.window(flag, duration)
    video = Path(video)
    t = flag["t"]
    path = cache_path(cfg, video, t)
    if path.exists():
        old = read_json(path)
        if (old["video"], old["mtime"], old["note"]) == (str(video.resolve()), video.stat().st_mtime_ns, flag["note"]):
            return old["start"], old["end"]

    # A late flag can land well after the action. Include the other side for early flags.
    left, right = max(0, t - 60), min(duration, t + 45)
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(2):
        sheet = path.with_name(f"{t}-search-{attempt}.jpg")
        scan.contact_sheet(video, left, right, sheet, n=32)
        prompt = f"""Inspect this timestamped gameplay sheet: {sheet.resolve()}
The editor flagged approximately {t} seconds and described the event as {json.dumps(flag["note"])}.
Find the setup, event and immediate reaction, even if the flag falls outside that sequence.
Choose the best continuous 30 seconds for editing. Reply with only JSON {{"start": <absolute seconds>}}.
If the event extends beyond the sheet, reply {{"search": "earlier"}} or {{"search": "later"}}.
If the event is unidentifiable, reply {{"search": "missing"}}. Sheet labels are minutes:seconds."""
        answer = llm.ask(cfg, "automemes", prompt, [sheet], use, timeout=300)
        reply = json.loads(answer.strip().removeprefix("```json").removesuffix("```").strip())
        if not isinstance(reply, dict):
            raise ValueError("Expected a JSON object from flag review")
        start = reply.get("start")
        if isinstance(start, (int, float)) and math.isfinite(start) and left <= start <= right:
            return save(cfg, video, flag, start, duration)
        if reply.get("search") == "earlier" and left > 0:
            left, right = max(0, left - 90), min(duration, left + 20)
        elif reply.get("search") == "later" and right < duration:
            left, right = max(0, right - 20), min(duration, right + 90)
        else:
            break
    raise SystemExit(f"Could not locate the flagged event near {flags.clock(t)}")
