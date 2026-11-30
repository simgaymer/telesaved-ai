"""AI Tag Studio: how the tagging AI decided, built from stored data, and the tuning maths.

Pure functions over plain dicts so they can be tested without the app. app.py gathers the
inputs (tags, manual overrides, scores, labels, settings) and passes them in, and applies
any changes these functions plan. See _bmad-output/specs/spec-ai-tag-studio/.
"""

from datetime import datetime

import numpy as np

# Stored scores are normalize_score(...) output, clamped to 0..1.5 (app.py normalize_score).
SCORE_MAX = 1.5
HISTOGRAM_BINS = 30  # 0.05 wide

# Clip and Movie are decided by duration in fused_tag, not by score, so they have no tunable
# threshold, weight or prompts.
DURATION_TAGS = ("Clip", "Movie")

MAX_PROMPTS = 8
MAX_PROMPT_LENGTH = 120

# Used for the rescore estimate until the library has finished a reprocess job to measure.
DEFAULT_SECONDS_PER_VIDEO = 20.0

# Label sources that record a person's decision (everything except ai_inferred).
PERSON_LABEL_SOURCES = ("user_added", "user_confirmed", "user_corrected",
                        "bulk_added", "bulk_confirmed", "bulk_corrected")
LABEL_SOURCES = ("ai_inferred",) + PERSON_LABEL_SOURCES


def _score(scores_for_path, tag):
    try:
        value = float((scores_for_path or {}).get(tag))
    except (TypeError, ValueError):
        return None
    return min(max(value, 0.0), SCORE_MAX)


def _bin(value):
    idx = int(value / SCORE_MAX * HISTOGRAM_BINS)
    return min(max(idx, 0), HISTOGRAM_BINS - 1)


def effective_tags(path, ai_tags, overrides):
    override = overrides.get(path)
    if isinstance(override, dict) and isinstance(override.get("tags"), list):
        return override["tags"]
    return ai_tags.get(path, [])


def is_overridden(path, overrides):
    """A person set this video's tags. Overrides always win over every AI change."""
    override = overrides.get(path)
    return isinstance(override, dict) and isinstance(override.get("tags"), list)


def build_overview(paths, *, ai_tags, overrides, scores, labels, vocabulary, metadata,
                   system_tags, custom_tags, prompts, weights, thresholds, bias, customized_prompts=()):
    """One row per vocabulary tag.

    paths: the video paths the requester may see. labels: {path: {tag: label_source}}.
    videos.person counts videos whose tags a person set (manual override) and that carry the tag;
    videos.ai counts the rest that carry it.
    """
    rows = {}
    for tag in vocabulary:
        meta = metadata.get(tag) or {}
        rows[tag] = {
            "tag": tag,
            "label": meta.get("label") or tag,
            "group": meta.get("group") or ("System" if tag in system_tags else "Custom" if tag in custom_tags else "AI"),
            "color": meta.get("color") or "",
            "hidden": bool(meta.get("hidden", False)),
            "locked": bool(meta.get("locked", False)),
            "system": tag in system_tags,
            "custom": tag in custom_tags,
            "ai_scored": tag in prompts,
            "duration_based": tag in DURATION_TAGS,
            "prompt_count": len(prompts.get(tag) or []),
            "prompts_customized": tag in customized_prompts,
            "weight": weights.get(tag),
            "threshold": thresholds.get(tag),
            "feedback_bias": round(float(bias.get(tag, 0.0)), 4),
            "videos": {"total": 0, "ai": 0, "person": 0},
            "scores": {"count": 0, "mean": None, "histogram": [0] * HISTOGRAM_BINS},
            "labels": {source: 0 for source in LABEL_SOURCES},
            "unlabeled": 0,
        }
    sums = {tag: 0.0 for tag in rows}
    for path in paths:
        overridden = path in overrides and isinstance((overrides.get(path) or {}).get("tags"), list)
        current = set(effective_tags(path, ai_tags, overrides))
        path_scores = scores.get(path) or {}
        path_labels = labels.get(path) or {}
        for tag in current:
            row = rows.get(tag)
            if not row:
                continue
            row["videos"]["total"] += 1
            row["videos"]["person" if overridden else "ai"] += 1
        for tag, row in rows.items():
            value = _score(path_scores, tag)
            if value is not None:
                row["scores"]["count"] += 1
                row["scores"]["histogram"][_bin(value)] += 1
                sums[tag] += value
            source = path_labels.get(tag)
            if source in row["labels"]:
                row["labels"][source] += 1
        for tag in ai_tags.get(path, []):
            if tag in rows and tag not in path_labels:
                rows[tag]["unlabeled"] += 1
    for tag, row in rows.items():
        if row["scores"]["count"]:
            row["scores"]["mean"] = round(sums[tag] / row["scores"]["count"], 4)
    return {
        "tags": [rows[tag] for tag in vocabulary],
        "histogram": {"min": 0.0, "max": SCORE_MAX, "bins": HISTOGRAM_BINS},
        "videos": len(paths),
    }


