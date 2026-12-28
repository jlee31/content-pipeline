"""The scorer sees every second around an event, so a short crash cannot fall between two frames."""
import json

import pytest
from PIL import Image

from storypipe import clip_review, scan


def gaps(times, lo, hi):
    inside = [t for t in times if lo <= t <= hi]
    return [b - a for a, b in zip(inside, inside[1:])]


@pytest.mark.parametrize("m,action", [
    ({"peak": 98, "start": 78, "end": 108}, 96),
    ({"peak": 66, "start": 36, "end": 66, "kind": "death"}, 61),   # the peak is the sting after the action
    ({"peak": 4, "start": 0, "end": 30}, 3),
    ({"peak": 104, "start": 98, "end": 110}, 104),
])
def test_frames_are_a_second_apart_around_the_event(m, action):
    times = scan.review_times(m)
    assert times == sorted(times) and m["start"] <= times[0] and times[-1] <= m["end"]
    assert len(times) <= scan.SHEET_FRAMES
    assert max(gaps(times, action - 2, action + 2)) <= 1.0
    assert min(gaps(times, m["start"], m["end"])) >= 0.4   # no two frames show the same instant


def test_the_rest_of_the_window_is_still_covered():
    times = scan.review_times({"peak": 98, "start": 78, "end": 108})
    assert max(b - a for a, b in zip([78, *times], [*times, 108])) <= 4


def test_menus_are_skipped_unless_the_window_is_all_menu():
    m = {"peak": 66, "start": 46, "end": 76}
    menu = range(46, 60)
    assert min(scan.review_times(m, menu)) >= 60
    assert scan.review_times(m, range(0, 200))


def test_candidates_draw_a_sheet_named_after_its_frames(tmp_path, monkeypatch):
    video = tmp_path / "rec.mov"
    video.write_bytes(b"x")
    drawn = []
    monkeypatch.setattr(clip_review.projects, "sheets_dir", lambda *a: tmp_path)
    monkeypatch.setattr(clip_review.flags, "load", lambda *a: [])
    monkeypatch.setattr(clip_review.scan, "signals_path", lambda *a: tmp_path / "missing.npz")

    def sheet(video, start, end, dest, n=8, times=None):
        drawn.append(times)
        Image.new("RGB", (8, 8)).save(dest)

    monkeypatch.setattr(clip_review.scan, "contact_sheet", sheet)
    data = {"duration": 200, "dead": [], "moments": [{"peak": 98, "start": 78, "end": 108, "sheet": "old.jpg"}]}
    item, = clip_review.candidates({"work_dir": tmp_path}, video, json.loads(json.dumps(data)))
    assert drawn == [scan.review_times(data["moments"][0])] and item["sheet"] != "old.jpg"
    clip_review.candidates({"work_dir": tmp_path}, video, json.loads(json.dumps(data)))
    assert len(drawn) == 1   # same frames, same sheet
    data["dead"] = list(range(78, 90))
    moved, = clip_review.candidates({"work_dir": tmp_path}, video, data)
    assert len(drawn) == 2 and moved["sheet"] != item["sheet"]
