"""AI Tag Studio phase 2: threshold preview and apply, weights, editable prompts and the rescore
estimate. Synthetic data and synthetic embeddings only."""

from urllib.parse import quote

import numpy as np
import pytest

from telesaved import tag_studio as ts


# ── Pure functions ────────────────────────────────────────────────────────────

def test_threshold_changes_plans_gain_lose_and_keeps_person_decisions():
    ai = {"up": [], "down": ["Cat"], "same": ["Cat"], "person": [], "noscore": ["Cat"]}
    scores = {"up": {"Cat": 0.40}, "down": {"Cat": 0.20}, "same": {"Cat": 0.50}, "person": {"Cat": 0.9}}
    overrides = {"person": {"tags": []}}
    plan = ts.threshold_changes("Cat", 0.30, list(ai), ai_tags=ai, overrides=overrides, scores=scores)
    assert plan["gain"] == ["up"] and plan["lose"] == ["down"]
    assert plan["person_kept"] == 1          # the AI would now say Cat, but a person decided
    assert plan["unscored"] == 1             # no stored score: left alone


def test_threshold_changes_sorts_nearest_the_threshold_first():
    ai = {"a": [], "b": [], "c": []}
    scores = {"a": {"Cat": 0.90}, "b": {"Cat": 0.31}, "c": {"Cat": 0.50}}
    plan = ts.threshold_changes("Cat", 0.30, list(ai), ai_tags=ai, overrides={}, scores=scores)
    assert plan["gain"] == ["b", "c", "a"]


def test_tags_after_threshold_mirrors_fused_tag_fallback():
    assert ts.tags_after_threshold(["Clip"], "Cat", True) == ["Clip", "Cat"]
    assert ts.tags_after_threshold(["Clip", "Cat"], "Cat", False) == ["Clip"]
    assert ts.tags_after_threshold(["Cat"], "Cat", False) == ["Clip"]


def test_clean_prompts_validates():
    assert ts.clean_prompts(["  a  cat ", "A Cat", "", "a dog"]) == ["a cat", "a dog"]
    for bad in ([], [""], "a cat", [3], ["x" * (ts.MAX_PROMPT_LENGTH + 1)], [f"p{i}" for i in range(ts.MAX_PROMPTS + 1)]):
        with pytest.raises(ValueError):
            ts.clean_prompts(bad)


def test_effective_prompts_layers_edits_on_defaults():
    defaults = {"Male": ["a man"], "Clip": ["a clip"], "Gone": ["x"]}
    edits = {"Male": ["a grown man"], "Fox": ["a fox"], "Clip": ["nope"], "Unknown": ["y"]}
    out = ts.effective_prompts(defaults, edits, ["Male", "Clip", "Fox"])
    assert out == {"Male": ["a grown man"], "Clip": ["a clip"], "Fox": ["a fox"]}


def _unit(*v):
    v = np.asarray(v, dtype="float32")
    return v / np.linalg.norm(v)


def test_prompt_estimate_compares_old_and_new_prompts_on_stored_embeddings():
    # Videos point along x or y. Old prompts look for y, new prompts look for x.
    embeddings = {"x1": _unit(1, 0, 0).tolist(), "x2": _unit(1, 0.1, 0).tolist(),
                  "y1": _unit(0, 1, 0).tolist(), "xp": _unit(1, 0, 0).tolist(), "bad": [1.0, 0.0]}
    est = ts.prompt_estimate(
        list(embeddings) + ["none"], embeddings=embeddings, ai_tags={}, overrides={"xp": {"tags": []}},
        old_text=[_unit(0, 1, 0)], new_text=[_unit(1, 0, 0)], weight=1.0, bias=0.0, threshold=0.5)
    assert est["approximate"] is True
    assert est["videos_estimated"] == 4 and est["without_embedding"] == 2   # "bad" has the wrong size
    assert est["with_old"] == 1 and est["with_new"] == 3
    assert est["gain"] == 2 and est["lose"] == 1 and est["person_kept"] == 1


def test_prompt_estimate_for_a_tag_that_had_no_prompts():
    embeddings = {"a": _unit(1, 0).tolist(), "b": _unit(0, 1).tolist()}
    est = ts.prompt_estimate(list(embeddings), embeddings=embeddings, ai_tags={}, overrides={},
                             old_text=None, new_text=[_unit(1, 0)], weight=1.0, bias=0.0, threshold=0.5)
    assert est["with_old"] == 0 and est["with_new"] == 1 and est["gain"] == 1


