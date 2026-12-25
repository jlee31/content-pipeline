"""`leet "<question>" [--notes "..."]`: a headless agent (Claude Code or Codex) makes a narrated LeetCode animation in
content/leetcode/<slug>/ following content/leetcode/GUIDE.md: writes the narration + ManimGL scene, renders it, reads a
contact sheet of the result and fixes it until clean. Notes are tips/tricks/features the video must cover.

Run it again with an existing slug (or the same question) plus --notes to revise that video.
While it runs, content/leetcode/<slug>/.building exists; the result goes to content/leetcode/<slug>/result.json and the
transcript to work/agent/leet-<slug>.log.

A finished video is staged for upload as output/review/leet-<slug>.mp4 + .jpg (thumbnail) + .txt (caption from
content/leetcode/<slug>/caption.txt), so `upload leet-<slug>` posts it to YouTube (a normal video, not a Short) and
TikTok. `leet <slug> --stage` re-stages an existing render without running an agent."""
import json
import re
import shutil
import subprocess
import time
from datetime import datetime

from storypipe import db, llm
from storypipe.config import ROOT, posted

ANIM = ROOT / "content" / "leetcode"
SHARED = {"common"}

ALLOWED = [
    "Read", "Glob", "Grep", "Write", "Edit",
    "Bash(content/leetcode/common/build.sh:*)", "Bash(.venv/bin/python content/leetcode/common/sheet.py:*)",
    "Bash(ffmpeg:*)", "Bash(ffprobe:*)", "Bash(ls:*)", "Bash(cat:*)",
    "WebFetch(domain:leetcode.com)",
]
DENIED = ["Edit(content/leetcode/common/**)", "Edit(content/leetcode/GUIDE.md)", "Edit(storypipe/**)", "Edit(desk/**)",
          "Edit(content/reddit/stories/**)", "Edit(content/reddit/scripts/**)", "Edit(config.yaml)", "WebSearch",
          *(f"Bash(.venv/bin/python -m storypipe {c}:*)" for c in ("upload", "posted", "tiktok-auth"))]

NEW = """Make a narrated LeetCode explainer video for content/leetcode/{slug}/request.md.

Read content/leetcode/GUIDE.md first and follow it exactly, then read content/leetcode/palindromes/scene.py and
content/leetcode/carfleet/scene.py as examples. Write content/leetcode/{slug}/narration.py, scene.py and (if you draw
props) make_images.py. Build, read the contact sheet, fix and rebuild until there are no errors, no timing
overruns over 0.5s and no layout problems. Every note in request.md must be in the video.
Only create or edit files inside content/leetcode/{slug}/."""

REVISE = """content/leetcode/{slug}/ is a finished narrated LeetCode video. The user added notes at the end of
content/leetcode/{slug}/request.md (the last "## More notes" section). Read content/leetcode/GUIDE.md, then apply those
notes to content/leetcode/{slug}/narration.py / scene.py / make_images.py, keeping everything else as it is.
Rebuild, read the contact sheet, fix until clean. Only edit files inside content/leetcode/{slug}/."""

TAIL = """

Also write content/leetcode/{slug}/caption.txt as GUIDE.md's "Caption" section says (keep it if it's still right).
End your reply with one line per note: `NOTE: <note> -> <where it shows up>`, then exactly one line:
`RESULT: content/leetcode/{slug}/output/<Scene>.mp4 <seconds>s` or `FAILED: <reason>`."""


def slugify(text):
    first = text.strip().splitlines()[0] if text.strip() else ""
    first = re.sub(r"^\s*(leetcode\s*)?#?\d+\s*[.:)-]?\s*", "", first, flags=re.I)  # "853. Car Fleet"
    return re.sub(r"[^a-z0-9]+", "-", first.lower())[:40].strip("-") or "leetcode"


def existing():
    return sorted(p.name for p in ANIM.iterdir() if p.is_dir() and p.name not in SHARED and not p.name.startswith("."))


def write_request(folder, question, notes, revise):
    req = folder / "request.md"
    if not revise:
        text = f"# {question.strip()}\n"
        if notes:
            text += f"\n## Notes\n\n{notes.strip()}\n"
        req.write_text(text)
    elif notes:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        with req.open("a") as f:
            f.write(f"\n## More notes ({stamp})\n\n{notes.strip()}\n")
    return req


PREFIX = "leet-"
DEFAULT_TAGS = "#leetcode #coding #programming #algorithms #datastructures #codinginterview"


def item_id(slug):
    return PREFIX + slug


def find_video(folder):
    res = folder / "result.json"
    if res.exists() and (v := json.loads(res.read_text()).get("video")) and (ROOT / v).exists():
        return ROOT / v
    mp4s = sorted((folder / "output").glob("*.mp4"))
    return mp4s[0] if mp4s else None


