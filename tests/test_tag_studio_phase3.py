"""AI Tag Studio phase 3: raw scores with instant weight re-apply, and the learned per-tag model.
Synthetic data and synthetic embeddings only."""

from urllib.parse import quote

import numpy as np
import pytest

from telesaved import learning as ln
from telesaved import tag_studio as ts

DIM = 16
TAG = "Cat"


def _cluster(rng, center, n, noise=0.35):
    out = []
    for _ in range(n):
        v = np.asarray(center, dtype="float64") + rng.normal(0, noise, DIM)
        out.append((v / np.linalg.norm(v)).tolist())
    return out


def _axis(i):
    v = np.zeros(DIM)
    v[i] = 1.0
    return v


def _library(n_pos=40, n_neg=40, seed=1, prompt_noise=0.12, source_pos="user_added", source_neg="user_corrected"):
    """Positives point along axis 0, negatives along axis 1. Prompt scores are noisy around the
    threshold, so prompts alone get roughly two thirds right."""
    rng = np.random.default_rng(seed)
    embeddings, labels, prompt = {}, {}, {}
    for i, vec in enumerate(_cluster(rng, _axis(0), n_pos)):
        path = f"pos/{i}.mp4"
        embeddings[path], labels[path] = vec, {TAG: source_pos}
        prompt[path] = 0.30 + rng.normal(0.03, prompt_noise)
    for i, vec in enumerate(_cluster(rng, _axis(1), n_neg)):
        path = f"neg/{i}.mp4"
        embeddings[path], labels[path] = vec, {TAG: source_neg}
        prompt[path] = 0.30 + rng.normal(-0.03, prompt_noise)
    return embeddings, labels, prompt


def _train(embeddings, labels, prompt, bulk_weight=0.6, threshold=0.30):
    return ln.train_tag(TAG, labels=labels, embeddings=embeddings, prompt_scores=prompt, threshold=threshold,
                        bulk_weight=bulk_weight, version=1, trained_at="2026-11-30T10:00:00")


# ── Learning (CAP-5, CAP-6) ───────────────────────────────────────────────────

def test_learned_model_beats_prompts_on_a_clean_case():
    model = _train(*_library())
    assert model["status"] == "active"
    agreement = model["agreement"]
    assert agreement["learned"] > agreement["prompt"]
    assert agreement["blended"] > agreement["prompt"]
    assert 0 < model["share"] <= ln.SHARE_CAP
    assert model["held_out"] >= ln.MIN_HELD_OUT
    assert model["trained_on"] + model["held_out"] == 80


def test_a_tag_below_minimum_evidence_stays_prompt_only():
    model = _train(*_library(n_pos=ln.MIN_POSITIVE - 1))
    assert model["status"] == "needs_evidence" and model["share"] == 0.0
    assert model["needs"] == {"positive": 1, "negative": 0}
    assert "coef" not in model
    assert ln.active_models({TAG: model}) == {}


def test_no_gain_over_perfect_prompts_means_no_share():
    embeddings, labels, _ = _library()
    perfect = {p: (0.9 if labels[p][TAG] == "user_added" else 0.0) for p in labels}
    model = _train(embeddings, labels, perfect)
    assert model["agreement"]["prompt"] == 1.0
    assert model["status"] == "no_gain" and model["share"] == 0.0


def test_ai_inferred_labels_never_change_the_model():
    embeddings, labels, prompt = _library()
    base = _train(embeddings, labels, prompt)
    rng = np.random.default_rng(9)
    for i, vec in enumerate(_cluster(rng, _axis(2), 30)):
        path = f"ai/{i}.mp4"
        embeddings[path], labels[path], prompt[path] = vec, {TAG: "ai_inferred"}, 0.9
    again = _train(embeddings, labels, prompt)
    assert again["coef"] == base["coef"] and again["intercept"] == base["intercept"]
    assert again["evidence"] == base["evidence"]