def test_rescore_estimate_measured_and_default():
    jobs = [
        {"kind": "reprocess", "status": "complete", "processed": 10,
         "started_at": "2026-11-01T10:00:00", "finished_at": "2026-11-01T10:05:00"},     # 30 s/video
        {"kind": "reprocess", "status": "complete", "processed": 10,
         "started_at": "2026-11-20T10:00:00", "finished_at": "2026-11-20T10:01:40"},     # 10 s/video, newer
        {"kind": "reprocess", "status": "cancelled", "processed": 1,
         "started_at": "2026-11-28T10:00:00", "finished_at": "2026-11-28T11:00:00"},
        {"kind": "download", "status": "complete", "processed": 1,
         "started_at": "2026-11-29T10:00:00", "finished_at": "2026-11-29T11:00:00"},
    ]
    measured = ts.rescore_estimate(100, jobs)
    assert measured["basis"] == "measured" and measured["seconds_per_video"] == 10.0
    assert measured["estimated_seconds"] == 1000
    default = ts.rescore_estimate(3, [])
    assert default["basis"] == "default"
    assert default["estimated_seconds"] == int(3 * ts.DEFAULT_SECONDS_PER_VIDEO)


# ── HTTP ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def studio(app_module):
    """Synthetic videos plus restoration of every tuning value the tests touch."""
    added = []
    saved = (dict(app_module.TAG_THRESHOLDS), dict(app_module.TAG_WEIGHTS),
             dict(app_module.settings_data.get("tag_prompts") or {}))

    def _add(rel_path, ai_tags, scores=None, embedding=None):
        app_module.tags[rel_path] = list(ai_tags)
        if scores:
            app_module.scores_store[rel_path] = dict(scores)
        if embedding is not None:
            app_module.embeddings_store[rel_path] = list(embedding)
        app_module.write_ai_tag_labels(rel_path, ai_tags)
        added.append(rel_path)
        return rel_path

    yield _add
    for rel_path in added:
        for store in (app_module.tags, app_module.scores_store, app_module.embeddings_store, app_module.metadata_store):
            store.pop(rel_path, None)
        app_module.feedback_data.get("manual_overrides", {}).pop(rel_path, None)
    app_module.TAG_THRESHOLDS.clear(); app_module.TAG_THRESHOLDS.update(saved[0])
    app_module.TAG_WEIGHTS.clear(); app_module.TAG_WEIGHTS.update(saved[1])
    app_module.settings_data["tag_prompts"] = saved[2]
    app_module.sync_pipeline_tag_config()
    app_module.save_settings()


def _tuned_tag(app_module):
    return next(t for t in app_module.SYSTEM_TAGS if t not in ts.DURATION_TAGS)


async def test_threshold_preview_equals_apply_and_overrides_win(client, make_user, headers, studio, app_module,
                                                                monkeypatch):
    tag = _tuned_tag(app_module)
    gain = studio("zz-p2/gain.mp4", ["Clip"], scores={tag: 0.45})
    lose = studio("zz-p2/lose.mp4", ["Clip", tag], scores={tag: 0.25})
    person = studio("zz-p2/person.mp4", ["Clip"], scores={tag: 0.9})
    app_module.feedback_data.setdefault("manual_overrides", {})[person] = {"tags": ["Clip"], "original_tags": ["Clip"]}
    scores_before = {p: dict(app_module.scores_store[p]) for p in (gain, lose, person)}

    def _no_frames(*a, **k):
        raise AssertionError("threshold apply must not read frames")
    monkeypatch.setattr(app_module._pipeline, "extract_frames", _no_frames)
    monkeypatch.setattr(app_module._pipeline, "fused_tag", _no_frames)

    token = make_user("Admin")
    url = f"/api/admin/tag-studio/tags/{quote(tag)}/threshold"
    # Plan across the whole (synthetic + any leftover) library, then compare to the apply.
    preview = await (await client.post(url + "/preview", json={"threshold": 0.4}, headers=headers(token))).json()
    assert preview["ok"] and preview["threshold"] == 0.4
    assert gain in [v["path"] for v in preview["gain_sample"]]
    assert lose in [v["path"] for v in preview["lose_sample"]]
    assert preview["person_kept"] >= 1
    applied = await client.post(url, json={"threshold": 0.4}, headers=headers(token))
    assert applied.status == 200, await applied.text()
    body = await applied.json()
    assert (body["gained"], body["lost"], body["person_kept"]) == (preview["gain"], preview["lose"], preview["person_kept"])
    assert app_module.TAG_THRESHOLDS[tag] == 0.4
    assert tag in app_module.tags[gain] and tag not in app_module.tags[lose]
    assert app_module.get_effective_tags(person) == ["Clip"]                     # person decision kept
    assert app_module.get_tag_labels(gain)[tag] == "ai_inferred"
    assert {p: app_module.scores_store[p] for p in scores_before} == scores_before   # scores untouched
    again = await (await client.post(url + "/preview", json={"threshold": 0.4}, headers=headers(token))).json()
    assert again["gain"] == 0 and again["lose"] == 0


