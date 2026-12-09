"""AI Tag Studio phase 3: a small learned model per tag, trained on people's tag decisions.

Pure NumPy over plain inputs, so it can be tested with synthetic embeddings. app.py gathers the
labels, embeddings and prompt scores, calls retrain(), and stores the models. The rules are in
_bmad-output/specs/spec-ai-tag-studio/learning-model.md.
"""

import hashlib

import numpy as np

SCORE_MAX = 1.5

# Bulk decisions (Review Studio batch actions) count as weaker evidence than one-by-one edits.
BULK_WEIGHT_DEFAULT = 0.6
BULK_WEIGHT_MIN = 0.5
BULK_WEIGHT_MAX = 0.67

# A tag gets a learned vote only with this much evidence from people (learning-model.md).
MIN_POSITIVE = 20
MIN_NEGATIVE = 20
MIN_HELD_OUT = 5
HELD_OUT_BUCKETS = 5          # 1 in 5 labels is held out: 20 %

SHARE_CAP = 0.8               # the prompt score always keeps at least 20 %
FULL_GAIN = 0.25              # agreement gain that earns the full share
SHARE_STEPS = (1.0, 0.75, 0.5, 0.25)
L2 = 1.0
NEWTON_STEPS = 25

# label source -> (target, single or bulk). ai_inferred is the AI's own decision and is never used.
LABEL_TARGETS = {
    "user_added": (1, "single"),
    "user_confirmed": (1, "single"),
    "user_corrected": (0, "single"),
    "bulk_added": (1, "bulk"),
    "bulk_confirmed": (1, "bulk"),
    "bulk_corrected": (0, "bulk"),
}

STATUS_TEXT = {
    "active": "Learning is part of this tag's score.",
    "no_gain": "The learned model doesn't beat the prompts yet, so its share is 0.",
    "needs_evidence": "Not enough decisions from people yet.",
    "too_few_held_out": "Too few held-out decisions to check the model, so its share is 0.",
}


def clean_bulk_weight(value):
    value = float(value)
    if not (BULK_WEIGHT_MIN <= value <= BULK_WEIGHT_MAX):
        raise ValueError(f"bulk_weight must be between {BULK_WEIGHT_MIN} and {BULK_WEIGHT_MAX}")
    return round(value, 3)


def is_held_out(path, tag):
    """Fixed split: the same label is held out on every run, whatever the library order."""
    digest = hashlib.sha256(f"{tag}\0{path}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % HELD_OUT_BUCKETS == 0


def label_samples(tag, labels, bulk_weight):
    """[(path, target, weight, kind)] for a tag from {path: {tag: label_source}}; people only."""
    out = []
    for path in sorted(labels):
        source = (labels.get(path) or {}).get(tag)
        if source not in LABEL_TARGETS:
            continue
        target, kind = LABEL_TARGETS[source]
        out.append((path, target, 1.0 if kind == "single" else float(bulk_weight), kind))
    return out


def evidence_counts(samples):
    counts = {"positive": 0, "negative": 0, "single_positive": 0, "single_negative": 0,
              "bulk_positive": 0, "bulk_negative": 0, "positive_weight": 0.0, "negative_weight": 0.0}
    for _, target, weight, kind in samples:
        side = "positive" if target else "negative"
        counts[side] += 1
        counts[f"{kind}_{side}"] += 1
        counts[f"{side}_weight"] += weight
    counts["positive_weight"] = round(counts["positive_weight"], 3)
    counts["negative_weight"] = round(counts["negative_weight"], 3)
    return counts


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -40.0, 40.0)))


def fit_logistic(X, y, w, l2=L2, steps=NEWTON_STEPS):
    """Weighted L2 logistic regression by Newton's method. Returns (coef, intercept).

    The intercept isn't penalised. Deterministic: no random start."""
    X = np.asarray(X, dtype="float64")
    y = np.asarray(y, dtype="float64")
    w = np.asarray(w, dtype="float64")
    n, d = X.shape
    A = np.hstack([X, np.ones((n, 1))])
    beta = np.zeros(d + 1)
    penalty = np.full(d + 1, float(l2))
    penalty[-1] = 0.0
    for _ in range(steps):
        p = _sigmoid(A @ beta)
        grad = A.T @ (w * (p - y)) + penalty * beta
        H = (A * (w * p * (1.0 - p))[:, None]).T @ A + np.diag(penalty) + 1e-9 * np.eye(d + 1)
        step = np.linalg.solve(H, grad)
        beta -= step
        if float(np.max(np.abs(step))) < 1e-8:
            break
    return beta[:-1], float(beta[-1])