def tag_videos(tag, paths, *, ai_tags, overrides, scores, labels, threshold,
               show="all", sort="score", limit=60, offset=0):
    """A tag's videos for the drill-down.

    show: all | tagged | untagged. sort: score (high first) | threshold (nearest the threshold first).
    """
    items = []
    for path in paths:
        overridden = path in overrides and isinstance((overrides.get(path) or {}).get("tags"), list)
        has_tag = tag in effective_tags(path, ai_tags, overrides)
        if show == "tagged" and not has_tag:
            continue
        if show == "untagged" and has_tag:
            continue
        items.append({
            "path": path,
            "score": _score(scores.get(path), tag),
            "has_tag": has_tag,
            "ai_selected": tag in ai_tags.get(path, []),
            "decided_by": "person" if overridden else "ai",
            "label": (labels.get(path) or {}).get(tag, ""),
        })
    if sort == "threshold" and threshold is not None:
        key = lambda it: (it["score"] is None, abs((it["score"] or 0.0) - float(threshold)), it["path"])
    else:
        key = lambda it: (it["score"] is None, -(it["score"] or 0.0), it["path"])
    items.sort(key=key)
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    return {"tag": tag, "threshold": threshold, "total": len(items), "items": items[offset:offset + limit]}


def migration_preview(paths, *, ai_tags, labels):
    """How many AI tag assignments have no label row (pre-4.5.0), and on how many videos."""
    missing = 0
    videos = 0
    for path in paths:
        path_labels = labels.get(path) or {}
        count = sum(1 for tag in ai_tags.get(path, []) if tag not in path_labels)
        if count:
            missing += count
            videos += 1
    return {"unlabeled_tags": missing, "videos": videos}


def labels_for_tag_change(original_tags, selected_tags, existing_labels, bulk=False):
    """The label rows a person's tag change should write, as {tag: label_source}.

    Same rules as the item tag save has always used: an added tag is *_added; a kept AI tag
    still labelled ai_inferred is *_confirmed; a removed AI tag labelled ai_inferred is
    *_corrected. bulk=True (a batch action) writes the bulk_* sources instead of user_*.
    """
    prefix = "bulk_" if bulk else "user_"
    original = set(original_tags or [])
    selected = set(selected_tags or [])
    out = {}
    for tag in selected:
        if tag not in original:
            out[tag] = prefix + "added"
        elif existing_labels.get(tag) == "ai_inferred":
            out[tag] = prefix + "confirmed"
    for tag in original - selected:
        if existing_labels.get(tag) == "ai_inferred":
            out[tag] = prefix + "corrected"
    return out


# ── Phase 2: threshold preview and apply (CAP-3) ──────────────────────────────

