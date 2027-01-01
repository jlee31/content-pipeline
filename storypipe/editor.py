"""Editor handoff. No Review or publication side effects."""
import hashlib
import json
import sys
from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from storypipe import meme


@contextmanager
def snapshot(cfg, path, draft=None):
    path = Path(path).resolve()
    text = path.read_text() if draft is None else draft
    with NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.stem}.editor-", suffix=".md") as f:
        f.write(text)
        f.flush()
        temp = Path(f.name)
        parts = meme.compilation_parts(temp)
        if parts is not None:
            sources = meme.check_parts(temp, parts, name=path.stem)
            stamp = str([(s.stat().st_mtime_ns, meme.parse(s, cfg)["clip"].stat().st_mtime_ns) for s in sources])
        else:
            stamp = str(meme.parse(temp, cfg)["clip"].stat().st_mtime_ns)
        key = hashlib.sha1((text + stamp).encode()).hexdigest()[:10]
        yield temp, key


def export(cfg, path, draft=None, out=None):
    path = Path(path)
    folder = Path(out or cfg["work_dir"] / "editor-export" / path.stem).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with snapshot(cfg, path, draft) as (temp, key):
        video = folder / f"{path.stem}-{key}.mp4"
        if not video.exists():
            with TemporaryDirectory(dir=folder) as scratch:
                if (parts := meme.compilation_parts(temp)) is not None:
                    meme.join_parts(cfg, temp, parts, Path(scratch))
                    cfg = dict(cfg, joined_editor_audio=True)
                _, rendered, _ = meme.render_only(cfg, temp, Path(scratch))
                # A concurrent export may already have fixed the music for this key.
                try:
                    video.hardlink_to(rendered)
                except FileExistsError:
                    pass
    return {"video": str(video), "meme": path.stem, "duration": meme.probe_duration(video)}


def command(cfg, args):
    with redirect_stdout(sys.stderr):
        draft = args.draft_file.read_text() if args.draft_file else None
        if args.command == "palmier-edit":
            from storypipe import palmier, palmier_layers
            client = palmier.Palmier()
            layers = palmier_layers.plan(cfg, args.source, draft)
            result = palmier_layers.send_layers(cfg, layers, Path(args.source).stem + "-edit", client, args.export)
        else:
            result = export(cfg, args.source, draft, args.out)
    folder = cfg["work_dir"] / "editor-export"
    folder.mkdir(parents=True, exist_ok=True)
    path = Path(args.source).resolve()
    current = dict(meme=path.stem, file=str(path), editor="palmier" if "timeline" in result else "capcut",
                   timeline=result.get("timeline"), at=datetime.now(timezone.utc).isoformat())
    with NamedTemporaryFile("w", dir=folder, delete=False) as f:
        json.dump(current, f)
    Path(f.name).replace(folder / "current.json")
    print(json.dumps(result))
