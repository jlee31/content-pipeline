import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "notebooks"))
import feedback  # noqa: E402


def unit(v):
    v = np.asarray(v, np.float32)
    return v / np.linalg.norm(v)


def moment(rank, peak, feats, emb):
    return {"rank": rank, "peak": peak, "start": peak - 8, "end": peak + 4, "score": 1.0,
            "features": feats, "emb": unit(emb)}


def test_parse():
    assert feedback.parse("+") == (1, "")
    assert feedback.parse("- npc dialogue") == (0, "npc dialogue")
    assert feedback.parse("keep great crash") == (1, "great crash")
    assert feedback.parse(False) == (0, "")
    with pytest.raises(ValueError):
        feedback.parse("maybe")


def test_find_by_rank_and_time():
    ms = [moment(1, 100, {}, [1, 0]), moment(2, 8241, {}, [0, 1])]
    assert feedback.find(ms, 2)["peak"] == 8241
    assert feedback.find(ms, "2:17:22")["peak"] == 8241
    with pytest.raises(KeyError):
        feedback.find(ms, "1:00:00")


def test_relabel_replaces(tmp_path):
    store = tmp_path / "labels.json"
    ms = [moment(1, 100, {"crash": 1.0}, [1, 0])]
    feedback.add_labels({1: "+"}, ms, video="v.mov", source="cl", emb_model="m", path=store)
    feedback.add_labels({"1:41": "- actually boring"}, ms, video="v.mov", source="cl", emb_model="m", path=store)
    labels = feedback.load(store)
    assert len(labels) == 1 and labels[0]["label"] == 0 and labels[0]["reason"] == "actually boring"


def test_learner_learns_which_rule_matters():
    rng = np.random.default_rng(0)
    labels = []
    for _ in range(40):
        crash, reaction = rng.random(), rng.random()
        labels.append({"source": "cl", "label": int(crash > 0.5), "features": {"crash": crash, "reaction": reaction}})
    learner = feedback.Learner(["crash", "reaction"]).fit(labels, "cl")
    assert learner.ok
    t = learner.table()
    assert t["crash"] > 2 and abs(t["reaction"]) < t["crash"] / 2
    assert learner.proba([{"crash": 0.9, "reaction": 0}])[0] > 0.7


def test_learner_waits_for_enough_labels():
    labels = [{"source": "cl", "label": 1, "features": {"a": 1}}] * 10  # no skips yet
    assert not feedback.Learner(["a"]).fit(labels, "cl").ok


def test_rerank_pushes_lookalikes_of_skips_down(tmp_path):
    store = tmp_path / "labels.json"
    menu, crash = unit([1, 0, 0]), unit([0, 1, 0])
    past = [moment(1, 50, {"crash": 0.5}, menu), moment(2, 90, {"crash": 0.5}, crash)]
    feedback.add_labels({1: "- menu", 2: "+"}, past, video="old.mov", source="cl", emb_model="m", path=store)
    new = [moment(1, 10, {"crash": 0.5}, menu + 0.01), moment(2, 30, {"crash": 0.5}, crash + 0.01)]
    new[0]["score"] = 5.0  # rules liked the menu-looking one more
    top, _ = feedback.rerank(new, video="new.mov", source="cl", emb_model="m",
                             learn_weight=4, similar_weight=4, path=store)
    assert top[0]["peak"] == 30 and top[1]["similar"] < 0 and top[1]["similar_to"] == "skipped: menu"