def threshold_changes(tag, threshold, paths, *, ai_tags, overrides, scores):
    """What re-applying `threshold` to the stored scores would change, without changing anything.

    The same function plans the preview and the apply, so the preview counts are the changes.
    gain/lose: AI-decided videos that would gain or lose the tag. A video with no stored score
    for the tag is left alone. person_kept: person-decided videos whose AI decision would flip;
    they keep the tags the person set.
    """
    threshold = float(threshold)
    gain, lose, person_kept, unscored = [], [], 0, 0
    for path in paths:
        value = _score(scores.get(path), tag)
        if value is None:
            unscored += 1
            continue
        has = tag in ai_tags.get(path, [])
        wants = value >= threshold
        if has == wants:
            continue
        if is_overridden(path, overrides):
            person_kept += 1
        elif wants:
            gain.append((path, value))
        else:
            lose.append((path, value))
    # Nearest the threshold first: the videos an admin most wants to eyeball.
    gain.sort(key=lambda pv: (pv[1] - threshold, pv[0]))
    lose.sort(key=lambda pv: (threshold - pv[1], pv[0]))
    return {
        "tag": tag,
        "threshold": threshold,
        "gain": [p for p, _ in gain],
        "lose": [p for p, _ in lose],
        "person_kept": person_kept,
        "unscored": unscored,
    }


def tags_after_threshold(current, tag, gains):
    """A video's AI tags after the threshold change. Mirrors fused_tag's empty-selection fallback."""
    if gains:
        return list(current) + ([tag] if tag not in current else [])
    remaining = [t for t in current if t != tag]
    return remaining or ["Clip"]


# ── Phase 3: scores from raw scores (CAP-4, CAP-5) ────────────────────────────

def clamp_score(value):
    return min(max(float(value), 0.0), SCORE_MAX)


def blended_score(raw, weight, bias=0.0, learned=None):
    """A tag's final score: the prompt score, blended with the learned score when there is one.

    fused_tag and the weight re-apply both use this, so a re-apply at the same weight reproduces
    the stored score exactly. learned is (learned_score, share) or None.
    """
    prompt = clamp_score(float(raw) * float(weight) + float(bias))
    if not learned:
        return prompt
    learned_score, share = float(learned[0]), float(learned[1])
    if share <= 0:
        return prompt
    return clamp_score((1.0 - share) * prompt + share * learned_score)


def score_from_entry(entry, tag, weight):
    """A tag's score recomputed from a stored raw entry at `weight`, or None if the entry has no
    raw score for the tag. Uses the bias and learned part stored with the entry, so only the
    weight changes."""
    raw = (entry or {}).get("raw") or {}
    if tag not in raw:
        return None
    bias = ((entry.get("bias") or {}).get(tag)) or 0.0
    learned = (entry.get("learned") or {}).get(tag)
    return blended_score(raw[tag], weight, bias, learned)


def prompt_score_from_entry(entry, tag, weight):
    """The prompt-only score (no learned share) from a stored raw entry, or None."""
    raw = (entry or {}).get("raw") or {}
    if tag not in raw:
        return None
    return blended_score(raw[tag], weight, ((entry.get("bias") or {}).get(tag)) or 0.0)


def weight_rescored(tag, weight, paths, *, raw_entries):
    """{path: new score} for every video whose raw entry scores the tag. The rest need a rescore."""
    out = {}
    for path in paths:
        value = score_from_entry(raw_entries.get(path), tag, weight)
        if value is not None:
            out[path] = value
    return out


def weight_changes(tag, weight, threshold, paths, *, ai_tags, overrides, raw_entries):
    """What setting `weight` would change, re-applied instantly from stored raw scores.

    Same planning as threshold_changes, over the recomputed scores. instant: videos re-scored from
    raw scores. needs_rescore: videos without a raw score for the tag (processed before raw scores
    were stored), which only a full rescore can update."""
    rescored = weight_rescored(tag, weight, paths, raw_entries=raw_entries)
    plan = threshold_changes(tag, threshold, list(rescored), ai_tags=ai_tags, overrides=overrides,
                             scores={p: {tag: v} for p, v in rescored.items()})
    plan.update({"weight": float(weight), "scores": rescored, "instant": len(rescored),
                 "needs_rescore": len(paths) - len(rescored)})
    return plan


# ── Phase 2: prompts (CAP-15) ─────────────────────────────────────────────────

