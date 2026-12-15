"""Local usage ledger for model calls."""
import json
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone


_task = ContextVar("usage_task", default=None)


@contextmanager
def attribute_to(task):
    """Include shared rubric and flag review calls in this editor's total."""
    token = _task.set(task)
    try:
        yield
    finally:
        _task.reset(token)


def record(cfg, task, provider, model, tokens, seconds):
    path = cfg["work_dir"] / "agent/usage.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = dict(at=datetime.now(timezone.utc).isoformat(), task=_task.get() or task, provider=provider,
               model=model, seconds=round(seconds, 3))
    for key in ("input", "cached", "output", "cost_usd"):
        row[key] = (tokens or {}).get(key)
    with path.open("a") as f:
        f.write(json.dumps(row) + "\n")


def summary(cfg, days=7):
    path = cfg["work_dir"] / "agent/usage.jsonl"
    totals = {}
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    if path.exists():
        with path.open() as f:
            for line in f:
                row = json.loads(line)
                if datetime.fromisoformat(row["at"]) < cutoff:
                    continue
                task = row["task"]
                total = totals.setdefault(task, dict(task=task, calls=0, input=0, cached=0, output=0, cost_usd=0))
                total["calls"] += 1
                for key in ("input", "cached", "output", "cost_usd"):
                    total[key] += row.get(key) or 0
    return [totals[t] for t in sorted(totals)]