def test_ten_bulk_approvals_move_the_model_less_than_ten_single_ones_but_at_least_half():
    embeddings, labels, prompt = _library(n_pos=30, n_neg=30)
    base = _train(embeddings, labels, prompt)
    rng = np.random.default_rng(3)
    extra = _cluster(rng, _axis(3), 10)
    probe = (np.mean(extra, axis=0) / np.linalg.norm(np.mean(extra, axis=0))).tolist()

    def logit(model):
        p = ln.probability(model, probe)
        return np.log(p / (1 - p))

    def with_extra(source):
        emb, lab = dict(embeddings), dict(labels)
        for i, vec in enumerate(extra):
            emb[f"extra/{i}.mp4"], lab[f"extra/{i}.mp4"] = vec, {TAG: source}
        return _train(emb, lab, prompt)

    # Use the same train/held-out split for both runs: count the shift on the trained models.
    single = logit(with_extra("user_confirmed")) - logit(base)
    bulk = logit(with_extra("bulk_confirmed")) - logit(base)
    assert single > 0 and bulk > 0
    assert bulk < single
    assert bulk >= 0.5 * single


def test_evidence_counts_split_single_and_bulk_with_the_bulk_weight():
    labels = {"a": {TAG: "user_added"}, "b": {TAG: "bulk_confirmed"}, "c": {TAG: "bulk_corrected"},
              "d": {TAG: "user_corrected"}, "e": {TAG: "ai_inferred"}, "f": {"Dog": "user_added"}}
    counts = ln.evidence_counts(ln.label_samples(TAG, labels, 0.6))
    assert counts["positive"] == 2 and counts["negative"] == 2
    assert counts["single_positive"] == 1 and counts["bulk_positive"] == 1
    assert counts["single_negative"] == 1 and counts["bulk_negative"] == 1
    assert counts["positive_weight"] == 1.6 and counts["negative_weight"] == 1.6


def test_held_out_split_is_fixed_and_about_a_fifth():
    paths = [f"v/{i}.mp4" for i in range(2000)]
    first = [ln.is_held_out(p, TAG) for p in paths]
    assert first == [ln.is_held_out(p, TAG) for p in paths]
    assert 0.15 < sum(first) / len(first) < 0.25


def test_share_grows_with_gain_is_capped_and_steps_down():
    assert ln.choose_share(0.7, 0.7, lambda s: 0.9) == (0.0, 0.7)
    share, _ = ln.choose_share(0.6, 0.9, lambda s: 0.95)
    assert share == ln.SHARE_CAP                         # a 0.3 gain is past FULL_GAIN
    small, _ = ln.choose_share(0.6, 0.65, lambda s: 0.7)
    assert 0 < small < share
    # The blend only beats the prompts at a lower share: step down to it.
    stepped, blended = ln.choose_share(0.6, 0.9, lambda s: 0.7 if s <= 0.4 else 0.5)
    assert stepped == pytest.approx(0.4) and blended == 0.7
    assert ln.choose_share(0.6, 0.9, lambda s: 0.6) == (0.0, 0.6)


def test_learned_score_puts_even_odds_on_the_threshold():
    model = {"mean": [0.0] * DIM, "scale": [1.0] * DIM, "coef": [0.0] * DIM, "intercept": 0.0, "threshold": 0.3}
    assert ln.learned_score(model, [0.5] * DIM) == pytest.approx(0.3)


def test_bulk_weight_range():
    assert ln.clean_bulk_weight(0.6) == 0.6
    for bad in (0.49, 0.68, "x"):
        with pytest.raises((ValueError, TypeError)):
            ln.clean_bulk_weight(bad)


# ── Scores from raw scores (CAP-4) ────────────────────────────────────────────

def test_score_from_entry_reproduces_the_stored_score_and_only_changes_the_weight():
    entry = {"raw": {TAG: 0.25, "Dog": 0.1}, "bias": {TAG: 0.02}, "learned": {TAG: [0.6, 0.5]}}
    stored = ts.blended_score(0.25, 1.2, 0.02, [0.6, 0.5])
    assert ts.score_from_entry(entry, TAG, 1.2) == stored
    assert ts.score_from_entry(entry, TAG, 1.2) == pytest.approx(0.5 * (0.25 * 1.2 + 0.02) + 0.5 * 0.6)
    assert ts.prompt_score_from_entry(entry, TAG, 1.2) == pytest.approx(0.25 * 1.2 + 0.02)
    assert ts.score_from_entry(entry, "Dog", 2.0) == pytest.approx(0.2)
    assert ts.score_from_entry(entry, "Fox", 1.0) is None
    assert ts.score_from_entry(None, TAG, 1.0) is None
    assert ts.blended_score(5.0, 1.0) == ts.SCORE_MAX and ts.blended_score(-1, 1.0) == 0.0


