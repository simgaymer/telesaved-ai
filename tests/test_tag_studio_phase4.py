"""AI Tag Studio phase 4: proposals reviewed in Review Studio (CAP-7, CAP-8).
Synthetic data and synthetic embeddings only."""

import numpy as np
import pytest

from telesaved import learning as ln
from tests.test_tag_studio_phase3 import DIM, TAG, _axis, _cluster, _learnable, _library, _train, studio3  # noqa: F401

T = 0.30


def _model():
    model = _train(*_library())
    assert model["status"] == "active" and model["share"] > 0
    return model


def _vec(axis):
    return (_axis(axis) / np.linalg.norm(_axis(axis))).tolist()


def _propose(model, videos, overrides=None, labels=None):
    """videos: {path: (embedding, prompt score, ai tags)}."""
    return ln.tag_proposals(
        TAG, model, list(videos), ai_tags={p: v[2] for p, v in videos.items()}, overrides=overrides or {},
        embeddings={p: v[0] for p, v in videos.items() if v[0] is not None},
        prompt_scores={p: v[1] for p, v in videos.items() if v[1] is not None}, labels=labels or {})


# ── Pure rules ────────────────────────────────────────────────────────────────

def test_proposals_are_only_what_the_learning_changes():
    model = _model()
    videos = {
        "add.mp4": (_vec(0), T - 0.005, ["Clip"]),            # looks like the tag, prompts just miss
        "remove.mp4": (_vec(1), T + 0.005, ["Clip", TAG]),    # looks unlike it, prompts just pass
        "agree.mp4": (_vec(0), 0.9, ["Clip", TAG]),           # everyone already agrees
        "rule.mp4": (_vec(0), 0.9, ["Clip"]),                 # prompts already say add: not the model's change
        "no-embedding.mp4": (None, T - 0.005, ["Clip"]),
        "no-score.mp4": (_vec(0), None, ["Clip"]),
        "short.mp4": ([1.0, 0.0], T - 0.005, ["Clip"]),       # wrong embedding size
    }
    got = {p["path"]: p for p in _propose(model, videos)}
    assert set(got) == {"add.mp4", "remove.mp4"}
    assert got["add.mp4"]["direction"] == "add" and got["add.mp4"]["score"] >= T
    assert got["remove.mp4"]["direction"] == "remove" and got["remove.mp4"]["score"] < T
    assert got["add.mp4"]["prompt_score"] == pytest.approx(T - 0.005)


def test_no_proposals_for_overridden_videos_or_against_a_persons_label():
    model = _model()
    videos = {"a.mp4": (_vec(0), T - 0.005, ["Clip"]), "b.mp4": (_vec(0), T - 0.005, ["Clip"]),
              "c.mp4": (_vec(1), T + 0.005, ["Clip", TAG]), "d.mp4": (_vec(0), T - 0.005, ["Clip"])}
    got = _propose(model, videos, overrides={"a.mp4": {"tags": ["Clip"]}},
                   labels={"b.mp4": {TAG: "user_corrected"},      # a person said no: no add
                           "c.mp4": {TAG: "bulk_confirmed"},      # a person said yes: no removal
                           "d.mp4": {TAG: "ai_inferred"}})        # the AI's own label doesn't block
    assert [p["path"] for p in got] == ["d.mp4"]


def test_a_model_without_a_share_proposes_nothing():
    model = dict(_model(), share=0.0)
    assert _propose(model, {"a.mp4": (_vec(0), T - 0.005, ["Clip"])}) == []
    assert ln.tag_proposals(TAG, None, [], ai_tags={}, overrides={}, embeddings={}, prompt_scores={},
                            labels={}) == []


@pytest.mark.parametrize("direction,approved,bulk,label", [
    ("add", True, False, "user_confirmed"), ("add", True, True, "bulk_confirmed"),
    ("add", False, False, "user_corrected"), ("add", False, True, "bulk_corrected"),
    ("remove", True, False, "user_corrected"), ("remove", True, True, "bulk_corrected"),
    ("remove", False, False, "user_confirmed"), ("remove", False, True, "bulk_confirmed"),
])
def test_each_decision_writes_the_agreed_label(direction, approved, bulk, label):
    assert ln.proposal_label(direction, approved, bulk) == label
    target, kind = ln.LABEL_TARGETS[label]
    assert kind == ("bulk" if bulk else "single")


