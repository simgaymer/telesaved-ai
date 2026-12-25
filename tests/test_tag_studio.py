"""AI Tag Studio phase 1: per-tag overview, drill-down, training labels from Review Studio,
suggestion merge and the legacy-label preview. Synthetic data only."""

from urllib.parse import quote

import pytest

from telesaved import tag_studio as ts


# ── Pure functions ────────────────────────────────────────────────────────────

def _overview(paths, ai_tags, overrides=None, scores=None, labels=None, vocabulary=("Cat", "Dog")):
    return ts.build_overview(
        paths, ai_tags=ai_tags, overrides=overrides or {}, scores=scores or {}, labels=labels or {},
        vocabulary=list(vocabulary), metadata={}, system_tags=set(), custom_tags=set(),
        prompts={t: ["x"] for t in vocabulary}, weights={}, thresholds={}, bias={})


def _row(overview, tag):
    return next(r for r in overview["tags"] if r["tag"] == tag)


def test_overview_splits_ai_and_person_decided():
    ai = {"a": ["Cat"], "b": ["Cat", "Dog"], "c": ["Dog"]}
    overrides = {"c": {"tags": ["Cat"]}}          # a person replaced c's tags with Cat
    out = _overview(["a", "b", "c"], ai, overrides)
    assert _row(out, "Cat")["videos"] == {"total": 3, "ai": 2, "person": 1}
    assert _row(out, "Dog")["videos"] == {"total": 1, "ai": 1, "person": 0}


def test_overview_histogram_mean_and_labels():
    scores = {"a": {"Cat": 0.0}, "b": {"Cat": 0.74}, "c": {"Cat": 9.0}}   # 9.0 clamps to 1.5
    labels = {"a": {"Cat": "ai_inferred"}, "b": {"Cat": "user_corrected"}, "c": {"Cat": "bulk_confirmed"}}
    row = _row(_overview(["a", "b", "c"], {"a": ["Cat"]}, scores=scores, labels=labels), "Cat")
    hist = row["scores"]["histogram"]
    assert row["scores"]["count"] == 3 and sum(hist) == 3
    assert hist[0] == 1 and hist[14] == 1 and hist[-1] == 1
    assert row["scores"]["mean"] == pytest.approx((0.0 + 0.74 + 1.5) / 3, abs=1e-4)
    assert row["labels"]["ai_inferred"] == 1 and row["labels"]["user_corrected"] == 1
    assert row["labels"]["bulk_confirmed"] == 1


def test_overview_only_counts_visible_paths():
    out = _overview(["a"], {"a": ["Cat"], "secret": ["Cat"]}, scores={"secret": {"Cat": 1.0}})
    assert _row(out, "Cat")["videos"]["total"] == 1 and _row(out, "Cat")["scores"]["count"] == 0
    assert out["videos"] == 1


def test_overview_counts_unlabeled_legacy_tags():
    out = _overview(["a", "b"], {"a": ["Cat", "Dog"], "b": ["Cat"]}, labels={"a": {"Cat": "ai_inferred"}})
    assert _row(out, "Dog")["unlabeled"] == 1 and _row(out, "Cat")["unlabeled"] == 1


def test_tag_videos_sorts_and_filters():
    ai = {"a": ["Cat"], "b": [], "c": ["Cat"]}
    scores = {"a": {"Cat": 0.9}, "b": {"Cat": 0.3}, "c": {"Cat": 0.5}}
    args = dict(ai_tags=ai, overrides={}, scores=scores, labels={}, threshold=0.35)
    by_score = ts.tag_videos("Cat", ["a", "b", "c"], **args)
    assert [i["path"] for i in by_score["items"]] == ["a", "c", "b"]
    near = ts.tag_videos("Cat", ["a", "b", "c"], sort="threshold", **args)
    assert [i["path"] for i in near["items"]] == ["b", "c", "a"]
    untagged = ts.tag_videos("Cat", ["a", "b", "c"], show="untagged", **args)
    assert [i["path"] for i in untagged["items"]] == ["b"] and untagged["total"] == 1