def test_weight_changes_rescore_raw_videos_and_count_the_rest():
    raw = {"up": {"raw": {TAG: 0.2}}, "down": {"raw": {TAG: 0.35}}, "person": {"raw": {TAG: 0.2}},
           "other": {"raw": {"Dog": 0.5}}}
    ai = {"up": [], "down": [TAG], "person": [], "other": [], "legacy": [TAG]}
    plan = ts.weight_changes(TAG, 1.6, 0.30, list(ai), ai_tags=ai, overrides={"person": {"tags": []}},
                             raw_entries=raw)
    assert plan["instant"] == 3 and plan["needs_rescore"] == 2      # "other" has no raw score for the tag
    assert plan["gain"] == ["up"] and plan["lose"] == []
    assert plan["person_kept"] == 1
    assert plan["scores"]["up"] == pytest.approx(0.32)
    lower = ts.weight_changes(TAG, 0.5, 0.30, list(ai), ai_tags=ai, overrides={}, raw_entries=raw)
    assert lower["lose"] == ["down"]


# ── HTTP ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def studio3(app_module):
    """Synthetic videos with raw entries and labels, and restoration of every value the tests touch."""
    state = app_module._state
    added = []
    saved = (dict(app_module.TAG_THRESHOLDS), dict(app_module.TAG_WEIGHTS),
             dict(app_module.settings_data.get("learning") or {}))

    def _add(rel_path, ai_tags, scores=None, embedding=None, raw=None, label=None, tag=None):
        app_module.tags[rel_path] = list(ai_tags)
        if scores:
            app_module.scores_store[rel_path] = dict(scores)
        if embedding is not None:
            app_module.embeddings_store[rel_path] = list(embedding)
        if raw is not None:
            state.save_raw_scores(rel_path, raw)
        app_module.write_ai_tag_labels(rel_path, ai_tags)
        if label:
            app_module.write_tag_label(rel_path, tag, label)
        added.append(rel_path)
        return rel_path

    yield _add
    for rel_path in added:
        for store in (app_module.tags, app_module.scores_store, app_module.embeddings_store, app_module.metadata_store):
            store.pop(rel_path, None)
        state.delete_raw_scores(rel_path)
        app_module.feedback_data.get("manual_overrides", {}).pop(rel_path, None)
        with state.sqlite_lock, state.sqlite_connect() as conn:
            conn.execute("DELETE FROM video_tag_labels WHERE path = ?", (rel_path,))
            conn.commit()
    app_module.TAG_THRESHOLDS.clear(); app_module.TAG_THRESHOLDS.update(saved[0])
    app_module.TAG_WEIGHTS.clear(); app_module.TAG_WEIGHTS.update(saved[1])
    app_module.settings_data["learning"] = saved[2]
    state.replace_learned_models({}, 0, "")
    app_module.sync_pipeline_tag_config()
    app_module.save_settings()


def _learnable(app_module):
    return next(t for t in app_module.SYSTEM_TAGS if t in app_module.PROMPTS and t not in ts.DURATION_TAGS)


def _url(tag, suffix):
    return f"/api/admin/tag-studio/tags/{quote(tag)}/{suffix}"


async def test_raw_scores_persist_rename_and_delete(app_module, studio3):
    state = app_module._state
    path = studio3("zz-p3/raw.mp4", ["Clip"], raw={"raw": {"X": 0.1}, "bias": {}, "learned": {}})
    assert state.load_raw_scores()[path]["raw"] == {"X": 0.1}
    state.rename_raw_scores(path, "zz-p3/raw-renamed.mp4")
    loaded = state.load_raw_scores()
    assert path not in loaded and loaded["zz-p3/raw-renamed.mp4"]["raw"] == {"X": 0.1}
    assert "zz-p3/raw-renamed.mp4" in app_module.raw_scores_store
    state.delete_raw_scores("zz-p3/raw-renamed.mp4")
    assert "zz-p3/raw-renamed.mp4" not in state.load_raw_scores()