async def test_threshold_routes_validate(client, make_user, headers, studio, app_module):
    token = make_user("Admin")
    tag = _tuned_tag(app_module)
    bad = await client.post(f"/api/admin/tag-studio/tags/{quote(tag)}/threshold/preview", json={"threshold": 2},
                            headers=headers(token))
    assert bad.status == 400
    clip = await client.post("/api/admin/tag-studio/tags/Clip/threshold", json={"threshold": 0.3}, headers=headers(token))
    assert clip.status == 400
    missing = await client.post("/api/admin/tag-studio/tags/NoSuchTag/threshold", json={"threshold": 0.3},
                                headers=headers(token))
    assert missing.status == 404


async def test_threshold_apply_refused_while_rescoring(client, make_user, headers, studio, app_module, monkeypatch):
    monkeypatch.setitem(app_module.bulk_job, "running", True)
    tag = _tuned_tag(app_module)
    resp = await client.post(f"/api/admin/tag-studio/tags/{quote(tag)}/threshold", json={"threshold": 0.3},
                             headers=headers(make_user("Admin")))
    assert resp.status == 409


async def test_weight_change_is_honest_about_rescoring(client, make_user, headers, studio, app_module):
    tag = _tuned_tag(app_module)
    studio("zz-p2/weight.mp4", ["Clip"], scores={tag: 0.3})
    resp = await client.post(f"/api/admin/tag-studio/tags/{quote(tag)}/weight", json={"weight": 1.4},
                             headers=headers(make_user("Admin")))
    assert resp.status == 200, await resp.text()
    body = await resp.json()
    assert app_module.TAG_WEIGHTS[tag] == 1.4
    assert body["instant"] == 0 and body["needs_rescore"] == len(app_module.tags)
    assert {"videos", "estimated_seconds", "basis", "running"} <= set(body["rescore"])
    assert app_module.scores_store["zz-p2/weight.mp4"][tag] == 0.3        # nothing rescored by itself
    bad = await client.post(f"/api/admin/tag-studio/tags/{quote(tag)}/weight", json={"weight": 9},
                            headers=headers(make_user("Admin")))
    assert bad.status == 400


async def test_custom_tag_prompts_make_it_ai_scored_without_restart(client, make_user, headers, studio, app_module):
    token = make_user("Admin")
    name = "ZzPhase2Fox"
    created = await client.post("/api/tags", json={"tag": name}, headers=headers(token))
    assert created.status == 200, await created.text()
    try:
        url = f"/api/admin/tag-studio/tags/{name}/prompts"
        before = await (await client.get(url, headers=headers(token))).json()
        assert before["prompts"] == [] and before["custom"] is True
        saved = await client.post(url, json={"prompts": ["a red fox", " a fox in snow "]}, headers=headers(token))
        assert saved.status == 200, await saved.text()
        assert (await saved.json())["prompts"] == ["a red fox", "a fox in snow"]
        # The pipeline uses them for the next video: no restart.
        assert app_module._pipeline._cfg["PROMPTS"][name] == ["a red fox", "a fox in snow"]
        assert name in app_module._pipeline.text_tokens
        overview = await (await client.get("/api/admin/tag-studio/overview", headers=headers(token))).json()
        row = next(r for r in overview["tags"] if r["tag"] == name)
        assert row["ai_scored"] and row["prompts_customized"] and row["prompt_count"] == 2
        reset = await (await client.delete(url, headers=headers(token))).json()
        assert reset["prompts"] == [] and not reset["customized"]
        assert name not in app_module._pipeline.text_tokens
    finally:
        await client.delete(f"/api/tags/{name}", headers=headers(token))
    assert name not in (app_module.settings_data.get("tag_prompts") or {})


