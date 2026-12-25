import numpy as np

from docs.research.rank_feedback import learn_adjustments, read_labels, save_vote, visual_scores


def test_votes_persist_and_change_new_moment_scores(tmp_path):
    path = tmp_path / "rank" / "labels.json"
    weights = {"crash": 1, "reaction": 3}
    frames = np.eye(2)
    assert not learn_adjustments([], weights).any()
    for index in range(20):
        keep = index % 2 == 0
        save_vote(path, f"recording-{index // 10}", index % 10, keep, "",
                  {"crash": keep, "reaction": not keep}, "clip", frames[int(not keep)])
    rows = read_labels(path)
    assert len(rows) == 20
    assert not visual_scores(rows[:4], "clip", frames).any()
    np.testing.assert_allclose(visual_scores(rows[:5], "clip", frames), [3, -3])
    assert not visual_scores(rows, "other-model", frames).any()
    assert not learn_adjustments(rows[:19], weights).any()
    assert not learn_adjustments(rows[::2] * 2, weights).any()
    crash, reaction = learn_adjustments(rows, weights)
    assert crash > 0 > reaction
    assert 1 + crash + 3 > 3 + reaction - 3
    save_vote(path, "recording-0", 0, False, "NPC dialogue",
              {"reaction": 1}, "clip", frames[1])
    revised = read_labels(path)
    assert len(revised) == 20
    assert revised[-1]["reason"] == "NPC dialogue" and not revised[-1]["keep"]
