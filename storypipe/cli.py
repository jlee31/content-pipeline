"""python -m storypipe <command> ...

  add <reddit-url> | add --text story.md     -> prints story id
  script|voice|bg|captions|card|render <id>  -> run one stage
  make <reddit-url> | make --text story.md | make <id>   -> every stage
  batch                                      -> make every script in content/reddit/scripts/ not rendered yet

  project new <recording> [--name N] | list | migrate [--dry-run]
  project rename <slug> <name> | archive <slug> | unarchive <slug> | delete <slug>
  scan [file|folder] [--force]               -> find good moments + dead seconds in recordings
  transcript <recording> [--query phrase]    -> search local speech by timestamp
  find <recording> --notes "..." [--force]   -> find stretches that match a description
  peek <file> <start> <end>                  -> frame sheet of one stretch (to fine-tune a clip)
  sound <url|file> <start> <end> [--name x] [--drop T] -> save a YouTube or local sound with a beat marker
  sound                                       -> import every new song in assets/music/ (its loudest minute)
  meme <project>/memes/<name>.md                       -> render one captioned clip
  memes [project-slug]                       -> render unrendered memes across all projects and legacy drafts, or one project's
  automemes <recording> [--flags] [--min-score N]
                                             -> a headless agent (claude or codex) writes + renders memes from a scanned and/or
                                                flagged recording (--flags: only your Storydesk flags).
                                                --min-score drafts every saved moment at or above N (0-100; default memes.min_score).
  finish-memes [recording]                   -> caption, trim, and add one sound and one reaction to caption-less drafts
  flag-edit <recording> [--notes "..."]       -> make one vertical Short from the recording's flags and stage it in Review
  cuts [file|folder]                         -> raw 16:9 clip of every scanned moment -> project cuts/ or legacy output/cuts/
  drives [file|folder] [len] [n]             -> n steady driving clips of len seconds (default 60, 12) -> project cuts/drives/ or legacy output/cuts/<stem>/drives/
  palmier <file> <start> <end> [--look punchy|natural|warm|crisp|none] [--name x]
                                             -> grade + sharpen that stretch in Palmier Pro (must be open), 4K export to output/cuts/palmier/
  posted <id ...> | posted all               -> flag as posted with details missing; keep review files
  posted <id> --platform yt|tt|ig --url URL [--remote-id ID] [--at ISO] [--by NAME]
                                             -> log a hand post; review files leave only after every intended platform
  unpost <id> --platform yt|tt|ig            -> forget a post deleted on that platform so upload posts it again
  posted-check                               -> report mismatches among uploads, published.json, and posted.txt
  snapshots backfill [--dry-run]             -> one-time publish snapshots for already-posted items
  snapshots export [--csv PATH]              -> export publish_snapshots_v (default work/publish_snapshots.csv)
  provenance <id> <legacy|scout|hand>        -> record how a meme draft was created (first write wins)
  schedule                                   -> give every rendered story a spaced YouTube publishAt slot,
                                                capped at publish.daily_cap/day; TikTok stays manual
  status                                     -> counts per status + the queue, with file state warnings
  stats [--json] | stats pull [--platform youtube|instagram|tiktok] [--if-due] | stats due [--json]
  stats schedule [status|off]                -> pull due stats every hour in the background (macOS)
  stats enter --item ID --platform instagram|tiktok|youtube --views N ...
  stats import <csv> | stats link [--dry-run] [--platform ...] [--item ID --remote ID]

  winners                                    -> rank recent GTA-clip Shorts against each account's median;
                                                write assets/trending/briefs/<date>.md
  leet "<question>" [--notes "..."]          -> narrated LeetCode animation in content/leetcode/<slug>/ (headless agent)
  leet <slug> --notes "..."                  -> revise that animation with more notes
  leet <slug> --stage                        -> copy its render to output/review/leet-<slug>.* so `upload` can post it
  auto|automemes|leet ... --llm openrouter   -> run that agent on OpenRouter (or `--llm codex`) instead of your Claude login
                                                (or --llm openrouter:<model>; defaults in config.yaml agents:)
  llm [claude|codex|openrouter[:<model>]|config]    -> show / flip which LLM every agent uses (Storydesk's LLM button)
"""
import argparse
import json
import sys
import time
from pathlib import Path