def _standardizer(X):
    mean = X.mean(axis=0)
    scale = X.std(axis=0)
    scale = np.where(scale < 1e-6, 1.0, scale)
    return mean, scale


def probability(model, vec):
    """The model's probability that a video with this embedding carries the tag."""
    x = (np.asarray(vec, dtype="float64") - np.asarray(model["mean"])) / np.asarray(model["scale"])
    return float(_sigmoid(float(x @ np.asarray(model["coef"])) + float(model["intercept"])))


def learned_score(model, vec):
    """The probability on the score scale: p = 0.5 sits exactly on the tag's threshold."""
    return min(2.0 * float(model["threshold"]) * probability(model, vec), SCORE_MAX)


def choose_share(prompt_agreement, learned_agreement, blended_agreement_at):
    """The learned share: grows with the held-out gain over prompts, capped, 0 without a gain.

    blended_agreement_at(share) -> agreement of the blend at that share. The share is stepped down
    until the blend beats the prompts, else 0."""
    gain = learned_agreement - prompt_agreement
    if gain <= 0:
        return 0.0, prompt_agreement
    top = min(SHARE_CAP, SHARE_CAP * gain / FULL_GAIN)
    for step in SHARE_STEPS:
        share = round(top * step, 4)
        blended = blended_agreement_at(share)
        if blended > prompt_agreement:
            return share, blended
    return 0.0, prompt_agreement


def train_tag(tag, *, labels, embeddings, prompt_scores, threshold, bulk_weight, version, trained_at):
    """One tag's model and the stats the studio shows (CAP-5, CAP-6).

    labels: {path: {tag: label_source}}. embeddings: {path: vector}. prompt_scores: {path: score}
    for the prompt-only score of each video (raw entry or stored score). threshold: the tag's
    threshold now; the learned score is scaled to it.
    """
    samples = label_samples(tag, labels, bulk_weight)
    counts = evidence_counts(samples)
    model = {
        "tag": tag, "version": int(version), "trained_at": trained_at, "threshold": float(threshold),
        "bulk_weight": float(bulk_weight), "evidence": counts, "share": 0.0,
        "min_positive": MIN_POSITIVE, "min_negative": MIN_NEGATIVE,
        "held_out": 0, "trained_on": 0, "without_embedding": 0,
        "agreement": {"prompt": None, "learned": None, "blended": None},
    }
    usable = []
    for path, target, weight, kind in samples:
        vec = embeddings.get(path)
        if vec is None or len(vec) == 0:
            model["without_embedding"] += 1
            continue
        usable.append((path, target, weight, np.asarray(vec, dtype="float64")))
    positives = sum(1 for _, t, _, _ in usable if t)
    negatives = len(usable) - positives
    if positives < MIN_POSITIVE or negatives < MIN_NEGATIVE:
        model["status"] = "needs_evidence"
        model["needs"] = {"positive": max(0, MIN_POSITIVE - positives), "negative": max(0, MIN_NEGATIVE - negatives)}
        return model
    dims = {len(v) for _, _, _, v in usable}
    if len(dims) != 1:
        usable = [u for u in usable if len(u[3]) == max(dims)]
    train = [u for u in usable if not is_held_out(u[0], tag)]
    held = [u for u in usable if is_held_out(u[0], tag)]
    X = np.vstack([u[3] for u in train])
    mean, scale = _standardizer(X)
    coef, intercept = fit_logistic((X - mean) / scale, [u[1] for u in train], [u[2] for u in train])
    model.update({"mean": mean.tolist(), "scale": scale.tolist(), "coef": coef.tolist(),
                  "intercept": intercept, "trained_on": len(train)})
    # Held-out comparison: only videos that also have a prompt-only score.
    rows = [(u[1], prompt_scores.get(u[0]), learned_score(model, u[3])) for u in held]
    rows = [(t, float(ps), ls) for t, ps, ls in rows if ps is not None]
    model["held_out"] = len(rows)
    if len(rows) < MIN_HELD_OUT:
        model["status"] = "too_few_held_out"
        return model
    T = float(threshold)

    def agreement(scores):
        return sum(1 for (t, _, _), s in zip(rows, scores) if (s >= T) == bool(t)) / len(rows)

    prompt_agree = agreement([ps for _, ps, _ in rows])
    learned_agree = agreement([ls for _, _, ls in rows])

    def blended_at(share):
        return agreement([min(max((1 - share) * ps + share * ls, 0.0), SCORE_MAX) for _, ps, ls in rows])

    share, blended = choose_share(prompt_agree, learned_agree, blended_at)
    model["share"] = share
    model["agreement"] = {"prompt": round(prompt_agree, 4), "learned": round(learned_agree, 4),
                          "blended": round(blended, 4)}
    model["status"] = "active" if share > 0 else "no_gain"
    return model