def caption(folder, slug):
    """caption.txt (title / hashtags / description paragraphs), or a plain one from request.md's title."""
    path = folder / "caption.txt"
    if path.exists() and path.read_text().strip():
        return path.read_text().strip() + "\n"
    req = folder / "request.md"
    title = req.read_text().splitlines()[0].lstrip("# ").strip() if req.exists() else slug.replace("-", " ").title()
    title = re.sub(r"^\d+\s*[.:)-]\s*", "", title)
    return (f"{title} Explained Visually | LeetCode\n\n{DEFAULT_TAGS}\n\n"
            f"An animated, step-by-step walkthrough of {title}: the idea, the example, and the complexity.\n")


def thumbnail_at(folder, duration):
    """THUMBNAIL_AT = <seconds> in narration.py, else 40% in (usually mid-walkthrough)."""
    nar = folder / "narration.py"
    m = re.search(r"^THUMBNAIL_AT\s*=\s*([\d.]+)", nar.read_text(), re.M) if nar.exists() else None
    return min(float(m.group(1)), duration - 0.5) if m else duration * 0.4


def stage(cfg, slug):
    """Copy the render into output/review/ with a thumbnail and caption so `upload` can post it."""
    folder, iid = ANIM / slug, item_id(slug)
    video = find_video(folder)
    if not video:
        raise SystemExit(f"content/leetcode/{slug}: no rendered video to stage")
    if iid in posted(cfg):
        print(f"stage: {iid} is already posted; not staging it again (remove it from posted.txt to re-upload)")
        return None
    review = cfg["review_dir"]
    review.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(video, review / f"{iid}.mp4")
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                         "-of", "csv=p=0", str(video)]).decode())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{thumbnail_at(folder, dur):.2f}", "-i", str(video),
                    "-frames:v", "1", "-vf", "scale=1280:720", "-q:v", "3", str(review / f"{iid}.jpg")], check=True)
    (review / f"{iid}.txt").write_text(caption(folder, slug))
    db.upsert_item(cfg, iid, kind="leet", status="rendered")
    print(f"staged output/review/{iid}.mp4 ({dur:.0f}s), upload with: upload {iid}")
    return iid


def parse_result(text):
    m = re.findall(r"^RESULT: (\S+\.mp4) ([\d.]+)s\s*$", text, re.M)
    failed = re.findall(r"^FAILED: (.*)$", text, re.M)
    notes = re.findall(r"^NOTE: (.*)$", text, re.M)
    if m:
        return {"video": m[-1][0], "seconds": float(m[-1][1]), "notes": notes}
    return {"error": failed[-1] if failed else "no RESULT line", "notes": notes}


def command(cfg, slug, revise, use=None):
    prompt = (REVISE if revise else NEW).format(slug=slug) + TAIL.format(slug=slug)
    others = [f"Edit(content/leetcode/{n}/**)" for n in existing() if n != slug]
    return llm.launch(cfg, "leet", prompt, use, ALLOWED, DENIED, others)


def run(cfg, question, notes=None, only_stage=False, use=None):
    if not question or not question.strip():
        raise SystemExit('leet "<question or existing slug>" [--notes "..."] [--stage]')
    slug = question.strip() if question.strip() in existing() else slugify(question)
    if only_stage:
        return stage(cfg, slug)
    folder = ANIM / slug
    revise = (folder / "scene.py").exists()
    if revise and not notes:
        raise SystemExit(f"content/leetcode/{slug} already exists; pass --notes to revise it")
    folder.mkdir(parents=True, exist_ok=True)
    write_request(folder, question, notes, revise)
    print(f"leet: {'revising' if revise else 'making'} content/leetcode/{slug} with {llm.label(cfg, 'leet', use)}",
          flush=True)

    opts = cfg.get("leet") or {}
    timeout = 60 * float(opts.get("timeout_min", 45))
    cmd, env, cli = command(cfg, slug, revise, use)
    log = cfg["work_dir"] / "agent" / f"leet-{slug}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    marker = folder / ".building"
    marker.write_text(str(time.time()))
    t = time.time()
    try:
        with log.open("w") as f:
            subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT,
                           text=True, timeout=timeout, env=env)
        result = parse_result(log.read_text())
    except subprocess.TimeoutExpired:
        result = {"error": f"timed out after {timeout / 60:.0f} min"}
    except FileNotFoundError:
        raise llm.missing(cli)
    finally:
        marker.unlink(missing_ok=True)
    result.update(slug=slug, log=str(log.relative_to(ROOT)), minutes=round((time.time() - t) / 60, 1))
    (folder / "result.json").write_text(json.dumps(result, indent=2))
    for n in result.get("notes", []):
        print(f"  note: {n}", flush=True)
    if "video" in result:
        print(f"leet done: {result['video']} ({result['seconds']:.0f}s)")
        stage(cfg, slug)
    else:
        print(f"leet FAILED: {result['error']} (see {result['log']})")
    return result
