# Brownfield: tagging as it works today

These are code facts as of v4.5.18 (`main` at `02d683a`). Line numbers will drift, so search for the named function.

## Scoring pipeline: `fused_tag` in `telesaved/pipeline.py`

- `compute_embedding` (≈510–519) produces the normalized mean of the CLIP image embeddings across sampled frames, 512 floats. It is saved per video in `embeddings_store`. `telesaved/sources.py` (≈794) can store `None` when tagging fails.
- Prompts are a hard-coded `PROMPTS` dict of tag → phrases (`app.py` ≈541), converted to CLIP tokens once at startup (`pipeline.py` ≈99–102). A raw score exists only for tags in `PROMPTS`, so **custom tags are never AI-scored** (CAP-15).
- The raw score per tag is the mean CLIP image-to-text similarity over frames (≈559–569), plus YOLO people-count bumps (≈570–585).
- Final score (≈587–593): `normalize_score(raw * TAG_WEIGHTS[tag] + feedback_bias[tag])`. **Only this final score is stored** (`scores_store`). Raw scores are discarded.
- Selection (≈599–611): a tag is selected when its final score ≥ `TAG_THRESHOLDS[tag]` (default 0.22). `Clip` and `Movie` are forced from duration (299 s / 300 s), and an empty selection falls back to `Clip`.
- Selected tags are written as `ai_inferred` label rows (`write_ai_tag_labels`).

Consequence: a threshold change can be re-applied from `scores_store`. A weight change cannot, without raw scores or a full rescan.

## Feedback learning today: `compute_feedback_bias` in `app.py` (≈1909)

- Counts tag adds and removals across `feedback_data["history"]` and sets `bias = clamp(net × 0.01, ±0.08)`.
- History is trimmed to 500 entries in `set_manual_override` (≈1901).
- Applied only inside `fused_tag`, so existing videos are affected only when reprocessed. The bias is folded into the stored score, so it can't be shown separately.

## Labels: `video_tag_labels` (`telesaved/state.py`)

- Valid sources: `ai_inferred`, `user_confirmed`, `user_corrected`, `user_added` (`VALID_LABEL_SOURCES`).
- Tag save (`app.py` ≈8091–8105):
  - `user_added` is written for tags the user added.
  - `user_confirmed` is written for kept tags that were `ai_inferred`.
  - `user_corrected` is written for removed tags **only if** the prior label was `ai_inferred`.
- Approving a suggestion writes `user_confirmed` for its video.
- **Review Studio writes no labels.** Single Accept (`api_review_accept`, ≈8237) and `apply_review_studio_batch` (≈3298) only call `set_manual_override`, which adds a history entry. That entry feeds the feedback bias but never reaches `video_tag_labels` (CAP-14).
- `GET /api/tags/labels/export` has never been used, so legacy migration (CAP-12) matters only for learning.
- Tags from before 4.5.0 have no label rows, so removing one records no negative label. `POST /api/tags/migrate-labels` backfills them as `ai_inferred`.
- `GET /api/tags/labels/export` exports the rows.

## Manual overrides

- `feedback_data["manual_overrides"][path]` stores `{tags, edited_at, original_tags}`. `get_effective_tags` returns the override's tags when one exists.

## Existing routes the studio can use

| Route | Behaviour today |
|---|---|
| `GET /api/tags` | Predefined, system and custom tags, plus metadata. |
| `POST /api/tags` | Creates a custom tag with label, group, color, locked and hidden. Returns 409 on a duplicate. |
| `POST /api/tags/metadata` | Updates label, group, color, locked and hidden for existing tags. |
| `DELETE /api/tags/{tag}` | Custom tags only. `remove=1` (the default) strips the tag from every video and every override. Writes the audit log. |
| `POST /api/tags/suggest`, `GET /api/tags/suggestions` | Suggestion queue. |
| `POST /api/tags/suggestions/{id}/approve` | Optional `merge_into`, honored only if it names an existing tag. Otherwise it silently approves the original as a new tag (≈6639). |
| `POST /api/tags/suggestions/{id}/reject` | Marks rejected. |
| `POST /api/tags/migrate-labels` | Legacy label backfill. Returns `labels_written`, which the UI discards. |
| `GET/POST /api/tags/mappings` | Display mappings. Requires `tags.manage`. POST replaces the whole object. |
| `GET/POST /api/admin/scoring`, `POST /api/admin/scoring/reset` | Weights (0.1–3.0), thresholds (0–1.5), bias, NudeNet threshold. |
| `POST /api/admin/reprocess-all` | Full rescan of every video (`reprocess_all_files_job`); hours on a real library. |
| `apply_review_studio_batch` | Batch accept, add_tags, set_tags and remove_tags for Review Studio. |

## UI defects to fix along the way (`frontend/index.html`, `AdminTagManagement`)

- Merge uses `window.prompt` with free text, and a typo approves the suggestion as a new tag.
- The mappings textarea uses the one-line `field` class, which fixes its height at 38px. The invalid-JSON branch compares `e.message === "Unexpected token"`, which never matches, so it's dead code.
- Migration discards the backend's counts, and suggestion rows show a bare path.
- `AdminScoring` is a separate screen that edits the same weights and thresholds.