async def test_weight_preview_equals_apply_from_raw_scores(client, make_user, headers, studio3, app_module, monkeypatch):
    tag = _learnable(app_module)
    app_module.TAG_THRESHOLDS[tag] = 0.30
    app_module.TAG_WEIGHTS[tag] = 1.0
    up = studio3("zz-p3/up.mp4", ["Clip"], scores={tag: 0.2}, raw={"raw": {tag: 0.2}})
    down = studio3("zz-p3/down.mp4", ["Clip", tag], scores={tag: 0.35}, raw={"raw": {tag: 0.35}})
    person = studio3("zz-p3/person.mp4", ["Clip"], scores={tag: 0.2}, raw={"raw": {tag: 0.2}})
    legacy = studio3("zz-p3/legacy.mp4", ["Clip"], scores={tag: 0.1})
    app_module.feedback_data.setdefault("manual_overrides", {})[person] = {"tags": ["Clip"], "original_tags": ["Clip"]}

    def _no_frames(*a, **k):
        raise AssertionError("weight re-apply must not read frames")
    monkeypatch.setattr(app_module._pipeline, "extract_frames", _no_frames)
    monkeypatch.setattr(app_module._pipeline, "fused_tag", _no_frames)

    h = headers(make_user("Admin"))
    prev = await (await client.post(_url(tag, "weight/preview"), json={"weight": 1.6}, headers=h)).json()
    assert prev["ok"] and prev["gain"] == 2 - 1 and prev["lose"] == 0 and prev["person_kept"] == 1
    assert prev["instant"] >= 3 and prev["needs_rescore"] >= 1
    assert prev["gain_sample"][0]["path"] == up and prev["gain_sample"][0]["score"] == pytest.approx(0.32)

    res = await (await client.post(_url(tag, "weight"), json={"weight": 1.6}, headers=h)).json()
    assert res["ok"] and res["gained"] == prev["gain"] and res["lost"] == prev["lose"]
    assert res["instant"] == prev["instant"] and res["needs_rescore"] == prev["needs_rescore"]
    assert tag in app_module.tags[up] and tag in app_module.tags[down]
    assert app_module.scores_store[up][tag] == pytest.approx(0.32)
    assert app_module.scores_store[legacy][tag] == 0.1                 # no raw score: unchanged
    assert app_module.get_effective_tags(person) == ["Clip"]           # a person decided
    assert app_module.TAG_WEIGHTS[tag] == 1.6

    # Back to the old weight: the scores return exactly.
    await client.post(_url(tag, "weight"), json={"weight": 1.0}, headers=h)
    assert app_module.scores_store[up][tag] == pytest.approx(0.2)
    assert tag not in app_module.tags[up]


async def test_weight_apply_refused_while_a_rescore_runs(client, make_user, headers, studio3, app_module, monkeypatch):
    tag = _learnable(app_module)
    monkeypatch.setitem(app_module.bulk_job, "running", True)
    h = headers(make_user("Admin"))
    resp = await client.post(_url(tag, "weight"), json={"weight": 1.2}, headers=h)
    assert resp.status == 409
    bad = await client.post(_url("Clip", "weight/preview"), json={"weight": 1.2}, headers=h)
    assert bad.status == 400