from storypipe import background, captions, card, clean, config, ingest, meme, render, scan, voice
from storypipe import (projects, agent, db, fetch, grade, handpost, leet, llm, palmier, publish, schedule, snapshots, stats,
                       stats_schedule, winners)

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


def platform_name(raw):
    name = {"yt": "youtube", "tt": "tiktok", "ig": "instagram"}.get(raw.strip().lower(), raw.strip().lower())
    if name not in handpost.PLATFORMS:
        raise argparse.ArgumentTypeError(f"unknown platform '{raw}' (youtube|tiktok|instagram)")
    return name


def main(argv=None):
    p = argparse.ArgumentParser(prog="storypipe", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["palmier-edit", "editor-export", "project", "add", "make", "batch", *STAGES, "scan", "find", "transcript", "peek", "sound", "flag-window", "meme", "memes", "cuts", "grade", "drives", "palmier", "posted", "unpost",
                                       "posted-check", "snapshots", "provenance",
                                       "fetch", "auto", "automemes", "finish-memes", "flag-edit", "meme-revise", "meme-caption-preview", "meme-dialogue-preview", "upload", "schedule", "tiktok-auth", "youtube-auth", "youtube-status", "instagram-status", "status", "stats", "winners", "usage", "leet", "llm-env", "llm"])
    p.add_argument("source", nargs="?", help="reddit URL, story id, or file")
    p.add_argument("--settled-song", action="append", help=argparse.SUPPRESS)
    p.add_argument("times", nargs="*", help="peek: start end | posted: more ids")
    p.add_argument("--text", help="path to a text file: title on line 1, body below")
    p.add_argument("--force", action="store_true", help="scan: rescan files already scanned | youtube-auth: sign in again even if logged in")
    p.add_argument("--yt", action="store_true", help="upload: YouTube only")
    p.add_argument("--keep-review-until-both", action="store_true", help="upload: keep the review files until every platform succeeds")
    p.add_argument("--stats", action="store_true", help="tiktok-auth: also ask for video stats (the app needs video.list)")
    p.add_argument("--tt", action="store_true", help="upload: TikTok only")
    p.add_argument("--ig", action="store_true", help="upload: Instagram (public, not in the default; must be asked for)")
    p.add_argument("--notes", help="leet, meme-revise or flag-edit: instructions for the agent")
    p.add_argument("--draft", help="meme-revise: current draft text, including unsaved edits")
    p.add_argument("--stage", action="store_true", help="leet: just stage an existing render for upload")
    p.add_argument("--at", help="upload/posted: ISO 8601 UTC time (YouTube publishAt, or hand-post public time)")
    p.add_argument("--platform", action="append", dest="platforms", type=platform_name,
                   help="posted/stats: the platform (youtube|tiktok|instagram, or yt|tt|ig)")
    p.add_argument("--url", help="posted / stats link: public URL")
    p.add_argument("--remote-id", dest="remote_id", help="posted: remote video id when the URL is not handy")
    p.add_argument("--by", help="posted: who hand-posted the video")
    p.add_argument("--csv", help="snapshots export: output CSV path (default work/publish_snapshots.csv)")
    p.add_argument("--mode", choices=["legacy", "scout"], help="automemes: override the editing mode")
    p.add_argument("--drafts-only", action="store_true", help="automemes: save editable clip drafts")
    p.add_argument("--min-score", type=int, help="automemes: draft saved moments at or above this rubric score (0-100; default memes.min_score)")
    p.add_argument("--flags", action="store_true", help="automemes/cuts: only the moments flagged in Storydesk")
    p.add_argument("--look", help="grade: comma-separated looks or .cube LUTs (default: all presets) | palmier: one look or none")
    p.add_argument("--drop", type=meme.seconds, help="sound: beat timestamp in the source video")
    p.add_argument("--name", help="sound: output name | palmier: name for the timeline and export")
    p.add_argument("--no-sharp", action="store_true", help="palmier: skip the sharpen/clarity stack and 4K export")
    p.add_argument("--seconds", type=float, help="grade: only the first N seconds of each clip")
    p.add_argument("--llm", help="auto/automemes/leet: claude | codex | openrouter | <provider>:<model> (default: config.yaml agents:)")
    p.add_argument("--json", action="store_true", help="stats: print the report as JSON")
    p.add_argument("--dry-run", action="store_true", help="stats link / snapshots backfill: preview only")
    p.add_argument("--if-due", action="store_true", help="stats pull: only platforms with a new snapshot due or an old pull")
    p.add_argument("--item", help="stats enter/link: pipeline item id")
    p.add_argument("--remote", help="stats link: platform video or media id")
    p.add_argument("--public-at", help="stats enter/link: ISO 8601 time the video became public")
    p.add_argument("--views", type=float, help="stats enter: views")
    p.add_argument("--likes", type=float, help="stats enter: likes")
    p.add_argument("--comments", type=float, help="stats enter: comments")
    p.add_argument("--shares", type=float, help="stats enter: shares")
    p.add_argument("--saves", type=float, help="stats enter: saves")
    p.add_argument("--reach", type=float, help="stats enter: reach")
    p.add_argument("--avg-view-seconds", type=float, help="stats enter: average watch seconds")
    p.add_argument("--avg-view-pct", type=float, help="stats enter: average percent viewed")
    p.add_argument("--privacy", help="stats enter: public or private")
    p.add_argument("--days", type=float, default=7, help="usage: lookback in days")
    p.add_argument("--track", type=int, default=1, help="transcript: audio track number (1-based)")
    p.add_argument("--query", help="transcript: search for a spoken phrase")
    p.add_argument("--export", action="store_true")
    p.add_argument("--draft-file", type=Path)
    p.add_argument("--out", type=Path)
    # Intermixed so `meme-revise --notes=... --draft=... path` works: plain parse_args
    # drops the path when options sit between the command and an optional positional.
    args = p.parse_intermixed_args(argv)
    cfg = config.load()
    if args.command == "project":
        action = args.source
        values = args.times
        if args.dry_run and action != "migrate":
            p.error("--dry-run is for project migrate")
        if action == "list" and not values:
            for item in projects.load_all(cfg):
                print(item.slug, item.status, item.name, item.recording, sep="\t")
            return
        if action == "migrate" and not values:
            items = projects.migrate(cfg, dry_run=args.dry_run)
            if not args.dry_run:
                print(f"Migrated {len(items)} projects")
            return
        if action == "new" and len(values) == 1:
            item = projects.create(cfg, Path(values[0]), args.name)
        elif action == "rename" and len(values) == 2:
            item = projects.rename(cfg, *values)
        elif action == "delete" and len(values) == 1:
            item = projects.delete(cfg, values[0])
            return print(f"Moved {item.name} to the Trash")
        elif action in ("archive", "unarchive") and len(values) == 1:
            item = projects.set_status(cfg, values[0], "active" if action == "unarchive" else "archived")
        else:
            p.error("project new <recording> [--name N] | list | migrate [--dry-run] | rename <slug> <name> | archive <slug> | unarchive <slug> | delete <slug>")
        return print(f"{item.name} ({item.status}) · {item.slug}")
    # Utilities and stats handle their own state. In particular, stats reports must stay read-only.
    if args.command == "transcript":
        if not args.source or args.times or args.track < 1:
            p.error("transcript <project recording> [--track 1] [--query phrase]")
        from storypipe import transcript
        return transcript.run(cfg, args.source, args.track, args.query, args.force)
    if args.command == "sound":
        from storypipe import sound

        if not args.source:  # import every new song in assets/music/
            return 1 if sound.sync(cfg, args.settled_song) else 0
        if not args.times and Path(args.source).is_file():  # a local song: pick its loudest minute
            start, end, drop = sound.best_part(sound.loudness(args.source), meme.media_duration(Path(args.source)))
            args.times = [str(start), str(end)]
            args.drop = drop if args.drop is None else args.drop
        if len(args.times) != 2:
            p.error("sound [<url|file> [<start> <end>]] [--name x] [--drop T] [--force]")
        try:
            start, end = map(meme.seconds, args.times)
        except ValueError:
            p.error("sound times must be seconds, m:ss or h:mm:ss")
        out = sound.fetch(cfg, args.source, start, end, args.name, args.drop, args.force)
        offset = args.drop - start if args.drop is not None else 0
        return print(f"sound: {end - start:g}s, drop at {offset:g}s -> {out.relative_to(config.ROOT) if out.is_relative_to(config.ROOT) else out}")
    if args.command == "usage":
        from storypipe import usage
        print(f"{'TASK':24} {'CALLS':>6} {'INPUT':>12} {'CACHED':>12} {'OUTPUT':>10} {'COST USD':>10}")
        for row in usage.summary(cfg, args.days):
            print("{task:24} {calls:6} {input:12} {cached:12} {output:10} {cost_usd:10.4f}".format(**row))
        return
    # Storydesk calls these helpers for configuration, previews and account checks.
    if args.command not in ("editor-export", "palmier-edit", "llm", "llm-env", "flag-window", "meme-caption-preview", "meme-dialogue-preview",
                            "youtube-auth", "youtube-status", "tiktok-auth",
                            "instagram-status", "schedule", "stats", "winners", "posted-check",
                            "snapshots", "provenance"):
        db.check_files(cfg)
    if args.command == "flag-window":
        from storypipe import flag_window
        from storypipe.background import probe_duration
        if not args.source or len(args.times) != 1:
            p.error("flag-window <recording> <seconds> [--notes ...]")
        flag = {"t": float(args.times[0]), "end": None, "note": args.notes or ""}
        return print(json.dumps(flag_window.resolve(cfg, args.source, flag, probe_duration(args.source), args.llm)))
    if args.command == "status":
        return print(db.report(cfg))
    if args.command == "stats":
        if args.source not in (None, "pull", "link", "due", "enter", "import", "schedule"):
            p.error("stats [--json] | stats pull | stats schedule | stats due | stats enter | stats import <csv> | stats link")
        if len(args.platforms or []) > 1:
            p.error("stats takes one --platform")
        platform = args.platforms[0] if args.platforms else None
        if args.source == "pull":
            if args.times:
                p.error("stats pull [--platform youtube|instagram|tiktok] [--if-due]")
            if not stats.pull(cfg, platform=platform, if_due=args.if_due):
                raise SystemExit(1)
            return
        if args.source == "schedule":
            if len(args.times) > 1:
                p.error("stats schedule [status|off]")
            return stats_schedule.run(args.times[0] if args.times else None)
        if args.source == "due":
            rows = stats.due(cfg)
            if args.json:
                return print(json.dumps(rows))
            if not rows:
                print("No snapshots are due.")
                return
            print(f"{'ID':<42} {'PLATFORM':<10} {'SNAP':<5} {'AGE H':>7} {'STATE'}")
            for row in rows:
                state = "overdue" if row["overdue"] else "due"
                age = "—" if row["age_hours"] is None else f"{row['age_hours']:.1f}"
                print(f"{row['item_id']:<42} {row['platform']:<10} {row['snapshot']:<5} {age:>7} {state}")
            return
        if args.source == "enter":
            if not args.item or not platform:
                p.error("stats enter --item ID --platform youtube|instagram|tiktok [--views N ...]")
            stats.record_manual(cfg, args.item, platform, {
                "views": args.views, "likes": args.likes, "comments": args.comments, "shares": args.shares,
                "saves": args.saves, "reach": args.reach, "avg_view_seconds": args.avg_view_seconds,
                "avg_view_pct": args.avg_view_pct, "privacy": args.privacy,
            }, public_at=args.public_at)
            return
        if args.source == "import":
            if len(args.times) != 1:
                p.error("stats import <csv>")
            stats.import_csv(cfg, Path(args.times[0]))
            return
        if args.source == "link":
            stats.link(cfg, args.dry_run, platform, args.item, args.remote, args.url, args.public_at)
            return
        if args.times:
            p.error("stats [--json] | stats pull | stats schedule | stats due | stats enter | stats import <csv> | stats link")
        report = stats.report(cfg)
        if args.json:
            return print(json.dumps(report))
        print(f"{'ID':<32} {'PLAT':<9} {'PRIVACY':<9} {'AGE':>4} {'VIEWS':>8} {'24H':>7} {'72H':>7} {'7D':>7} {'LIKES':>6}")
        for row in report["rows"]:
            values = [row.get(key) for key in ("age_days", "views", "views_24h", "views_72h", "views_7d", "likes")]
            values = ["—" if v is None else f"{v:g}" for v in values]
            print(f"{row['item_id']:<32} {row.get('platform') or '—':<9} {row.get('privacy') or '—':<9} " + " ".join(
                f"{value:>{width}}" for value, width in zip(values, (4, 8, 7, 7, 7, 6))))
        if report["due"]:
            print(f"{len(report['due'])} snapshots due. Run `stats due` for the list.")
        return
    if args.command == "batch":
        return batch(cfg)
    if args.command == "fetch":
        return fetch.run(cfg, args.source)
    if args.command == "auto":
        return agent.run(cfg, args.source, args.llm)
    if args.command == "automemes":
        if not args.source:
            p.error("automemes <recording> [--flags] [--drafts-only] [--min-score N] [--mode legacy|scout]")
        return agent.memes(cfg, args.source, args.llm, args.flags, drafts_only=args.drafts_only,
                           min_score=args.min_score, mode=args.mode)
    if args.command == "finish-memes":
        return agent.finish_memes(cfg, args.source, args.llm)
    if args.command == "flag-edit":
        from storypipe import flag_edit

        if not args.source or args.times:
            p.error('flag-edit <recording> [--notes "..."] [--llm PROVIDER]')
        return flag_edit.run(cfg, args.source, args.notes or "", args.llm)
    if args.command == "meme-revise":
        return agent.revise_meme(cfg, args.source, args.notes, args.draft, args.llm)
    if args.command == "meme-dialogue-preview":
        if not args.source:
            p.error("meme-dialogue-preview requires a recording")
        return print(meme.preview_dialogue(cfg, args.source, sys.stdin.read()))
    if args.command == "meme-caption-preview":
        return print(meme.preview_caption(cfg, sys.stdin.read()))
    if args.command == "leet":
        return leet.run(cfg, " ".join([args.source or "", *args.times]).strip(), args.notes, args.stage, args.llm)
    if args.command == "llm":  # show / flip the app-wide switch
        if args.source:
            llm.set_switch(cfg, args.source)
        print(f"agents run on: {llm.label(cfg, 'auto')}" + ("" if llm.switch(cfg) else " (from config.yaml)"))
        return
    if args.command == "llm-env":  # for storydesk: how to launch the agent CLI for a task, as JSON
        task = args.source or "draft"
        extra, add, drop = llm.setup(cfg, task, args.llm)
        return print(json.dumps({"cli": llm.cli(cfg, task, args.llm),
                                 "args": extra, "set": add, "unset": drop, "label": llm.label(cfg, task, args.llm)}))
    if args.command == "upload":
        ids = [args.source, *args.times] if args.source else []
        # no platform flag -> YouTube + TikTok (both land private); Instagram is public-only, so it's never
        # part of the default and must be asked for with --ig.
        none = not (args.yt or args.tt or args.ig)
        summary = publish.run(cfg, ids, yt=none or args.yt, tt=none or args.tt, ig=args.ig,
                              publish_at=args.at, keep_review_until_both=args.keep_review_until_both)
        if any(line.lstrip().startswith(("FAIL", "MISSING")) for line in summary):
            raise SystemExit(1)  # so Storydesk marks the job failed
        return
    if args.command == "youtube-auth":
        if args.source not in publish.ACCOUNTS:
            raise SystemExit(f"youtube-auth <{'|'.join(publish.ACCOUNTS)}>")
        publish.youtube_client(cfg, args.source, force=args.force)
        return print(f"youtube: '{args.source}' logged in")
    if args.command == "youtube-status":  # for storydesk: JSON list of {account, status, message}
        if args.source and args.source not in publish.ACCOUNTS:
            raise SystemExit(f"youtube-status [{'|'.join(publish.ACCOUNTS)}]")
        accounts = [args.source] if args.source else publish.ACCOUNTS
        return print(json.dumps([publish.youtube_account_status(cfg, a) for a in accounts]))
    if args.command == "winners":
        return print(f"winners: {winners.run(cfg)}")
    if args.command == "schedule":
        scheduled = schedule.run(cfg)
        if not scheduled:
            return print("schedule: nothing rendered and waiting")
        return print("\n".join(f"  scheduled  {i}  {at}" for i, at in scheduled))
    if args.command == "tiktok-auth":
        return publish.tiktok_auth(cfg, stats=args.stats)
    if args.command == "instagram-status":  # for storydesk: {status, message}
        return print(json.dumps(publish.instagram_account_status(cfg)))
    if args.command == "scan":
        return scan.run(cfg, args.source, force=args.force)
    if args.command == "find":
        if not args.source or not (args.notes or "").strip():
            p.error('find <recording> --notes "what to look for"')
        from storypipe.find_clips import find
        return find(cfg, args.source, args.notes, args.llm, force=args.force)
    if args.command == "memes":
        return meme.batch(cfg, args.source)
    if args.command in ("editor-export", "palmier-edit"):
        from storypipe import editor
        if not args.source:
            p.error(f"{args.command} requires a meme file")
        return editor.command(cfg, args)
    if args.command == "meme":
        return meme.run(cfg, args.source)
    if args.command == "cuts":
        return scan.cuts(cfg, args.source, args.flags)
    if args.command == "grade":
        if not args.source:
            p.error(f"grade <clip|folder> [--look {','.join(grade.LOOKS)}|file.cube] [--seconds N]")
        return grade.run(cfg, args.source, args.look.split(",") if args.look else None, args.seconds)
    if args.command == "drives":
        return scan.drives(cfg, args.source, *(int(x) for x in args.times[:2]))
    if args.command == "posted-check":
        return print(handpost.format_check(handpost.check(cfg)))
    if args.command == "snapshots":
        if args.source == "backfill":
            result = snapshots.backfill(cfg, dry_run=args.dry_run)
            planned = result["planned"]
            if args.dry_run:
                print(f"snapshots backfill: would write {len(planned)} row(s)")
            else:
                print(f"snapshots backfill: wrote {len(result['written'])} of {len(planned)} planned")
            for item_id, platform in planned:
                print(f"  {item_id}  {platform}")
            return
        if args.source == "export":
            dest = Path(args.csv) if args.csv else cfg["work_dir"] / "publish_snapshots.csv"
            n = snapshots.export_csv(cfg, dest)
            return print(f"snapshots export: {n} row(s) -> {dest}")
        p.error("snapshots backfill [--dry-run] | snapshots export [--csv PATH]")
    if args.command == "provenance":
        if not args.source or not args.times:
            p.error("provenance <id> <legacy|scout|hand>")
        mode = args.times[0]
        if mode not in snapshots.MODES:
            p.error(f"provenance mode must be one of {', '.join(snapshots.MODES)}")
        provider = model = None
        if mode in ("legacy", "scout"):
            provider, model = llm.choice(cfg, "automemes", args.llm)
        row = snapshots.set_provenance(cfg, args.source, mode, provider=provider, model=model)
        return print(f"provenance: {args.source} -> {row['mode']}"
                     + (f" ({row['provider']}/{row['model']})" if row.get("provider") else ""))
    if args.command == "unpost":
        if not args.source or args.times or len(args.platforms or []) != 1:
            p.error("unpost <id> --platform youtube|tiktok|instagram")
        prior = handpost.forget(cfg, args.source, args.platforms[0])
        return print(f"forgot {args.source} {args.platforms[0]} {prior.get('url') or prior.get('id') or ''}".rstrip()
                     + f"; upload {args.source} posts it again")
    if args.command == "posted":
        ids = [args.source, *args.times] if args.source else []
        if ids == ["all"]:
            ids = sorted(f.stem for f in cfg["review_dir"].glob("*.mp4"))
        if not ids:
            p.error("posted <id ...> | posted all")
        if args.platforms or args.url or args.remote_id:
            if len(ids) != 1:
                p.error("hand-post logs one id at a time: posted <id> --platform ... --url ...")
            if len(args.platforms or []) != 1:
                p.error("hand-post needs exactly one --platform youtube|tiktok|instagram (each platform has its own URL)")
            result = handpost.record(cfg, ids[0], args.platforms[0], url=args.url or "",
                                     remote_id=args.remote_id or "", at=args.at, by=args.by)
            missing = handpost.missing_platforms(cfg, ids[0])
            extra = f"; still missing {', '.join(missing)}" if missing else "; review files cleared"
            return print(f"posted: {ids[0]} {args.platforms[0]} {result.get('id')} {result.get('url')}{extra}")
        flagged = handpost.flag_missing(cfg, ids)
        return print(f"posted: {len(flagged)} marked details missing, review files kept for {', '.join(ids)}")
    if args.command == "palmier":
        if not args.source or len(args.times) != 2:
            p.error("palmier <file> <start> <end> [--look punchy] [--name x]")
        a, b = (meme.seconds(t) for t in args.times)
        look = "" if args.look == "none" else (args.look or "punchy")
        r = palmier.send(cfg, args.source, a, b, look, args.name, sharp=not args.no_sharp)
        return print(f"palmier: timeline {r['timeline']} in project {palmier.PROJECT}, exported {r['out']}")
    if args.command == "peek":
        if not args.source or len(args.times) != 2:
            p.error("peek <file> <start> <end>")
        a, b = (meme.seconds(t) for t in args.times)
        dest = projects.sheets_dir(cfg, args.source) / "peek" / f"{Path(args.source).stem}_{scan.stamp(a)}-{scan.stamp(b)}.jpg"
        return print(scan.contact_sheet(args.source, a, b, dest))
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
    todo = [f for f in files if not config.done(cfg, ingest.from_text(f)["id"])]
    print(f"batch: {len(todo)} new of {len(files)} scripts in {cfg['scripts_dir']}")
    results = []
    for i, f in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] {f.name}")
        try:
            story_id = ingest.run(cfg, text=f)
            make(cfg, story_id)
            dur = config.read_json(cfg["work_dir"] / story_id / "words.json")["duration"]
            lo, hi = voice.length_range(cfg, config.read_json(cfg["work_dir"] / story_id / "story.json"))
            ok = lo <= dur <= hi
            results.append(f"  {'ok  ' if ok else 'LONG' if dur > hi else 'SHORT'} {dur:5.1f}s  {f.name}")
        except (Exception, SystemExit) as e:
            results.append(f"  FAIL         {f.name}: {e}")
    print("\nbatch done:\n" + "\n".join(results))
