import pytest

from storypipe import meme, palmier


class FakePalmier:
    def __init__(self, projects=(), assets=()):
        self.calls, self.projects, self.assets = [], list(projects), list(assets)

    def call(self, tool, **args):
        self.calls.append((tool, args))
        return {
            "manage_project": {"projects": [{"name": n} for n in self.projects]},
            "get_media": {"assets": self.assets},
            "import_media": {"mediaRef": "NEW1"},
            "create_timeline": {"timelineId": "TL1"},
            "add_clips": {"clips": [{"id": "C1"}]},
            "export_project": {"jobId": "J1"},
            "manage_exports": {"exports": [{"jobId": "J1", "status": "completed", "path": "/out.mp4"}]},
        }.get(tool, {})


def test_send_creates_project_imports_grades_and_exports(tmp_path):
    rec = tmp_path / "rec.mov"
    rec.touch()
    p = FakePalmier()
    r = palmier.send({"cuts_dir": tmp_path / "cuts"}, rec, 10, 25, "punchy", "crash", client=p)
    assert r == {"timeline": "TL1", "clip": "C1", "out": "/out.mp4"}
    tools = [t for t, _ in p.calls]
    assert tools[:2] == ["manage_project", "manage_project"] and p.calls[1][1]["action"] == "create"
    assert "import_media" in tools
    add = dict(p.calls)["add_clips"]["entries"][0]
    assert add == {"mediaRef": "NEW1", "startFrame": 0, "source": [10, 25]}
    color = dict(p.calls)["apply_color"]
    assert color["clipIds"] == ["C1"] and color["reset"] and color["saturation"] == palmier.LOOKS["punchy"]["saturation"]
    assert dict(p.calls)["apply_effect"]["effects"] == palmier.DETAIL
    assert dict(p.calls)["export_project"]["resolution"] == "4K"
    assert dict(p.calls)["export_project"]["outputPath"] == str(tmp_path / "cuts" / "palmier" / "crash-punchy.mp4")


def test_send_reuses_project_and_media_and_skips_grade_without_a_look(tmp_path):
    rec = tmp_path / "rec.mov"
    rec.touch()
    p = FakePalmier(projects=[palmier.PROJECT], assets=[{"name": "rec", "type": "video", "id": "OLD"}])
    palmier.send({"cuts_dir": tmp_path}, rec, 0, 5, "", export=False, client=p, sharp=False)
    tools = [t for t, _ in p.calls]
    assert p.calls[1][1]["action"] == "open" and "import_media" not in tools
    assert "apply_color" not in tools and "apply_effect" not in tools
    assert dict(p.calls)["add_clips"]["entries"][0]["mediaRef"] == "OLD"


def test_send_refuses_bad_input(tmp_path):
    with pytest.raises(SystemExit, match="remux"):
        palmier.send({}, tmp_path / "rec.mkv", 0, 5, client=FakePalmier())
    with pytest.raises(SystemExit, match="unknown look"):
        palmier.send({}, tmp_path / "rec.mov", 0, 5, "neon", client=FakePalmier())


def test_looks_match_the_ffmpeg_presets():
    assert set(palmier.LOOKS) == set(meme.CC_PRESETS)
