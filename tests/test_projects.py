import json

import pytest

from storypipe import projects as p


@pytest.fixture
def cfg(tmp_path):
    return dict(root=tmp_path, projects_dir=tmp_path/"content/gta/projects",
                work_dir=tmp_path/"work", cuts_dir=tmp_path/"output/cuts",
                memes_dir=tmp_path/"content/gta/memes")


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
        "work/flags/r.json", "output/cuts/r", "content/gta/memes")]


def test_meme_files_and_path_span_projects(cfg, project):
    a = put(cfg["memes_dir"]/"x.md")
    b = put(project.folder/"memes/x.md")
    assert p.meme_files(cfg) == [a, b]
    assert p.meme_path(cfg, "x") == a


def test_unique_meme_id_spans_projects(cfg, project):
    put(cfg["memes_dir"]/"x.md")
    put(project.folder/"memes/x-2.md")
    assert p.unique_meme_id(cfg, "x") == "x-3"