def test_labels_for_tag_change_single_and_bulk():
    existing = {"Cat": "ai_inferred", "Dog": "ai_inferred"}
    single = ts.labels_for_tag_change(["Cat", "Dog"], ["Cat", "Fox"], existing)
    assert single == {"Cat": "user_confirmed", "Fox": "user_added", "Dog": "user_corrected"}
    bulk = ts.labels_for_tag_change(["Cat", "Dog"], ["Cat", "Fox"], existing, bulk=True)
    assert bulk == {"Cat": "bulk_confirmed", "Fox": "bulk_added", "Dog": "bulk_corrected"}


def test_migration_preview():
    out = ts.migration_preview(["a", "b", "c"], ai_tags={"a": ["Cat", "Dog"], "b": ["Cat"], "c": []},
                               labels={"b": {"Cat": "ai_inferred"}})
    assert out == {"unlabeled_tags": 2, "videos": 1}


# ── HTTP ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def indexed(app_module):
    added = []

    def _add(rel_path, ai_tags, scores=None, ai_labels=True):
        app_module.tags[rel_path] = list(ai_tags)
        if scores:
            app_module.scores_store[rel_path] = dict(scores)
        if ai_labels:
            app_module.write_ai_tag_labels(rel_path, ai_tags)
        added.append(rel_path)
        return rel_path

    yield _add
    for rel_path in added:
        app_module.tags.pop(rel_path, None)
        app_module.scores_store.pop(rel_path, None)
        app_module.metadata_store.pop(rel_path, None)
        app_module.feedback_data.get("manual_overrides", {}).pop(rel_path, None)
        app_module.review_skip_map().pop(rel_path, None)


async def test_overview_endpoint(client, make_user, headers, indexed, app_module):
    tag = app_module.PREDEFINED_TAGS[0]
    path = indexed("zz-studio/overview.mp4", [tag], scores={tag: 0.8})
    resp = await client.get("/api/admin/tag-studio/overview", headers=headers(make_user("Admin")))
    assert resp.status == 200, await resp.text()
    body = await resp.json()
    row = next(r for r in body["tags"] if r["tag"] == tag)
    # Every key AdminTagManagement reads (frontend/src/app.jsx).
    for key in ("tag", "label", "group", "color", "hidden", "locked", "custom", "ai_scored", "videos",
                "scores", "labels", "weight", "threshold", "feedback_bias", "unlabeled"):
        assert key in row, key
    assert set(row["videos"]) >= {"total", "ai", "person"}
    assert set(row["scores"]) >= {"count", "mean", "histogram"}
    assert set(row["labels"]) >= {"user_added", "user_confirmed", "user_corrected",
                                  "bulk_added", "bulk_confirmed", "bulk_corrected"}
    assert row["videos"]["total"] >= 1
    assert body["histogram"]["bins"] == len(row["scores"]["histogram"]) and "max" in body["histogram"]
    for key in ("pending_suggestions", "videos"):
        assert key in body


async def test_overview_needs_system_admin(client, make_user, headers):
    resp = await client.get("/api/admin/tag-studio/overview", headers=headers(make_user("Users")))
    assert resp.status == 403


async def test_drilldown_endpoint(client, make_user, headers, indexed, app_module):
    tag = app_module.PREDEFINED_TAGS[0]
    indexed("zz-studio/high.mp4", [tag], scores={tag: 1.2})
    indexed("zz-studio/low.mp4", [], scores={tag: 0.1})
    resp = await client.get(f"/api/admin/tag-studio/tags/{quote(tag)}/videos?limit=500",
                            headers=headers(make_user("Admin")))
    body = await resp.json()
    mine = [i for i in body["items"] if i["path"].startswith("zz-studio/")]
    assert [i["path"] for i in mine] == ["zz-studio/high.mp4", "zz-studio/low.mp4"]
    assert mine[0]["has_tag"] and not mine[1]["has_tag"]
    assert mine[0]["thumb_url"].startswith("/thumbs/") and mine[0]["filename"]
    for key in ("path", "score", "has_tag", "decided_by"):   # read by TagStudioDrilldown
        assert key in mine[0]
    assert "total" in body
    missing = await client.get("/api/admin/tag-studio/tags/NoSuchTag/videos", headers=headers(make_user("Admin")))
    assert missing.status == 404