def retrain(tags_to_train, *, labels, embeddings, prompt_scores_for, thresholds, bulk_weight, version, trained_at):
    """Train every tag. prompt_scores_for(tag) -> {path: prompt-only score}."""
    return {
        tag: train_tag(tag, labels=labels, embeddings=embeddings, prompt_scores=prompt_scores_for(tag),
                       threshold=thresholds.get(tag, 0.22), bulk_weight=bulk_weight, version=version,
                       trained_at=trained_at)
        for tag in tags_to_train
    }


def active_models(models):
    """Only the models that get a share, for scoring new videos."""
    return {tag: m for tag, m in (models or {}).items() if float(m.get("share") or 0) > 0 and m.get("coef")}


# ── Phase 4: proposals reviewed in Review Studio (CAP-7, CAP-8) ──────────────

DIRECTIONS = ("add", "remove")


def _person_target(source):
    """1 or 0 for a person's label, None for ai_inferred or no label."""
    return LABEL_TARGETS[source][0] if source in LABEL_TARGETS else None


def tag_proposals(tag, model, paths, *, ai_tags, overrides, embeddings, prompt_scores, labels):
    """The tag changes this tag's model proposes: [{path, tag, direction, score, prompt_score,
    learned_score}], nearest the threshold first.

    Only changes the learning makes: the prompt-only decision agrees with the video's AI tags and
    the blended decision doesn't. A difference from anything else (a threshold not yet applied, a
    rule) isn't the model's to propose. Never proposes for a manually overridden video, a video
    without an embedding or prompt score, or against a person's label on that tag.
    """
    share = float((model or {}).get("share") or 0.0)
    if share <= 0 or not (model or {}).get("coef"):
        return []
    T = float(model["threshold"])
    dims = len(model["mean"])
    out = []
    for path in paths:
        if overrides.get(path):
            continue
        vec = embeddings.get(path)
        ps = prompt_scores.get(path)
        if vec is None or len(vec) != dims or ps is None:
            continue
        has = tag in (ai_tags.get(path) or [])
        if (float(ps) >= T) != has:
            continue
        ls = learned_score(model, vec)
        blended = min(max((1.0 - share) * float(ps) + share * ls, 0.0), SCORE_MAX)
        if (blended >= T) == has:
            continue
        direction = "remove" if has else "add"
        person = _person_target((labels.get(path) or {}).get(tag))
        if person is not None and person == (1 if direction == "remove" else 0):
            continue
        out.append({"path": path, "tag": tag, "direction": direction, "score": round(blended, 6),
                    "prompt_score": round(float(ps), 6), "learned_score": round(ls, 6)})
    out.sort(key=lambda p: (abs(p["score"] - T), p["path"]))
    return out


def proposal_label(direction, approved, bulk):
    """The label a decision on a proposal writes (learning-model.md).

    Approving an add or rejecting a removal says the tag fits (confirmed); approving a removal or
    rejecting an add says it doesn't (corrected). One by one counts fully, a batch at bulk weight."""
    fits = (direction == "add") == bool(approved)
    return ("bulk_" if bulk else "user_") + ("confirmed" if fits else "corrected")


def summary(model):
    """What the studio shows for a tag's model, without the weights."""
    if not model:
        return None
    keep = ("tag", "version", "trained_at", "status", "share", "threshold", "bulk_weight", "evidence",
            "agreement", "held_out", "trained_on", "without_embedding", "needs", "min_positive", "min_negative")
    out = {k: model[k] for k in keep if k in model}
    out["status_text"] = STATUS_TEXT.get(model.get("status"), "")
    return out
