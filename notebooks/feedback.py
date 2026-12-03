"""Learning from your keep/skip labels, shared by the ranker notebooks.

Labels live in work/rank/labels.json and build up across recordings and notebooks. Each one keeps the moment's
rule features (what the notebook's detectors measured) and a CLIP embedding (what it looked like), so:

- a logistic regression on the features learns which rules actually predict a keep (per notebook, since the
  two notebooks measure rules differently), and
- new moments that look like a labeled one get pushed up (kept) or down (skipped), even when no rule names what
  was good or wrong about it. Embeddings are comparable across notebooks (same CLIP model, same preprocessing).

A moment is a dict with rank, peak, start, end (seconds), features ({rule: value}) and emb (unit vector).
"""
import json
import os
import re
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("RANK_LABELS") or ROOT / "work" / "rank" / "labels.json")
SAME = 2.0          # labels within this many seconds of each other on one video are the same moment
SIM_FLOOR = 0.92    # CLIP cosine above which two moments "look alike" (random pairs of one recording: median 0.88)
SIM_FULL = 0.98     # ...and at which they count fully (the same moment 3s later is ~0.98)
MIN_LABELS, MIN_EACH = 6, 2


def load(path=STORE):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save(labels, path=STORE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(labels, indent=1))


def parse(value):
    """'+' / '- reason' / 'keep ...' / 'skip ...' / True / False -> (1 or 0, reason)."""
    if isinstance(value, bool):
        return int(value), ""
    s = str(value).strip()
    m = re.match(r"^(\+|-|keep|skip|yes|no|y|n)\b\s*(.*)$", s, re.I) or re.match(r"^([+-])\s*(.*)$", s)
    if not m:
        raise ValueError(f"label {value!r}: start with + (keep) or - (skip)")
    return int(m.group(1).lower() in ("+", "keep", "yes", "y")), m.group(2).strip()


def seconds(key):
    """'2:17:21' / '17:21' / 1034.5 -> seconds."""
    if isinstance(key, (int, float)):
        return float(key)
    parts = [float(p) for p in str(key).split(":")]
    return sum(p * 60 ** i for i, p in enumerate(reversed(parts)))


def find(moments, key):
    """An int is a rank; anything else is a peak time (nearest peak within 2s)."""
    if isinstance(key, int) and not isinstance(key, bool):
        hit = [m for m in moments if m["rank"] == key]
        if not hit:
            raise KeyError(f"no moment ranked #{key}")
        return hit[0]
    t = seconds(key)
    best = min(moments, key=lambda m: abs(m["peak"] - t))
    if abs(best["peak"] - t) > SAME:
        raise KeyError(f"no moment peaks near {key}")
    return best


def vkey(video):
    """A video as stored in labels: relative to the repo when it's inside it, else as given."""
    p = Path(video)
    try:
        return (ROOT / p if not p.is_absolute() else p).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(video)


def now():
    return datetime.now().isoformat(timespec="seconds")


def record(labels, *, video, moment, label, reason, source, emb_model, origin="explicit", at=None):
    """Add or replace (same video, peak within SAME seconds) one label. origin: "explicit" (you said so: the
    notebook or K / X in Storydesk) or "auto" (inferred from memes, flags and deleted drafts)."""
    entry = {"video": vkey(video), "peak": float(moment["peak"]), "start": float(moment["start"]),
             "end": float(moment["end"]), "label": int(label), "reason": reason, "source": source,
             "features": {k: round(float(v), 4) for k, v in moment["features"].items()},
             "emb": [round(float(x), 5) for x in moment["emb"]], "emb_model": emb_model,
             "origin": origin, "at": at or now()}
    labels[:] = [l for l in labels if not (l["video"] == entry["video"] and abs(l["peak"] - entry["peak"]) <= SAME)]
    labels.append(entry)
    return entry