async def test_review_accept_writes_confirmed_labels(client, make_user, headers, indexed, app_module):
    """CAP-14: Review Studio Accept used to write no training labels at all."""
    tag = app_module.PREDEFINED_TAGS[0]
    path = indexed("zz-studio/accept-one.mp4", [tag])
    resp = await client.post(f"/api/review/{quote(path)}/accept", headers=headers(make_user("Admin")))
    assert resp.status == 200, await resp.text()
    assert app_module.get_tag_labels(path)[tag] == "user_confirmed"


async def test_review_batch_writes_bulk_labels(client, make_user, headers, indexed, app_module):
    a, b = app_module.PREDEFINED_TAGS[0], app_module.PREDEFINED_TAGS[1]
    path = indexed("zz-studio/batch.mp4", [a, b])
    token = make_user("Admin")
    resp = await client.post("/api/admin/review/batch", json={"paths": [path], "action": "remove_tags", "tags": [b]},
                             headers=headers(token))
    assert resp.status == 200, await resp.text()
    labels = app_module.get_tag_labels(path)
    assert labels[b] == "bulk_corrected"
    assert labels[a] == "bulk_confirmed"


async def test_item_tag_save_still_writes_user_labels(client, make_user, headers, indexed, app_module):
    a, b = app_module.PREDEFINED_TAGS[0], app_module.PREDEFINED_TAGS[1]
    path = indexed("zz-studio/item-save.mp4", [a])
    resp = await client.post(f"/api/item/{quote(path)}/tags", json={"tags": [b]}, headers=headers(make_user("Admin")))
    assert resp.status == 200
    labels = app_module.get_tag_labels(path)
    assert labels[a] == "user_corrected" and labels[b] == "user_added"


async def test_merge_into_unknown_tag_is_refused(client, make_user, headers, indexed, app_module):
    """A typo in the merge target used to approve the suggestion as a brand-new tag."""
    path = indexed("zz-studio/suggest.mp4", [])
    token = make_user("Admin")
    resp = await client.post("/api/tags/suggest", json={"tag": "ZzSynthSuggestion", "video_path": path},
                             headers=headers(token))
    assert resp.status == 200
    sid = next(s["id"] for s in app_module._state.list_suggestions("pending") if s["tag"] == "ZzSynthSuggestion")
    try:
        bad = await client.post(f"/api/tags/suggestions/{sid}/approve", json={"merge_into": "NoSuchTagTypo"},
                                headers=headers(token))
        assert bad.status == 400
        assert "ZzSynthSuggestion" not in app_module.PREDEFINED_TAGS
        assert "NoSuchTagTypo" not in app_module.PREDEFINED_TAGS
        listed = await (await client.get("/api/tags/suggestions", headers=headers(token))).json()
        row = next(s for s in listed["suggestions"] if s["id"] == sid)
        assert row["thumb_url"].startswith("/thumbs/") and row["video_exists"] is True
        target = app_module.PREDEFINED_TAGS[0]
        ok = await client.post(f"/api/tags/suggestions/{sid}/approve", json={"merge_into": target.lower()},
                               headers=headers(token))
        assert ok.status == 200 and (await ok.json())["tag"] == target
    finally:
        app_module._state.set_suggestion_status(sid, "rejected")


async def test_migration_preview_endpoint(client, make_user, headers, indexed, app_module):
    tag = app_module.PREDEFINED_TAGS[0]
    indexed("zz-studio/legacy.mp4", [tag], ai_labels=False)
    body = await (await client.get("/api/admin/tag-studio/migration", headers=headers(make_user("Admin")))).json()
    assert body["unlabeled_tags"] >= 1 and body["videos"] >= 1