def test_a_rejected_add_is_a_negative_at_the_next_retrain():
    embeddings, labels, prompt = _library()
    embeddings["rejected.mp4"], prompt["rejected.mp4"] = _vec(0), T - 0.005
    labels["rejected.mp4"] = {TAG: ln.proposal_label("add", False, False)}
    samples = {p: (t, w) for p, t, w, _ in ln.label_samples(TAG, labels, 0.6)}
    assert samples["rejected.mp4"] == (0, 1.0)
    assert _train(embeddings, labels, prompt)["evidence"]["single_negative"] == 41


# ── HTTP ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def studio4(app_module, studio3):
    """studio3 plus a trained-ready library; clears proposals afterwards."""
    tag = _learnable(app_module)
    app_module.TAG_THRESHOLDS[tag] = T
    app_module.TAG_WEIGHTS[tag] = 1.0
    rng = np.random.default_rng(5)
    for i, vec in enumerate(_cluster(rng, _axis(0), 30)):
        raw = T + rng.normal(0.02, 0.12)
        studio3(f"zz-p4/l/pos{i}.mp4", ["Clip"], scores={tag: raw}, embedding=vec, raw={"raw": {tag: raw}},
                label="user_added", tag=tag)
    for i, vec in enumerate(_cluster(rng, _axis(1), 30)):
        raw = T + rng.normal(-0.02, 0.12)
        studio3(f"zz-p4/l/neg{i}.mp4", ["Clip"], scores={tag: raw}, embedding=vec, raw={"raw": {tag: raw}},
                label="user_corrected", tag=tag)

    def candidate(name, axis, prompt_score, has_tag):
        ai = ["Clip", tag] if has_tag else ["Clip"]
        return studio3(f"zz-p4/c/{name}.mp4", ai, scores={tag: prompt_score}, embedding=_vec(axis),
                       raw={"raw": {tag: prompt_score}})
    yield tag, candidate
    with app_module._state.sqlite_lock, app_module._state.sqlite_connect() as conn:
        conn.execute("DELETE FROM tag_proposals")
        conn.commit()


def _items(payload):
    return {i["path"]: dict(i, direction=g["direction"], tag=g["tag"])
            for g in payload["groups"] for i in g["items"]}


async def _decide(client, h, ids, decision):
    resp = await client.post("/api/admin/review/proposals/decide", json={"ids": ids, "decision": decision}, headers=h)
    return await resp.json()


