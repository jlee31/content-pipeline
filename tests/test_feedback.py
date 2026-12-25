import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "docs" / "research"))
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


def storydesk_root(tmp_path):
    """A fake project: one draft, one posted meme, a flag, a deleted draft, a K and an X, on one recording."""
    rec = "content/gta/recordings/rec.mov"
    (tmp_path / "content/gta/unsorted").mkdir(parents=True)
    (tmp_path / "output/review").mkdir(parents=True)
    (tmp_path / "work/flags").mkdir(parents=True)
    (tmp_path / "work/rank").mkdir(parents=True)
    (tmp_path / "content/gta/unsorted/a.md").write_text(f"clip: {rec}\nstart: 1:40\nend: 1:52  # payoff\ncaption: me when\n---\n")
    (tmp_path / "content/gta/unsorted/b.md").write_text(f"clip: {rec}\nstart: 300\nend: 310\n---\n")
    (tmp_path / "content/gta/unsorted/other.md").write_text("clip: content/gta/recordings/other.mov\nstart: 5\nend: 9\n---\n")
    (tmp_path / "posted.txt").write_text("b\n")
    (tmp_path / "work/flags/rec.json").write_text('[{"t": 500, "end": null, "note": "ragdoll"}, {"t": 520, "note": "sfx: boom.mp3"}]')
    (tmp_path / "work/rank/events.jsonl").write_text("\n".join([
        f'{{"event":"meme-delete","video":"{rec}","t":700,"end":712,"label":0,"note":"meh","at":"2026-12-01T10:00:00"}}',
        f'{{"event":"meme-delete","video":"{rec}","t":98,"end":112,"label":0,"at":"2026-12-01T10:00:00"}}',  # still a meme (a.md)
        f'{{"event":"label","video":"{rec}","t":900,"label":1,"note":"","at":"2026-12-01T11:00:00"}}',
        f'{{"event":"label","video":"{rec}","t":950,"label":0,"note":"npc talking","at":"2026-12-01T11:00:01"}}',
        "not json",
    ]))
    return tmp_path, rec


def test_implicit_reads_storydesk_state(tmp_path):
    root, rec = storydesk_root(tmp_path)
    got = {round(e["peak"]): (e["label"], e["origin"], e["reason"]) for e in feedback.implicit(rec, root)}
    assert got == {
        110: (1, "auto", "auto: meme draft (me when)"),
        308: (1, "auto", "auto: meme posted"),
        500: (1, "auto", "auto: flag (ragdoll)"),
        710: (0, "auto", "auto: deleted draft (meh)"),
        900: (1, "explicit", "storydesk: keep"),
        950: (0, "explicit", "storydesk: skip (npc talking)"),
    }


def test_harvest_never_overrides_your_labels_and_is_idempotent(tmp_path):
    root, rec = storydesk_root(tmp_path)
    store = tmp_path / "labels.json"
    mine = moment(1, 500, {"crash": 0.1}, [1, 0])
    feedback.add_labels({1: "- actually boring"}, [mine], video=rec, source="cl", emb_model="m", path=store)
    describe = lambda peak: ({"crash": 0.5}, unit([0, 1]))
    added = feedback.harvest(rec, describe=describe, lo=0, hi=800, source="cl", emb_model="m", root=root, path=store)
    assert sorted(round(l["peak"]) for l in added) == [110, 308, 710]  # 500 is yours; 900/950 are outside lo..hi
    labels = feedback.load(store)
    assert feedback.labeled(labels, rec, 500)["label"] == 0
    assert feedback.harvest(rec, describe=describe, lo=0, hi=800, source="cl", emb_model="m", root=root, path=store) == []
    # a K pressed later in Storydesk is explicit too, and newer: it wins over the notebook label
    with open(root / "work/rank/events.jsonl", "a") as f:
        f.write(f'\n{{"event":"label","video":"{rec}","t":501,"label":1,"note":"","at":"2999-01-01T00:00:00"}}')
    feedback.harvest(rec, describe=describe, lo=0, hi=800, source="cl", emb_model="m", root=root, path=store)
    assert feedback.labeled(feedback.load(store), rec, 500)["label"] == 1
