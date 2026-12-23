import json
from subprocess import CompletedProcess

import pytest

from storypipe import agent, find_clips, flags, meme, projects, publish, scan, scout


@pytest.fixture
def project(tmp_path):
    gta = tmp_path / "content/gta"
    cfg = dict(root=tmp_path, projects_dir=gta / "projects", memes_dir=gta / "memes",
               work_dir=tmp_path / "work", cuts_dir=tmp_path / "cuts")
    video = tmp_path / "r.mov"
    video.touch()
    return cfg, projects.create(cfg, video, "Chase").video


def test_flag_cuts_for_project_video(project, monkeypatch):
    cfg, video = project
    (video.parent / "flags.json").write_text('[{"t": 8, "end": 14}]')
    outputs = []
    monkeypatch.setattr(scan, "probe_duration", lambda _: 30)
    monkeypatch.setattr(scan, "cut", lambda video, start, end, dest: outputs.append(dest))
    scan.cuts(cfg, video, only_flags=True)
    assert [dest.parent for dest in outputs] == [video.parent / "cuts"]


def test_scan_paths_for_project_video(project, monkeypatch):
    cfg, video = project
    folder = video.parent / "scan"
    assert scan.scan_path(cfg, video) == folder / "scan.json"
    assert scan.signals_path(cfg, video) == folder / "signals.npz"
    assert find_clips.result_path(cfg, video) == folder / "find.json"
    monkeypatch.setattr(find_clips, "_sheet", lambda *args: None)
    data = find_clips._store(cfg, video, "jump", [dict(start=5, end=10)], 30)
    assert data["matches"][0]["sheet"] == str(folder / "find/match-5-10.jpg")


def test_flags_path_for_project_video(project):
    cfg, video = project
    assert flags.path(cfg, video) == video.parent / "flags.json"


def test_memes_render_list_includes_project_memes(project, monkeypatch):
    cfg, video = project
    path = video.parent / "memes/jump.md"
    path.write_text("caption: about time\n")
    rendered = []
    monkeypatch.setattr(meme, "done", lambda *args: False)
    monkeypatch.setattr(meme, "run", lambda cfg, file: rendered.append(file) or 12)
    meme.batch(cfg)
    assert rendered == [path]


def test_publish_account_for_project_meme_is_gta(project):
    cfg, video = project
    (video.parent / "memes/jump.md").touch()
    assert publish.yt_account(cfg, "jump") == "gta"


@pytest.mark.parametrize("draft", [True, False])
def test_automemes_prompt_names_project_memes_dir(project, monkeypatch, draft):
    cfg, video = project
    (video.parent / "flags.json").write_text('[{"t": 8}]')
    monkeypatch.setattr(agent, "ROOT", cfg["root"])
    monkeypatch.setattr(agent.trending, "remind_if_stale", lambda: None)
    monkeypatch.setattr(agent.trending, "manual_context", lambda: "")
    prompts = []

    def fake_run(cmd, stdout, **kwargs):
        prompts.append(cmd[2])
        stdout.write(json.dumps({"result": "RESULT: jump 12.0s"}))
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(agent.subprocess, "run", fake_run)
    agent.memes(cfg, video, drafts_only=draft)
    assert "content/gta/projects/chase/memes/" in prompts[0]


def test_scout_draft_avoids_global_id_collisions(project, monkeypatch):
    cfg, video = project
    cfg["memes_dir"].mkdir()
    (cfg["memes_dir"] / "r-10.md").touch()
    monkeypatch.setattr(scout, "locate", lambda *args: {"keep": True})
    scout.finish(cfg, video, dict(peak=10, start=1, end=20), draft=True)
    assert (video.parent / "memes/r-10-2.md").is_file()
    assert scout.covered(cfg, video, 1, 20)
