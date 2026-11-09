"""python -m storypipe <command> ...

  add <reddit-url> | add --text story.md     -> prints story id
  script|voice|bg|captions|card|render <id>  -> run one stage
  make <reddit-url> | make --text story.md | make <id>   -> every stage
  batch                                      -> make every script in scripts/ not rendered yet
"""
import argparse
import time

from storypipe import background, captions, card, clean, config, ingest, render, voice

STAGES = {
    "script": clean.run,
    "voice": voice.run,
    "bg": background.run,
    "captions": captions.run,
    "card": card.run,
    "render": render.run,
}


def resolve(cfg, source, text):
    """URL or --text -> ingest and return the new id; anything else is an existing id."""
    if text:
        return ingest.run(cfg, text=text)
    if source.startswith("http"):
        return ingest.run(cfg, url=source)
    return source


def main():
    p = argparse.ArgumentParser(prog="storypipe", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["add", "make", "batch", *STAGES])
    p.add_argument("source", nargs="?", help="reddit URL or story id")
    p.add_argument("--text", help="path to a text file: title on line 1, body below")
    args = p.parse_args()
    cfg = config.load()
    if args.command == "batch":
        return batch(cfg)
    if not args.source and not args.text:
        p.error("give a reddit URL, a story id, or --text FILE")

    if args.command == "add":
        resolve(cfg, args.source, args.text)
        return
    story_id = resolve(cfg, args.source or "", args.text)
    if args.command == "make":
        make(cfg, story_id)
    else:
        STAGES[args.command](cfg, config.story_dir(cfg, story_id))


def make(cfg, story_id):
    d = config.story_dir(cfg, story_id)
    for name, fn in STAGES.items():
        t = time.time()
        fn(cfg, d)
        print(f"  ({name} {time.time() - t:.1f}s)")


def batch(cfg):
    files = sorted(f for f in cfg["scripts_dir"].glob("*") if f.suffix.lower() in {".md", ".txt"})
    todo = [f for f in files if not (cfg["review_dir"] / f"{ingest.from_text(f)['id']}.mp4").exists()]
    print(f"batch: {len(todo)} new of {len(files)} scripts in {cfg['scripts_dir']}")
    results = []
    for i, f in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] {f.name}")
        try:
            story_id = ingest.run(cfg, text=f)
            make(cfg, story_id)
            dur = config.read_json(cfg["work_dir"] / story_id / "words.json")["duration"]
            ok = cfg["length"]["min"] <= dur <= cfg["length"]["max"]
            results.append(f"  {'ok  ' if ok else 'LONG' if dur > cfg['length']['max'] else 'SHORT'} {dur:5.1f}s  {f.name}")
        except (Exception, SystemExit) as e:
            results.append(f"  FAIL         {f.name}: {e}")
    print("\nbatch done:\n" + "\n".join(results))
