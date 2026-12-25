import json

import pytest

from storypipe import projects as p


@pytest.fixture
def cfg(tmp_path):
    return dict(root=tmp_path, projects_dir=tmp_path/"content/gta/projects",
                work_dir=tmp_path/"work", cuts_dir=tmp_path/"output/cuts",
                memes_dir=tmp_path/"content/gta/unsorted", trash_dir=tmp_path/"Trash")


def put(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def project(cfg):
    folder = cfg["projects_dir"]/"dec-22-02-08"
    item = p.Project(folder.name, "Dec 22 02:08", "a b.mov", "active", "2026-12-22", folder)
    put(item.video)
    p.write(item)
    return item


def test_write_then_read_roundtrip(project):
    assert p.read(project.folder) == project
    assert (project.folder/"project.yaml").read_text() == (
        "name: Dec 22 02:08\nrecording: a b.mov\nstatus: active\ncreated: 2026-12-22\n")


def test_read_without_recording_is_none(tmp_path):
    put(tmp_path/"project.yaml", "name: missing")
    assert p.read(tmp_path) is None


def test_default_name():
    assert p.default_name("2026-12-22 02-08-41") == "Dec 22 02:08"
    assert p.default_name("impound") == "impound"


def paths(cfg, video):
    return [fn(cfg, video) for fn in (p.scan_file, p.signals_file, p.sheets_dir,
            p.find_file, p.flags_file, p.cuts_dir, p.memes_dir)]


def test_resolvers_inside_project(cfg, project):
    assert paths(cfg, project.video) == [project.folder/x for x in (
        "scan/scan.json", "scan/signals.npz", "scan", "scan/find.json", "flags.json", "cuts", "memes")]


def test_resolvers_outside_project(cfg):
    assert paths(cfg, cfg["root"]/"r.mov") == [cfg["root"]/x for x in (
        "work/scan/r.json", "work/scan/r.npz", "work/scan/r", "work/find/r.json",
        "work/flags/r.json", "output/cuts/r", "content/gta/unsorted")]


def test_meme_files_and_path_span_projects(cfg, project):
    a = put(cfg["memes_dir"]/"x.md")
    b = put(project.folder/"memes/x.md")
    assert p.meme_files(cfg) == [a, b]
    assert p.meme_path(cfg, "x") == a


def test_unique_meme_id_spans_projects(cfg, project):
    put(cfg["memes_dir"]/"x.md")
    put(project.folder/"memes/x-2.md")
    assert p.unique_meme_id(cfg, "x") == "x-3"


@pytest.fixture
def recording(cfg):
    return put(cfg["root"]/"content/gta/recordings/r.mov", "original")


def test_create_moves_recording_and_writes_yaml(cfg, recording):
    item = p.create(cfg, recording)
    assert item.video.read_text() == "original" and not recording.exists()
    assert p.load_all(cfg) == [item]
    assert all((item.folder/name).is_dir() for name in ("memes", "scan", "cuts"))


def test_create_moves_memes_and_rewrites_clip(cfg, recording, monkeypatch):
    from storypipe import meme
    monkeypatch.setattr(meme, "ROOT", cfg["root"])
    old = put(cfg["memes_dir"]/"x.md", "clip: content/gta/recordings/r.mov\nstart: 0\nend: 2\n---\n")
    other = put(cfg["memes_dir"]/"y.md", "clip: other.mov")
    before = old.stat().st_mtime_ns
    item = p.create(cfg, recording)
    new = item.folder/"memes/x.md"
    assert new.read_text().startswith("clip: content/gta/projects/r/r.mov\n")
    assert meme.parse(new)["clip"] == item.video
    assert new.stat().st_mtime_ns == before
    assert other.exists() and not old.exists()


def test_create_moves_scan_flags_find_cuts(cfg, recording):
    scan, signals, sheets, find, flags, cuts, _ = paths(cfg, recording)
    sheet = put(sheets/"01.jpg")
    for path in (scan, find):
        put(path, json.dumps(dict(video=str(recording), moments=[dict(sheet=str(sheet))])))
    for path in (signals, flags, cuts/"raw.mp4"):
        put(path)
    item = p.create(cfg, recording)
    for path in (item.folder/"scan/scan.json", item.folder/"scan/find.json"):
        data = json.loads(path.read_text())
        assert data["video"] == str(item.video)
        assert data["moments"][0]["sheet"] == str(item.folder/"scan/01.jpg")
    for name in ("scan/signals.npz", "scan/01.jpg", "flags.json", "cuts/raw.mp4"):
        assert (item.folder/name).is_file()


def test_create_twice_raises_and_moves_nothing(cfg, project):
    with pytest.raises(SystemExit, match="already"):
        p.create(cfg, project.video)
    assert project.video.exists()


def test_create_missing_file_raises(cfg):
    with pytest.raises(SystemExit, match="missing"):
        p.create(cfg, cfg["root"]/"missing.mov")


def test_slug_collision_numbers(cfg, recording, project):
    assert p.create(cfg, recording, project.name).slug == project.slug + "-2"


def test_create_from_clips_subfolder(cfg, recording):
    video = put(recording.parent/"clips/a.mp4")
    assert p.create(cfg, video).video.is_file() and not video.exists()


def test_symlinked_recording(cfg, recording):
    alias = cfg["root"]/"videos/gta6"
    alias.parent.mkdir()
    alias.symlink_to(recording.parent)
    put(cfg["memes_dir"]/"x.md", "clip: videos/gta6/r.mov")
    item, = p.migrate(cfg)
    assert item.video.is_file() and not recording.exists()
    assert (item.folder/"memes/x.md").exists()


def test_dry_run_changes_nothing(cfg, recording, capsys):
    p.create(cfg, recording, dry_run=True)
    assert f"move {recording} -> " in capsys.readouterr().out
    assert recording.exists() and not cfg["projects_dir"].exists()


def test_migrate_only_recordings_with_work(cfg, recording):
    other = put(recording.parent/"untouched.mkv")
    put(p.flags_file(cfg, recording), "[]")
    assert [item.slug for item in p.migrate(cfg)] == ["r"]
    assert other.exists() and not p.migrate(cfg)


def test_rename_keeps_slug(cfg, project):
    assert p.rename(cfg, project.slug, "new").slug == project.slug
    assert p.set_status(cfg, project.slug, "archived").name == "new"
    assert p.read(project.folder).status == "archived"


def test_set_status_rejects_unknown(cfg, project):
    with pytest.raises(SystemExit):
        p.set_status(cfg, project.slug, "bad")


def test_delete_moves_project_to_trash(cfg, project):
    put(project.folder/"memes/a.md", "clip: x")
    put(cfg["trash_dir"]/project.slug)
    assert p.delete(cfg, project.slug).slug == project.slug
    assert not project.folder.exists() and p.load_all(cfg) == []
    assert (cfg["trash_dir"]/f"{project.slug}-2/memes/a.md").read_text() == "clip: x"


def test_delete_rejects_unknown_or_escaping_slug(cfg, project):
    for slug in ("nope", "..", "", "../dec-22-02-08"):
        with pytest.raises(SystemExit):
            p.delete(cfg, slug)
    assert project.video.exists()


def test_bad_scan_leaves_original_intact(cfg, recording):
    put(p.scan_file(cfg, recording), "{")
    with pytest.raises(SystemExit):
        p.create(cfg, recording)
    assert recording.exists()


def test_project_cli(cfg, recording, monkeypatch, capsys):
    from storypipe import cli
    monkeypatch.setattr(cli.config, "load", lambda: cfg)
    cli.main(["project", "new", str(recording), "--name", "Test Drive"])
    cli.main(["project", "rename", "test-drive", "City"])
    cli.main(["project", "archive", "test-drive"])
    cli.main(["project", "list"])
    assert capsys.readouterr().out.endswith("test-drive\tarchived\tCity\tr.mov\n")
    cli.main(["project", "unarchive", "test-drive"])
    assert p.load_all(cfg)[0].status == "active"
    cli.main(["project", "delete", "test-drive"])
    assert capsys.readouterr().out.endswith("Moved City to the Trash\n") and p.load_all(cfg) == []


def test_drive_paths_and_peek_follow_project(cfg, recording):
    clip = put(p.cuts_dir(cfg, recording)/"drives/x.mp4")
    put(p.scan_file(cfg, recording), json.dumps({"drives": [{"clip": str(clip)}]}))
    put(cfg["work_dir"]/"scan/peek/r_0-2.jpg")
    item = p.create(cfg, recording)
    data = json.loads(p.scan_file(cfg, item.video).read_text())
    assert data["drives"][0]["clip"] == str(item.folder/"cuts/drives/x.mp4")
    assert (item.folder/"scan/peek/r_0-2.jpg").exists()


def test_project_video_remains_available_as_story_background(cfg, recording):
    from storypipe.background import footage_files
    cfg["footage"] = {"gta6": [recording.parent]}
    item = p.create(cfg, recording)
    assert footage_files(cfg, "gta6") == [item.video]


def test_batch_renders_duplicate_id_only_once(cfg, project, monkeypatch):
    from storypipe import meme
    legacy = put(cfg["memes_dir"]/"same.md", "caption: old")
    put(project.folder/"memes/same.md", "caption: new")
    rendered = []
    monkeypatch.setattr(meme, "done", lambda *_: False)
    monkeypatch.setattr(meme, "run", lambda cfg, path: rendered.append(path) or 1)
    meme.batch(cfg)
    assert rendered == [legacy]


def test_batch_can_render_one_project(cfg, project, monkeypatch):
    from storypipe import meme
    put(cfg["memes_dir"]/"legacy.md", "caption: a")
    mine = put(project.folder/"memes/mine.md", "caption: b")
    other = cfg["projects_dir"]/"other"
    p.write(p.Project("other", "Other", "o.mov", "active", "2026-12-21", other))
    put(other/"o.mov")
    put(other/"memes/theirs.md", "caption: c")
    rendered = []
    monkeypatch.setattr(meme, "done", lambda *_: False)
    monkeypatch.setattr(meme, "run", lambda cfg, path: rendered.append(path) or 1)
    meme.batch(cfg, project.slug)
    assert rendered == [mine]


def test_batch_unknown_project_raises(cfg, monkeypatch):
    from storypipe import meme
    with pytest.raises(SystemExit, match="Unknown project"):
        meme.batch(cfg, "nope")


def test_rank_dir_inside_and_outside_project(cfg, project, recording):
    assert p.rank_dir(cfg, project.video) == project.folder/"scan/rank"
    assert p.rank_dir(cfg, recording) == cfg["work_dir"]/"rank"/recording.stem


def test_create_moves_rank_picks(cfg, recording):
    put(cfg["work_dir"]/"rank"/recording.stem/"0-60/picks.json", "[]")
    item = p.create(cfg, recording)
    assert (item.folder/"scan/rank/0-60/picks.json").is_file()


def test_moved_rank_picks_still_feed_review_candidates(cfg, recording, monkeypatch):
    from storypipe import clip_review
    monkeypatch.setattr(clip_review.scan, "contact_sheet", lambda video, start, end, dest, **_: dest)
    picks = dict(video=str(recording), moments=[dict(peak=40, start=35, end=45)])
    put(cfg["work_dir"]/"rank"/recording.stem/"0-60/picks.json", json.dumps(picks))
    item = p.create(cfg, recording)
    peaks = [m["peak"] for m in clip_review.candidates(cfg, item.video, dict(duration=60, moments=[]))]
    assert 40 in peaks
