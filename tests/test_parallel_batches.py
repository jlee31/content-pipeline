"""AI batches run several at a time without losing scores, order or usage attribution."""
import json
import re
import subprocess
import threading
import time

import pytest

from storypipe import agent, usage
from storypipe.clip_review import review

POINTS = {"entertainment": 0, "surprise": 0, "visual": 0, "payoff": 0, "shareability": 0}


def setup_review(tmp_path, monkeypatch, batches, parallel):
    video = tmp_path / "rec.mov"
    video.write_bytes(b"x")
    work = tmp_path / "work"
    (work / "scan").mkdir(parents=True)
    items = [{"peak": 10 * i, "start": 10 * i, "end": 10 * i + 5, "sheet": str(tmp_path / f"{i}.jpg")}
             for i in range(1, batches * 4 + 1)]
    monkeypatch.setattr("storypipe.clip_review.flags.load", lambda *a, **k: [])
    monkeypatch.setattr("storypipe.clip_review.candidates", lambda *a, **k: items)
    cfg = {"work_dir": work, "agents": {"automemes": "claude", "parallel": parallel}}
    return cfg, video, items


def answer(cmd):
    """The JSON `claude -p` prints, scoring every peak listed in the prompt."""
    peaks = [int(p) for p in re.findall(r"^(\d+) \S+\.jpg$", cmd[2], re.M)]
    rows = [dict(peak=p, reason="nothing landed", must_flag=False, points=POINTS) for p in peaks]
    reply = {"type": "result", "result": json.dumps(rows), "usage": {"input_tokens": 1, "output_tokens": 1}}
    return peaks, subprocess.CompletedProcess(cmd, 0, json.dumps(reply), "")


def test_review_scores_batches_at_once_and_credits_the_editor(tmp_path, monkeypatch):
    cfg, video, items = setup_review(tmp_path, monkeypatch, batches=4, parallel=4)
    together = threading.Barrier(4, timeout=5)  # breaks unless four calls are open at the same time

    def run(cmd, **kwargs):
        together.wait()
        peaks, reply = answer(cmd)
        time.sleep(0.2 if peaks[0] == 10 else 0)  # the first batch finishes last
        return reply

    monkeypatch.setattr(subprocess, "run", run)
    with usage.attribute_to("automemes-legacy"):
        data = review(cfg, video, {"moments": [], "duration": 1000, "scan_candidates": []})
    assert [m["peak"] for m in data["rubric_reviews"]] == [m["peak"] for m in items]
    rows = [json.loads(x) for x in (cfg["work_dir"] / "agent/usage.jsonl").read_text().splitlines()]
    assert [r["task"] for r in rows] == ["automemes-legacy"] * 4


def test_review_never_runs_more_than_the_limit(tmp_path, monkeypatch):
    cfg, video, _ = setup_review(tmp_path, monkeypatch, batches=5, parallel=2)
    lock, live, most = threading.Lock(), [0], [0]

    def run(cmd, **kwargs):
        with lock:
            live[0] += 1
            most[0] = max(most[0], live[0])
        time.sleep(0.05)
        with lock:
            live[0] -= 1
        return answer(cmd)[1]

    monkeypatch.setattr(subprocess, "run", run)
    review(cfg, video, {"moments": [], "duration": 1000, "scan_candidates": []})
    assert most[0] == 2


def scored(cmd, scores):
    """Reply with scores[peak] for each peak listed, all of it in surprise and payoff."""
    peaks, _ = answer(cmd)
    rows = [dict(peak=p, reason=f"scored {scores[p]}", must_flag=False, category="Crash", angle="a", editing="e",
                 confidence="High", points=dict(POINTS, surprise=min(40, scores[p]), payoff=min(15, max(0, scores[p] - 40))))
            for p in peaks]
    reply = {"type": "result", "result": json.dumps(rows), "usage": {"input_tokens": 1, "output_tokens": 1}}
    return peaks, subprocess.CompletedProcess(cmd, 0, json.dumps(reply), "")


def test_promising_moments_are_scored_twice_and_averaged(tmp_path, monkeypatch):
    cfg, video, _ = setup_review(tmp_path, monkeypatch, batches=2, parallel=1)
    looks = [{10 * i: 5 for i in range(1, 9)} | {30: 51, 50: 36, 60: 34}, {30: 38, 50: 37}]
    asked = []

    def run(cmd, **kwargs):
        asked.append(answer(cmd)[0])
        return scored(cmd, looks[len(asked) > 2])[1]

    monkeypatch.setattr(subprocess, "run", run)
    data = review(cfg, video, {"moments": [], "duration": 1000, "scan_candidates": []})
    assert sorted(asked[2]) == [30, 50] and len(asked) == 3   # 34 is too far off to be worth a second look
    rows = {m["peak"]: m for m in data["rubric_reviews"]}
    assert rows[30]["clip_score"] == 44 and rows[30]["clip_looks"] == [51, 38]
    assert rows[50]["clip_score"] == 36 and rows[60]["clip_score"] == 34
    assert all(sum(m["clip_points"].values()) == m["clip_score"] for m in rows.values())
    assert rows[30]["clip_reason"] == "scored 51" and rows[30]["priority"] == "Low"
    assert data["moments"] == []   # one lucky look at 51 no longer saves it
    assert review(cfg, video, data) == data and len(asked) == 3