async def test_system_tag_prompt_edit_and_restore(client, make_user, headers, studio, app_module):
    token = make_user("Admin")
    tag = _tuned_tag(app_module)
    url = f"/api/admin/tag-studio/tags/{quote(tag)}/prompts"
    saved = await (await client.post(url, json={"prompts": ["a synthetic test phrase"]}, headers=headers(token))).json()
    assert saved["customized"] and saved["defaults"] == app_module.DEFAULT_PROMPTS[tag]
    assert app_module._pipeline._cfg["PROMPTS"][tag] == ["a synthetic test phrase"]
    restored = await (await client.delete(url, headers=headers(token))).json()
    assert restored["prompts"] == app_module.DEFAULT_PROMPTS[tag] and not restored["customized"]
    bad = await client.post(url, json={"prompts": []}, headers=headers(token))
    assert bad.status == 400
    clip = await client.post("/api/admin/tag-studio/tags/Clip/prompts", json={"prompts": ["x"]}, headers=headers(token))
    assert clip.status == 400


async def test_prompt_estimate_endpoint_is_labelled_approximate(client, make_user, headers, studio, app_module,
                                                                monkeypatch):
    tag = _tuned_tag(app_module)
    studio("zz-p2/emb-x.mp4", ["Clip"], embedding=_unit(1, 0, 0).tolist())
    studio("zz-p2/emb-y.mp4", ["Clip"], embedding=_unit(0, 1, 0).tolist())
    phrase_vectors = {"look for x": _unit(1, 0, 0), **{p: _unit(0, 1, 0) for p in app_module.PROMPTS.get(tag, [])}}
    monkeypatch.setattr(app_module._pipeline, "encode_prompts",
                        lambda phrases: np.stack([phrase_vectors[p] for p in phrases]))
    monkeypatch.setitem(app_module.TAG_THRESHOLDS, tag, 0.5)
    monkeypatch.setitem(app_module.TAG_WEIGHTS, tag, 1.0)
    resp = await client.post(f"/api/admin/tag-studio/tags/{quote(tag)}/prompts/estimate",
                             json={"prompts": ["look for x"]}, headers=headers(make_user("Admin")))
    assert resp.status == 200, await resp.text()
    body = await resp.json()
    assert body["approximate"] is True and body["videos_estimated"] >= 2
    assert body["gain"] >= 1 and body["lose"] >= 1
    assert app_module.PROMPTS[tag] != ["look for x"]           # the estimate changes nothing


async def test_prompt_estimate_reports_clip_failure(client, make_user, headers, studio, app_module, monkeypatch):
    def _boom(phrases):
        raise RuntimeError("no CLIP")
    monkeypatch.setattr(app_module._pipeline, "encode_prompts", _boom)
    tag = _tuned_tag(app_module)
    resp = await client.post(f"/api/admin/tag-studio/tags/{quote(tag)}/prompts/estimate",
                             json={"prompts": ["x"]}, headers=headers(make_user("Admin")))
    assert resp.status == 503


async def test_overview_carries_the_keys_the_tuner_reads(client, make_user, headers, studio, app_module):
    body = await (await client.get("/api/admin/tag-studio/overview", headers=headers(make_user("Admin")))).json()
    for key in ("nudenet_threshold", "rescore_running"):                  # StudioScoringTab
        assert key in body
    clip = next(r for r in body["tags"] if r["tag"] == "Clip")
    assert clip["duration_based"] is True
    row = next(r for r in body["tags"] if r["tag"] == _tuned_tag(app_module))
    for key in ("duration_based", "prompt_count", "prompts_customized", "default_threshold", "default_weight"):  # TagTuner
        assert key in row, key
    assert row["default_threshold"] == app_module.DEFAULT_TAG_THRESHOLDS[row["tag"]]


async def test_rescore_estimate_endpoint(client, make_user, headers, studio):
    body = await (await client.get("/api/admin/tag-studio/rescore", headers=headers(make_user("Admin")))).json()
    for key in ("videos", "seconds_per_video", "estimated_seconds", "basis", "running"):   # read by the studio
        assert key in body


def test_set_prompts_swaps_tokens_for_the_next_video(app_module):
    pipeline = app_module._pipeline
    before = pipeline.text_tokens
    try:
        pipeline.set_prompts({"Male": ["a man"], "Empty": []})
        assert set(pipeline.text_tokens) == {"Male"} and pipeline.text_tokens is not before
    finally:
        app_module.sync_pipeline_tag_config()
    assert set(pipeline.text_tokens) == set(app_module.PROMPTS)
