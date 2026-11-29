"""AI Tag Studio, phase 1: read-only views of how the tagging AI decided, built from stored data.

Pure functions over plain dicts so they can be tested without the app. app.py gathers the
inputs (tags, manual overrides, scores, labels, settings) and passes them in.
See _bmad-output/specs/spec-ai-tag-studio/.
"""

# Stored scores are normalize_score(...) output, clamped to 0..1.5 (app.py normalize_score).
SCORE_MAX = 1.5
HISTOGRAM_BINS = 30  # 0.05 wide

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


def build_overview(paths, *, ai_tags, overrides, scores, labels, vocabulary, metadata,
                   system_tags, custom_tags, prompts, weights, thresholds, bias):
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