def test_openrouter_sees_one_sheet_per_call_even_as_the_backup(tmp_path, monkeypatch):
    cfg, video, items = setup_review(tmp_path, monkeypatch, batches=1, parallel=1)
    cfg["agents"]["openrouter"] = {"model": "text", "vision": "vision"}
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    scores, asked = {10: 5, 20: 55, 30: 7, 40: 8}, []

    def run(cmd, **kwargs):
        backup = "ANTHROPIC_AUTH_TOKEN" in kwargs["env"]
        asked.append((backup, answer(cmd)[0]))
        if not backup:
            return subprocess.CompletedProcess(cmd, 1, "", "You've hit your usage limit")
        peaks, reply = scored(cmd, scores)
        return subprocess.CompletedProcess(cmd, 0, reply.stdout.replace(f'\\"peak\\": {peaks[0]}', '\\"peak\\": \\"0:12\\"'), "")

    monkeypatch.setattr(subprocess, "run", run)
    blank = {"moments": [], "duration": 1000, "scan_candidates": []}
    data = review(cfg, video, blank)
    assert asked[:5] == [(False, [10, 20, 30, 40])] + [(True, [p]) for p in scores]
    assert {m["peak"]: m["clip_score"] for m in data["rubric_reviews"]} == scores   # its "0:12" is still clip 20
    asked.clear()
    review(cfg, video, blank, "openrouter")
    assert [p for _, p in asked] == [[10], [20], [30], [40], [20]]


def test_an_interrupted_second_look_is_picked_up_next_time(tmp_path, monkeypatch):
    cfg, video, _ = setup_review(tmp_path, monkeypatch, batches=1, parallel=1)
    scores, asked = {10 * i: 5 for i in range(1, 9)} | {30: 52}, []

    def run(cmd, **kwargs):
        asked.append(answer(cmd)[0])
        if len(asked) == 2:
            return subprocess.CompletedProcess(cmd, 1, "", "network down")
        return scored(cmd, scores)[1]

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit, match="network down"):
        review(cfg, video, {"moments": [], "duration": 1000, "scan_candidates": []})
    saved = json.loads(next((cfg["work_dir"] / "scan").glob("*.json")).read_text())
    data = review(cfg, video, saved)
    assert asked[2:] == [[30]]
    assert [m["peak"] for m in data["moments"]] == [30] and data["moments"][0]["clip_looks"] == [52, 52]


def test_failed_batch_keeps_scores_from_the_batches_beside_it(tmp_path, monkeypatch):
    cfg, video, _ = setup_review(tmp_path, monkeypatch, batches=6, parallel=2)
    both, started = threading.Barrier(2, timeout=5), []

    def run(cmd, **kwargs):
        peaks, reply = answer(cmd)
        started.append(peaks[0])
        if peaks[0] in (10, 50):
            both.wait()
        if peaks[0] == 10:
            return subprocess.CompletedProcess(cmd, 1, "", "network down")
        time.sleep(0.3)
        return reply

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit, match="network down"):
        review(cfg, video, {"moments": [], "duration": 1000, "scan_candidates": []})
    saved = json.loads(next((cfg["work_dir"] / "scan").glob("*.json")).read_text())
    assert {50, 80} <= {m["peak"] for m in saved["rubric_reviews"]}
    assert len(started) < 6  # batches still waiting are not sent after a failure


def test_finish_memes_edits_batches_at_once_and_retries_in_order(tmp_path, monkeypatch):
    drafts = [tmp_path / f"d{i:02d}.md" for i in range(20)]
    for d in drafts:
        d.write_text("caption:\n---\n")
    monkeypatch.setattr(agent, "unfinished_drafts", lambda *a: drafts)
    monkeypatch.setattr(agent, "effect_library", lambda: ([], []))
    together, seen = threading.Barrier(4, timeout=5), []

    def batch(cfg, paths, *rest):
        if len(seen) < 4:
            seen.append(paths)
            together.wait()
            time.sleep(0.2 if paths[0] == drafts[0] else 0)
            return [p.stem for p in paths[1:]], [paths[0]]
        seen.append(paths)
        return [p.stem for p in paths], []

    monkeypatch.setattr(agent, "_finish_batch", batch)
    out = agent.finish_memes({"work_dir": tmp_path, "agents": {"parallel": 4}})
    assert seen[4] == [drafts[0], drafts[5], drafts[10], drafts[15]]
    assert len(out) == 20 and all("ok" in line for line in out)