def add_labels(feedback, moments, *, video=None, source, emb_model, path=STORE):
    """Save a {rank or peak time: '+'/'- reason'} dict. Returns the saved entries. A moment's own m['video']
    wins over `video` (for notebooks that rank several files at once)."""
    labels = load(path)
    saved = []
    for key, value in feedback.items():
        label, reason = parse(value)
        m = find(moments, key)
        saved.append(record(labels, video=m.get("video", video), moment=m, label=label, reason=reason,
                            source=source, emb_model=emb_model))
    if saved:
        save(labels, path)
    return saved


def labeled(labels, video, peak):
    video = vkey(video)
    for l in labels:
        if l["video"] == video and abs(l["peak"] - peak) <= SAME:
            return l
    return None


class Learner:
    """L2 logistic regression: P(keep) from the rule features. `ok` is False until there's enough data."""

    def __init__(self, names, l2=1.0):
        self.names, self.l2, self.ok, self.w, self.b, self.n = list(names), l2, False, None, 0.0, (0, 0)

    def matrix(self, feats):
        return np.array([[float(f.get(k, 0.0)) for k in self.names] for f in feats], np.float64)

    def fit(self, labels, source):
        rows = [l for l in labels if l.get("source") == source]
        y = np.array([l["label"] for l in rows], np.float64)
        self.n = (int(y.sum()), int(len(y) - y.sum()))
        if len(y) < MIN_LABELS or min(self.n) < MIN_EACH or not self.names:
            return self
        X = self.matrix([l["features"] for l in rows])
        w, b = np.zeros(X.shape[1]), 0.0
        for _ in range(50):  # Newton steps; converges in a handful
            p = 1 / (1 + np.exp(-(X @ w + b)))
            g_w = X.T @ (p - y) + self.l2 * w
            g_b = (p - y).sum()
            s = p * (1 - p)
            H = np.zeros((len(w) + 1, len(w) + 1))
            H[:-1, :-1] = X.T @ (X * s[:, None]) + self.l2 * np.eye(len(w))
            H[:-1, -1] = H[-1, :-1] = X.T @ s
            H[-1, -1] = s.sum() + 1e-6
            step = np.linalg.solve(H, np.append(g_w, g_b))
            w, b = w - step[:-1], b - step[-1]
            if np.abs(step).max() < 1e-6:
                break
        self.w, self.b, self.ok = w, b, True
        return self

    def proba(self, feats):
        if not self.ok:
            return np.full(len(feats), 0.5)
        return 1 / (1 + np.exp(-(self.matrix(feats) @ self.w + self.b)))

    def table(self):
        """Learned log-odds per rule (>0: this rule shows up in clips you keep)."""
        if not self.ok:
            return {}
        return dict(sorted(((k, round(float(v), 2)) for k, v in zip(self.names, self.w)), key=lambda kv: -kv[1]))


def similarity(emb, labels, *, emb_model, exclude=None):
    """(score in [-1, 1], nearest label) for one moment: +1 = looks just like a kept clip, -1 = a skipped one."""
    pool = [l for l in labels if l.get("emb_model") == emb_model
            and not (exclude and l["video"] == vkey(exclude[0]) and abs(l["peak"] - exclude[1]) <= SAME)]
    if not pool:
        return 0.0, None
    E = np.array([l["emb"] for l in pool], np.float32)
    cos = E @ np.asarray(emb, np.float32)
    strength = np.clip((cos - SIM_FLOOR) / (SIM_FULL - SIM_FLOOR), 0, 1)
    keep = np.array([l["label"] == 1 for l in pool])
    pos = strength[keep].max() if keep.any() else 0.0
    neg = strength[~keep].max() if (~keep).any() else 0.0
    i = int(np.argmax(strength))
    return float(pos - neg), (pool[i] if strength[i] > 0 else None)


