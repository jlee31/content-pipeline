import json

import pytest

from storypipe.clip_review import grade, save_review


def test_rubric_controls_selection_even_when_the_loudest_clip_loses(tmp_path):
    candidates = [dict(peak=t, start=t-4, end=t+4, score=signal)
                  for t, signal in [(10, 90), (20, 0), (30, 1)]]
    def verdict(t, scores, flag=False):
        return dict(peak=t, reason="Visible gameplay evidence", must_flag=flag, category="NPC", angle="Surprising reaction",
                    editing="Open on the reaction", confidence="High",
                    points=dict(zip(["entertainment", "surprise", "visual", "payoff", "shareability"], scores)))
    rows = [verdict(10, [0]*5), verdict(20, [15, 35, 12, 12, 8]), verdict(30, [2]*5, True)]
    reviewed = grade(candidates, rows)
    path = tmp_path / "scan.json"
    save_review(path, {"moments": candidates, "duration": 100}, reviewed, "test")
    picks = json.loads(path.read_text())["moments"]
    assert [(p["peak"], p["clip_score"]) for p in picks] == [(20, 82), (30, 10)]
    with pytest.raises(ValueError):
        grade(candidates, rows[:-1])
    rows[0]["points"]["surprise"] = 41
    with pytest.raises(ValueError):
        grade(candidates, rows)