async def test_retrain_proposes_and_only_approvals_change_tags(client, make_user, headers, studio4, app_module):
    tag, candidate = studio4
    add1 = candidate("add1", 0, T - 0.005, False)
    add2 = candidate("add2", 0, T - 0.004, False)
    add3 = candidate("add3", 0, T - 0.003, False)
    rem = candidate("rem", 1, T + 0.005, True)
    person = candidate("person", 0, T - 0.005, False)
    app_module.set_manual_override(person, ["Clip"], ["Clip"])
    before = {p: list(app_module.tags[p]) for p in app_module.tags}

    h = headers(make_user("Admin"))
    res = await (await client.post("/api/admin/tag-studio/learning/retrain", headers=h)).json()
    assert res["retrained"]["proposals"] >= 4 and res["pending_proposals"] == res["retrained"]["proposals"]
    assert {p: app_module.tags[p] for p in before} == before            # retrain changes no tags

    listing = await (await client.get("/api/admin/review/proposals", headers=h)).json()
    items = _items(listing)
    assert {add1, add2, add3, rem} <= set(items) and person not in items
    assert items[add1]["direction"] == "add" and items[rem]["direction"] == "remove"
    assert listing["category"] == "Model proposal" and listing["model_version"] == 1
    studio = await (await client.get("/api/admin/review/studio", headers=h)).json()
    assert studio["categories"]["Model proposal"] == listing["count"] == studio["proposals"]["count"]

    # A single approval: the tag is added, the video becomes person-decided, full-weight label.
    one = await _decide(client, h, [items[add1]["id"]], "approve")
    assert one["applied"] == 1 and not one["bulk"]
    assert tag in app_module.get_effective_tags(add1) and app_module.get_manual_override(add1)
    assert app_module.get_tag_labels(add1)[tag] == "user_confirmed"
    assert add1 not in _items(one["proposals"])

    # A batch rejection: tags unchanged, no override, bulk-weight negatives.
    two = await _decide(client, h, [items[add2]["id"], items[add3]["id"]], "reject")
    assert two["applied"] == 2 and two["bulk"]
    for p in (add2, add3):
        assert app_module.tags[p] == ["Clip"] and not app_module.get_manual_override(p)
        assert app_module.get_tag_labels(p)[tag] == "bulk_corrected"

    # Rejecting a removal keeps the tag and counts as positive evidence.
    three = await _decide(client, h, [items[rem]["id"]], "reject")
    assert three["applied"] == 1 and tag in app_module.tags[rem]
    assert app_module.get_tag_labels(rem)[tag] == "user_confirmed"

    # A decided proposal is no longer pending.
    again = await _decide(client, h, [items[add1]["id"]], "reject")
    assert again["applied"] == 0 and again["not_found"] == 1

    # The decisions are evidence at the next retrain, and the old pending proposals are replaced.
    res2 = await (await client.post("/api/admin/tag-studio/learning/retrain", headers=h)).json()
    assert res2["retrained"]["version"] == 2
    evidence = res2["tags"][tag]["current_evidence"]
    assert evidence["single_positive"] == 30 + 2 and evidence["bulk_negative"] == 2
    pending = app_module._state.list_proposals("pending")
    assert pending and {p["model_version"] for p in pending} == {2}
    after = _items(await (await client.get("/api/admin/review/proposals", headers=h)).json())
    assert not {add1, add2, add3, rem} & set(after)                    # people already decided these


async def test_stale_and_hidden_proposals(client, make_user, headers, studio4, app_module, monkeypatch):
    tag, candidate = studio4
    fresh = candidate("fresh", 0, T - 0.005, False)
    moved = candidate("moved", 0, T - 0.004, False)
    hidden = candidate("hidden", 0, T - 0.003, False)
    h = headers(make_user("Admin"))
    await client.post("/api/admin/tag-studio/learning/retrain", headers=h)
    items = _items(await (await client.get("/api/admin/review/proposals", headers=h)).json())

    real_access = app_module.user_can_access_path
    monkeypatch.setattr(app_module, "user_can_access_path", lambda user, p: p != hidden and real_access(user, p))
    listing = _items(await (await client.get("/api/admin/review/proposals", headers=h)).json())
    assert hidden not in listing and fresh in listing

    app_module.tags[moved] = ["Clip", tag]           # the AI decision changed since: no longer applies
    res = await _decide(client, h, [items[fresh]["id"], items[moved]["id"], items[hidden]["id"]], "approve")
    assert res["applied"] == 1 and res["stale"] == 1 and res["denied"] == 1
    assert tag not in app_module.get_tag_labels(moved)                  # stale writes nothing
    assert not app_module.get_manual_override(moved)
    assert any(p["path"] == hidden for p in app_module._state.list_proposals("pending"))


async def test_decide_validates_and_needs_admin(client, make_user, headers):
    h = headers(make_user("Admin"))
    assert (await client.post("/api/admin/review/proposals/decide", json={"ids": [1], "decision": "maybe"},
                              headers=h)).status == 400
    assert (await client.post("/api/admin/review/proposals/decide", json={"ids": [], "decision": "approve"},
                              headers=h)).status == 400
    assert (await client.post("/api/admin/review/proposals/decide", json={"ids": ["x"], "decision": "approve"},
                              headers=h)).status == 400
    user = headers(make_user("Users"))
    assert (await client.get("/api/admin/review/proposals", headers=user)).status == 403
    assert (await client.post("/api/admin/review/proposals/decide", json={"ids": [1], "decision": "approve"},
                              headers=user)).status == 403
