"""persist_state_to_sqlite must not drop per-row columns it does not own.

ai_signals (schema v2) and audio_language (schema v3) are written per video by
save_ai_signals / save_audio_language; a full save_state() must keep them.
Synthetic paths only; the DB lives in the per-session temp dir from conftest.
"""

import pytest

PREFIX = "zz-synth-persist/"


@pytest.fixture
def state(app_module):
    st = app_module._state
    added = []

    def add(rel_path, tag_list=("synthtag",)):
        st.tags[rel_path] = list(tag_list)
        st.scores_store[rel_path] = {t: 0.5 for t in tag_list}
        st.metadata_store[rel_path] = {"title": "synthetic"}
        added.append(rel_path)
        return rel_path

    st.add_video = add
    yield st
    for rel_path in added:
        for store in (st.tags, st.scores_store, st.embeddings_store, st.metadata_store):
            store.pop(rel_path, None)
    getattr(st, "_pending_row_columns", {}).clear()
    st.save_state()
    del st.add_video


def _row(st, rel_path):
    with st.sqlite_connect() as conn:
        return conn.execute("SELECT * FROM videos WHERE path = ?", (rel_path,)).fetchone()


def test_ai_signals_survive_save_state(state):
    path = state.add_video(PREFIX + "signals.mp4")
    state.save_state()
    signals = {"scene_composition": "solo", "performer_presentations": ["synthetic"]}
    state.save_ai_signals(path, signals)
    assert state.get_ai_signals(path) == signals

    state.save_state()

    assert state.get_ai_signals(path) == signals


def test_audio_language_survives_save_state(state):
    path = state.add_video(PREFIX + "lang.mp4")
    state.save_state()
    state.save_audio_language(path, "es")

    state.save_state()

    assert state.get_audio_language(path) == "es"


def test_ai_signals_saved_before_row_exists(state):
    # fused_tag() classifies a new video before it is in `tags` or the DB.
    path = PREFIX + "new.mp4"
    signals = {"scene_composition": "group"}
    state.save_ai_signals(path, signals)
    assert state.get_ai_signals(path) == signals
    assert _row(state, path) is None, "no stub row before the video is in the library"

    state.add_video(path)
    state.save_state()

    assert state.get_ai_signals(path) == signals
    assert path not in getattr(state, "_pending_row_columns", {})


def test_pending_values_for_videos_never_added_are_not_written(state):
    path = PREFIX + "abandoned.mp4"
    state.save_ai_signals(path, {"scene_composition": "solo"})
    state.save_state()
    assert _row(state, path) is None


def test_save_state_updates_owned_columns_and_deletes_removed_paths(state):
    keep = state.add_video(PREFIX + "keep.mp4", ("alpha",))
    gone = state.add_video(PREFIX + "gone.mp4", ("beta",))
    state.save_state()
    state.save_ai_signals(keep, {"scene_composition": "solo"})
    state.save_audio_language(keep, "fr")

    state.tags[keep] = ["alpha", "gamma"]
    state.tags.pop(gone)
    state.save_state()

    row = _row(state, keep)
    assert state.sqlite_json_load(row["tags_json"], []) == ["alpha", "gamma"]
    assert row["audio_language"] == "fr"
    assert state.get_ai_signals(keep) == {"scene_composition": "solo"}
    assert _row(state, gone) is None


def test_clearing_ai_signals_still_works(state):
    path = state.add_video(PREFIX + "clear.mp4")
    state.save_state()
    state.save_ai_signals(path, {"scene_composition": "solo"})
    state.save_ai_signals(path, None)
    state.save_state()
    assert state.get_ai_signals(path) is None