def rerank(moments, *, video=None, source, emb_model, learn_weight, similar_weight, top=None, path=STORE):
    """Final score = rule score + learned (±learn_weight) + looks-like (±similar_weight). Sorts and re-ranks
    `moments` in place (their rule score stays in m['rule_score']) and returns (moments[:top], learner)."""
    labels = load(path)
    names = sorted({k for m in moments for k in m["features"]})
    learner = Learner(names).fit(labels, source)
    probs = learner.proba([m["features"] for m in moments])
    for m, p in zip(moments, probs):
        vid = m.get("video", video)
        m.setdefault("rule_score", m["score"])
        m["learned"] = round(float(learn_weight * (2 * p - 1)), 2) if learner.ok else 0.0
        sim, near = similarity(m["emb"], labels, emb_model=emb_model, exclude=(vid, m["peak"]))
        m["similar"] = round(similar_weight * sim, 2)
        m["similar_to"] = (("kept" if near["label"] else "skipped") + (f": {near['reason']}" if near["reason"] else "")
                           if near else "")
        own = labeled(labels, vid, m["peak"])
        m["label"] = None if own is None else ("+" if own["label"] else "-") + (f" {own['reason']}" if own["reason"] else "")
        m["score"] = round(m["rule_score"] + m["learned"] + m["similar"], 2)
    moments.sort(key=lambda m: -m["score"])
    for i, m in enumerate(moments, 1):
        m["rank"] = i
    return moments[:top] if top else moments, learner


# --- labels you never typed: what you already did in Storydesk ------------------------------------------------
EVENTS = ROOT / "work" / "rank" / "events.jsonl"   # written by Storydesk (desk/rank.go): K / X, deleted drafts
PAYOFF_BEFORE_END = 2.0  # a meme / range ends ~1.5s after its payoff (AGENTS.md), so the payoff is near the end


def _mtime(p):
    return datetime.fromtimestamp(Path(p).stat().st_mtime).isoformat(timespec="seconds")


def _clock(s):
    return sum(float(x) * 60 ** i for i, x in enumerate(reversed(str(s).strip().split(":"))))


def _meme_fields(text):
    head = re.split(r"(?m)^---\s*$", text, maxsplit=1)[0]
    out = {}
    for line in head.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip().lower()] = v.split("  #")[0].strip()
    return out


def _payoff(start, end):
    return max(start, end - PAYOFF_BEFORE_END) if end and end > start else start


def implicit(video, root=ROOT, events=None):
    """Keep/skip events for one recording from Storydesk's state, oldest first:
    meme drafts / rendered / posted memes and hand flags = keep (auto); a deleted draft = skip (auto);
    K / X in the clips player = keep / skip (explicit). A deleted draft whose moment is still a meme or flag
    is ignored (you kept it after all)."""
    root, video = Path(root), vkey(video)
    events = Path(events) if events else root / "work" / "rank" / "events.jsonl"
    posted = set((root / "posted.txt").read_text().split()) if (root / "posted.txt").exists() else set()
    out = []
    for md in sorted((root / "content" / "gta" / "memes").glob("*.md")):
        f = _meme_fields(md.read_text(errors="ignore"))
        if not f.get("clip") or vkey(f["clip"]) != video or not f.get("start"):
            continue
        start = _clock(f["start"])
        end = _clock(f["end"]) if f.get("end") else start + 15
        state = "posted" if md.stem in posted else \
            "rendered" if (root / "output" / "review" / f"{md.stem}.mp4").exists() else "draft"
        out.append({"peak": _payoff(start, end), "start": start, "end": end, "label": 1, "origin": "auto",
                    "reason": f"auto: meme {state}" + (f" ({f['caption']})" if f.get("caption") else ""),
                    "at": _mtime(md)})
    flags = root / "work" / "flags" / f"{Path(video).stem}.json"
    if flags.exists():
        try:
            for fl in json.loads(flags.read_text()):
                t, end = float(fl["t"]), fl.get("end")
                note = str(fl.get("note") or "").strip()
                if note.lower().startswith("sfx:"):
                    continue  # a sound cue, not a verdict on the moment
                out.append({"peak": _payoff(t, float(end)) if end else t, "start": t - 8 if not end else t,
                            "end": float(end) if end else t + 4, "label": 1, "origin": "auto",
                            "reason": "auto: flag" + (f" ({note})" if note else ""), "at": _mtime(flags)})
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            pass
    keeps = [e["peak"] for e in out]
    if events.exists():
        for line in events.read_text().splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if vkey(ev.get("video", "")) != video:
                continue
            t, end = float(ev["t"]), ev.get("end")
            note = str(ev.get("note") or "").strip()
            if ev.get("event") == "label":
                out.append({"peak": t, "start": t - 8, "end": t + 4, "label": int(ev["label"]), "origin": "explicit",
                            "reason": ("storydesk: keep" if ev["label"] else "storydesk: skip") + (f" ({note})" if note else ""),
                            "at": ev.get("at", "")})
            elif ev.get("event") == "meme-delete":
                peak = _payoff(t, float(end)) if end else t + 8
                if any(abs(k - peak) <= SAME for k in keeps):
                    continue
                out.append({"peak": peak, "start": t, "end": float(end) if end else t + 15, "label": 0,
                            "origin": "auto", "reason": "auto: deleted draft" + (f" ({note})" if note else ""),
                            "at": ev.get("at", "")})
    return sorted(out, key=lambda e: e["at"])


