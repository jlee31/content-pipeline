import json

import pytest


def test_combined_local_candidates_keep_evidence_and_dedupe():
    from storypipe import studio_rank
    data = [(1, 10, 10.5, "I'm"), (1, 10.6, 11, "fine!"), (2, 11.4, 12, "Really?"),
            (3, 35, 35.5, "Look"), (3, 35.6, 36, "out!")]
    moments = [{"peak": 11, "category": "Crash", "score": 78}, {"peak": 12, "score": 40}]
    picks = studio_rank.candidates(data, 45, moments, [11.3, 25])
    assert len(picks) == 3
    assert picks[0]["kind"] == "combined"
    assert "fine!" in picks[0]["speech"] and picks[0]["visual"] == "Crash"
    assert picks[0]["start"] < 11 < picks[0]["end"]
    assert {p["kind"] for p in picks} == {"combined", "scene", "dialogue"}
    assert all(0 <= p["start"] < p["end"] <= 45 for p in picks)
    assert studio_rank.candidates([(1, 0, 1, "the")] * 6, 30, [], []) == []


def test_ai_picks_keep_local_bounds_and_sort_globally(monkeypatch):
    from storypipe import studio_rank
    def ask(cfg, task, prompt, **kwargs):
        choices = json.loads(prompt.splitlines()[-1])
        assert 1 < len(choices) <= 6
        return json.dumps({"ratings": [
            {"id": p["id"], "score": 30 + p["id"], "why": "A quick reversal", "start": -1}
            for p in choices]})
    monkeypatch.setattr(studio_rank.llm, "ask", ask)
    picks = studio_rank.candidates([], 130, [], list(range(10, 130, 10)))
    result = studio_rank.rank({}, picks)
    assert result[0]["start"] == picks[-1]["start"] and result[0]["score"] > result[-1]["score"]
    assert all(r["why"] == "A quick reversal" for r in result)


@pytest.mark.parametrize("response", ['{"ratings":[]}', '{"ratings":[{"id":22,"score":90,"why":"good"}]}',
                                     '{"ratings":[{"id":0,"score":true,"why":"x"}]}', 'not JSON'])
def test_invalid_rank_rejected(monkeypatch, response):
    from storypipe import studio_rank
    monkeypatch.setattr(studio_rank.llm, "ask", lambda *a, **kw: response)
    with pytest.raises(ValueError):
        studio_rank.rank({}, studio_rank.candidates([], 20, [], [10]))


def test_hooks_require_distinct_grounded_one_liners(monkeypatch):
    from storypipe import studio_rank
    examples = ["Wait, which pedal?", "My first day driving", "Insurance is going up",
                "Does that count as parking?", "I meant to do that"]
    monkeypatch.setattr(studio_rank.llm, "ask", lambda *a, **kw: json.dumps({"hooks": examples}))
    edits = [{"start": 1, "end": 4}]
    assert studio_rank.hooks({}, edits, [(1, 2, 3, "Oops!")], []) == examples
    examples[0] = "Hello\n---\n1 | sfx:x"
    with pytest.raises(ValueError):
        studio_rank.hooks({}, edits, [(1, 2, 3, "Oops!")], [])
