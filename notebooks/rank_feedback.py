"""Persistent labels and preference scoring for the v2 clip notebook."""
import fcntl
import json
import os
from tempfile import NamedTemporaryFile

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit


def read_labels(path):
    return json.loads(path.read_text()) if path.exists() else []


def save_vote(path, recording, peak, keep, reason, signals, model, embedding):
    row = dict(recording=recording, peak=int(peak), keep=keep, reason=reason,
               signals={k: float(v) for k, v in signals.items()},
               model=model, embedding=embedding.tolist())
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = [r for r in read_labels(path)
                if (r["recording"], r["peak"]) != (recording, peak)]
        with NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
            json.dump(rows + [row], tmp, allow_nan=False)
        os.replace(tmp.name, path)


def learn_adjustments(labels, weights):
    """Blend fitted logistic coefficients with authored weights on varying rules."""
    names = list(weights)
    delta = np.zeros(len(names))
    y = np.array([r["keep"] for r in labels], dtype=float)
    if len(y) < 20 or len(np.unique(y)) < 2:
        return delta
    shared = [i for i, name in enumerate(names)
              if all(name in row["signals"] for row in labels)]
    x = np.array([[r["signals"][names[i]] for i in shared] for r in labels])
    active = np.ptp(x, axis=0) > 1e-6
    indices = np.asarray(shared, dtype=int)[active]
    if not len(indices):
        return delta
    x = x[:, active]

    def loss(params):
        coef = params[:-1]
        logits = x @ coef + params[-1]
        residual = expit(logits) - y
        value = np.sum(np.logaddexp(0, logits) - y * logits) + 0.5 * coef @ coef
        return value, np.r_[x.T @ residual + coef, residual.sum()]

    result = minimize(loss, np.zeros(len(indices) + 1), jac=True, method="L-BFGS-B")
    if not result.success:
        raise RuntimeError(result.message)
    prior = np.array(list(weights.values()))
    delta[indices] = 0.5 * (result.x[:-1] - prior[indices])
    return delta


def visual_scores(labels, model, embeddings):
    """Score closest kept and rejected frames from the same CLIP model."""
    rows = [r for r in labels if r["model"] == model
            and len(r["embedding"]) == embeddings.shape[1]]
    score = np.zeros(len(embeddings))
    if len(rows) < 5:
        return score
    for keep, sign in [(True, 1), (False, -1)]:
        examples = np.array([r["embedding"] for r in rows if r["keep"] == keep],
                            dtype=np.float32)
        nearest = np.zeros(len(embeddings))
        for start in range(0, len(examples), 64):
            similarity = embeddings @ examples[start:start + 64].T
            nearest = np.maximum(nearest, similarity.max(axis=1))
        score += sign * 3 * np.clip((nearest - 0.75) / 0.25, 0, 1)
    return score