def clean_prompts(phrases):
    """Validated prompt phrases, or ValueError with a message for the admin."""
    if not isinstance(phrases, list):
        raise ValueError("prompts must be a list of phrases")
    out, seen = [], set()
    for raw in phrases:
        if not isinstance(raw, str):
            raise ValueError("Each prompt must be text")
        phrase = " ".join(raw.split())
        if not phrase:
            continue
        if len(phrase) > MAX_PROMPT_LENGTH:
            raise ValueError(f"Prompts can be at most {MAX_PROMPT_LENGTH} characters")
        if phrase.lower() in seen:
            continue
        seen.add(phrase.lower())
        out.append(phrase)
    if not out:
        raise ValueError("Give at least one prompt phrase")
    if len(out) > MAX_PROMPTS:
        raise ValueError(f"At most {MAX_PROMPTS} prompt phrases per tag")
    return out


def effective_prompts(defaults, overrides, vocabulary):
    """Default prompts with the admin's edits on top, limited to tags that exist."""
    known = set(vocabulary)
    out = {tag: list(phrases) for tag, phrases in defaults.items() if tag in known}
    for tag, phrases in (overrides or {}).items():
        if tag in known and tag not in DURATION_TAGS and phrases:
            out[tag] = list(phrases)
    return out


def _mean_similarity(embeddings, text):
    if text is None or len(text) == 0:
        return np.zeros(len(embeddings), dtype="float32")
    return (embeddings @ np.asarray(text, dtype="float32").T).mean(axis=1)


def prompt_estimate(paths, *, embeddings, ai_tags, overrides, old_text, new_text, weight, bias, threshold):
    """Approximate effect of new prompts, from each video's stored mean embedding.

    Approximate on purpose, and labelled so: fused_tag averages the similarity per frame and adds
    YOLO bumps, while this scores the mean embedding once. Both old and new prompts are scored the
    same way here, so gain/lose compare like with like. Nothing is changed; a rescore gives the
    exact effect.
    """
    dim = len(new_text[0]) if new_text is not None and len(new_text) else None
    keys, rows = [], []
    for path in paths:
        vec = embeddings.get(path)
        if vec is None or dim is None or len(vec) != dim:
            continue
        keys.append(path)
        rows.append(vec)
    result = {"approximate": True, "videos_estimated": len(keys), "without_embedding": len(paths) - len(keys),
              "with_old": 0, "with_new": 0, "gain": 0, "lose": 0, "person_kept": 0, "mean_new_score": None}
    if not keys:
        return result
    matrix = np.asarray(rows, dtype="float32")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    matrix = matrix / np.where(norms == 0, 1.0, norms)

    def scored(text):
        return np.clip(_mean_similarity(matrix, text) * float(weight) + float(bias), 0.0, SCORE_MAX)

    old_scores, new_scores = scored(old_text), scored(new_text)
    old_sel, new_sel = old_scores >= threshold, new_scores >= threshold
    result["with_old"] = int(old_sel.sum())
    result["with_new"] = int(new_sel.sum())
    result["mean_new_score"] = round(float(new_scores.mean()), 4)
    for i, path in enumerate(keys):
        if old_sel[i] == new_sel[i]:
            continue
        if is_overridden(path, overrides):
            result["person_kept"] += 1
        elif new_sel[i]:
            result["gain"] += 1
        else:
            result["lose"] += 1
    return result


# ── Phase 2: honest full-rescore estimate (CAP-4, first part) ─────────────────

def _parse_time(value):
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def rescore_estimate(n_videos, jobs):
    """How long a full rescore of n_videos should take.

    Measured from the most recent finished reprocess job when there is one; otherwise a stated
    default, so the page can say which it is.
    """
    best = None
    for job in jobs:
        if not str(job.get("kind", "")).startswith("reprocess") or job.get("status") != "complete":
            continue
        processed = int(job.get("processed") or 0)
        start, end = _parse_time(job.get("started_at")), _parse_time(job.get("finished_at"))
        if processed <= 0 or not start or not end or end <= start:
            continue
        if best is None or end > best[0]:
            best = (end, (end - start).total_seconds() / processed)
    seconds = best[1] if best else DEFAULT_SECONDS_PER_VIDEO
    return {
        "videos": int(n_videos),
        "seconds_per_video": round(seconds, 2),
        "estimated_seconds": int(round(seconds * n_videos)),
        "basis": "measured" if best else "default",
        "measured_at": best[0].isoformat(timespec="seconds") if best else "",
    }