async def test_retrain_learns_reports_stats_and_changes_no_existing_tags(client, make_user, headers, studio3,
                                                                       app_module):
    tag = _learnable(app_module)
    app_module.TAG_THRESHOLDS[tag] = 0.30
    app_module.TAG_WEIGHTS[tag] = 1.0
    rng = np.random.default_rng(5)
    paths = []
    for i, vec in enumerate(_cluster(rng, _axis(0), 30)):
        raw = 0.30 + rng.normal(0.02, 0.12)
        source = "user_added" if i % 3 else "bulk_confirmed"
        paths.append(studio3(f"zz-p3/l/pos{i}.mp4", ["Clip"], scores={tag: raw}, embedding=vec,
                             raw={"raw": {tag: raw}}, label=source, tag=tag))
    for i, vec in enumerate(_cluster(rng, _axis(1), 30)):
        raw = 0.30 + rng.normal(-0.02, 0.12)
        paths.append(studio3(f"zz-p3/l/neg{i}.mp4", ["Clip"], scores={tag: raw}, embedding=vec,
                             raw={"raw": {tag: raw}}, label="user_corrected", tag=tag))
    before = {p: list(app_module.tags[p]) for p in paths}
    scores_before = {p: dict(app_module.scores_store[p]) for p in paths}

    h = headers(make_user("Admin"))
    res = await (await client.post("/api/admin/tag-studio/learning/retrain", headers=h)).json()
    assert res["ok"] and res["retrained"]["version"] == 1
    model = res["tags"][tag]["model"]
    assert model["status"] == "active" and model["share"] > 0
    assert model["agreement"]["blended"] > model["agreement"]["prompt"]
    # CAP-6: the figures equal those computed from the label store at retrain.
    expected = ln.evidence_counts(ln.label_samples(tag, app_module._library_labels(), 0.6))
    assert model["evidence"] == expected
    assert expected["bulk_positive"] == 10 and expected["single_positive"] == 20 and expected["negative"] == 30
    assert res["tags"][tag]["current_evidence"] == expected
    # Retraining reads stored data only: no existing video's tags or scores change.
    assert {p: app_module.tags[p] for p in paths} == before
    assert {p: app_module.scores_store[p] for p in paths} == scores_before
    # The model is stored and used for newly downloaded videos.
    assert tag in app_module._state.load_learned_models()
    assert tag in app_module._pipeline.learned_models

    one = await (await client.get(_url(tag, "learning"), headers=h)).json()
    assert one["ok"] and one["model"]["version"] == 1 and one["model_version"] == 1
    overview = await (await client.get("/api/admin/tag-studio/overview", headers=h)).json()
    row = next(r for r in overview["tags"] if r["tag"] == tag)
    assert row["learning"]["status"] == "active" and overview["model_version"] == 1
    assert overview["raw_scores"] >= 60

    again = await (await client.post("/api/admin/tag-studio/learning/retrain", headers=h)).json()
    assert again["retrained"]["version"] == 2

    # A video that left the library is no longer evidence.
    app_module.tags.pop(paths[-1])
    gone = await (await client.get(_url(tag, "learning"), headers=h)).json()
    assert gone["current_evidence"]["negative"] == expected["negative"] - 1


async def test_bulk_weight_setting_is_validated(client, make_user, headers, studio3):
    h = headers(make_user("Admin"))
    bad = await client.post("/api/admin/tag-studio/learning/settings", json={"bulk_weight": 0.9}, headers=h)
    assert bad.status == 400
    ok = await (await client.post("/api/admin/tag-studio/learning/settings", json={"bulk_weight": 0.55},
                                  headers=h)).json()
    assert ok["ok"] and ok["bulk_weight"] == 0.55 and ok["bulk_weight_range"] == [0.5, 0.67]


async def test_learning_routes_need_admin(client, make_user, headers):
    h = headers(make_user("Users"))
    assert (await client.get("/api/admin/tag-studio/learning", headers=h)).status == 403
    assert (await client.post("/api/admin/tag-studio/learning/retrain", headers=h)).status == 403


def test_rescore_of_an_existing_video_stays_prompt_only(app_module, monkeypatch):
    calls = []

    def _fake(path, rel_path=None, use_learned=True):
        calls.append(use_learned)
        return ["Clip"], {"Clip": 1.0}, [0.0] * DIM
    monkeypatch.setattr(app_module._pipeline, "fused_tag", _fake)
    monkeypatch.setattr(app_module._pipeline, "find_existing_file", lambda rel: "/x/" + rel)
    monkeypatch.setattr(app_module._pipeline, "build_faiss_index", lambda: (None, []))
    monkeypatch.setitem(app_module._pipeline._cfg, "save_state", lambda: None)
    rel = "zz-p3/rescore.mp4"
    try:
        app_module._pipeline.reprocess_file(rel)
    finally:
        for store in (app_module.tags, app_module.scores_store, app_module.embeddings_store):
            store.pop(rel, None)
    assert calls == [False]


def test_set_learned_models_keeps_only_models_with_a_share(app_module):
    try:
        app_module._pipeline.set_learned_models({"A": {"share": 0.4, "coef": [1.0]}, "B": {"share": 0.0, "coef": [1.0]},
                                                 "C": {"share": 0.5}})
        assert set(app_module._pipeline.learned_models) == {"A"}
    finally:
        app_module._pipeline.set_learned_models({})