def harvest(video, *, describe, lo, hi, source, emb_model, root=ROOT, path=STORE, events=None):
    """Turn implicit() events with lo <= peak < hi into labels. describe(peak) -> (features, emb) for that moment,
    from the notebook's own signals. Never lets an auto label replace one you set yourself; otherwise the newer
    event wins. Returns the labels it added or changed."""
    labels = load(path)
    changed = []
    for ev in implicit(video, root, events):
        if not lo <= ev["peak"] < hi:
            continue
        old = labeled(labels, video, ev["peak"])
        if old and ((old.get("origin", "explicit") == "explicit" and ev["origin"] == "auto") or old.get("at", "") >= ev["at"]):
            continue
        features, emb = describe(ev["peak"])
        moment = {"peak": ev["peak"], "start": ev["start"], "end": ev["end"], "features": features, "emb": emb}
        changed.append(record(labels, video=video, moment=moment, label=ev["label"], reason=ev["reason"],
                              source=source, emb_model=emb_model, origin=ev["origin"], at=ev["at"]))
    if changed:
        save(labels, path)
    return changed


_CLIP = {}
CLIP_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
CLIP_STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)


def embed_frames(frames, model_name="openai/clip-vit-base-patch32"):
    """One unit vector for a moment from its RGB frames (320x180 uint8 arrays, 1 per second), preprocessed exactly
    like clip_ranker_cl.ipynb (squash to the model's square input) so embeddings from both notebooks compare."""
    import cv2
    import torch
    from transformers import CLIPModel
    if model_name not in _CLIP:
        device = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
        _CLIP[model_name] = (CLIPModel.from_pretrained(model_name).to(device).eval(), device)
    model, device = _CLIP[model_name]
    size = model.config.vision_config.image_size
    x = np.stack([cv2.resize(np.ascontiguousarray(f), (size, size), interpolation=cv2.INTER_AREA) for f in frames])
    x = ((x.astype(np.float32) / 255 - CLIP_MEAN) / CLIP_STD).transpose(0, 3, 1, 2)
    with torch.no_grad():
        e = model.get_image_features(pixel_values=torch.from_numpy(x).to(device))
    e = e if torch.is_tensor(e) else e.pooler_output
    e = torch.nn.functional.normalize(e, dim=-1).float().cpu().numpy().mean(axis=0)
    return e / (np.linalg.norm(e) + 1e-9)
