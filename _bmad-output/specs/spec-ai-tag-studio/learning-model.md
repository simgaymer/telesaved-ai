# Learning model: evidence and rules

The rules for CAP-5 to CAP-8. A rule marked *proposed* is a team suggestion that hasn't been confirmed (see Assumptions and Open Questions in SPEC.md).

## Training data

The input is the stored per-video CLIP embedding (`embeddings_store`). Videos without an embedding are excluded from training and from proposals. The targets are label rows from people, per tag:

| Label source | Meaning | Target | Weight |
|---|---|---|---|
| `user_added` | Person added the tag | positive | 1.0 |
| `user_confirmed` | Person kept an AI tag, or approved a single proposal or suggestion | positive | 1.0 |
| `user_corrected` | Person removed an AI tag | negative | 1.0 |
| `bulk_confirmed` *(new)* | Kept or approved as part of a batch (batch proposals, Review Studio batch Accept) | positive | bulk weight, 0.5–0.67, default 0.6 |
| `bulk_added` *(new)* | Added by a batch tag action | positive | bulk weight |
| `bulk_corrected` *(new)* | Removed by a batch tag action | negative | bulk weight |
| proposal rejected *(new)* | Person rejected a proposed add, or kept a tag a proposal wanted to remove | negative for a rejected add; positive for a rejected removal | 1.0 one by one; bulk weight in a batch |
| `ai_inferred` | AI's own decision | **never used** | — |

A video with a manual override supplies labels for training but never receives proposals.

## Model

- One small linear model per tag on the stored embedding, trained with sample weights. NumPy only.
- *Proposed:* a tag gets a learned vote only once it has ≥20 positive and ≥20 negative user labels. Below that, its score stays prompt-only.
- Blend: `final = (1 − s) × prompt_score + s × learned_probability`. The share `s` grows with held-out agreement above the prompt-only baseline, and is 0 when the learned model doesn't beat the baseline. Reviews and confirmations add evidence, so the share rises as they accumulate. The exact curve from agreement gain to `s` is an implementation choice and must be capped below 1, so the prompt score always keeps a share.
- `compute_feedback_bias` keeps applying as today, inside the prompt score.
- Retraining reads only stored data and finishes in seconds to minutes. Each retrain gets a new model version.

## Agreement metric (CAP-6)

- User labels are split per tag into train and held-out sets with a fixed seed, so the number is stable between runs on the same data.
- Agreement is the share of held-out labels the blended score gets right at the tag's threshold. It is reported next to the prompt-only agreement on the same held-out set.

## Proposals (CAP-7, CAP-8)

- A proposal is keyed by video, tag, direction (add or remove), blended score and model version.
- A proposal is created when the blended selection differs from the video's current tags, the video has no manual override, and the requester's grants allow access to it.
- A retrain replaces every pending proposal from an older model version.
- Approving applies through the same tag-save path as a manual edit, so the video gets a manual override and never receives proposals again. A single approval writes `user_confirmed`; a batch approval writes `bulk_confirmed`.
- Rejecting writes a negative label for a rejected add and a positive one for a rejected removal: at full weight one by one, at the bulk weight in a batch.

## Implementation choices (Phase 3, release 4.6.0)

These fill in the points the rules above leave open.

- **Raw scores.** Each newly processed video stores an entry in the `video_raw_scores` table. It holds the per-tag raw score (CLIP mean plus YOLO adjustments), the feedback bias, and the learned score and share used at that moment. Re-applying a weight recomputes `normalize((1 − s) × normalize(raw × weight + bias) + s × learned)` from that stored entry. A weight change therefore never pulls in newer feedback or a newer model. Videos processed before 4.6.0 have no entry, so they are counted and offered the full rescore.
- **Score scale.** Prompt scores sit around the tag threshold `T`, but a probability sits around 0.5. The learned score is therefore `2 × T × p`, capped at 1.5, so that `p = 0.5` lands exactly on the threshold. `T` is the threshold at retrain time, stored with the model.
- **Model.** L2-regularized logistic regression on the standardized embedding, fitted with Newton steps in NumPy and weighted per sample.
- **Held-out split.** A label is held out when a hash of tag and path falls in a fixed 20 % bucket. The split is the same on every run and doesn't depend on library order. At least 5 held-out labels are needed before the model gets a share.
- **Prompt-only baseline.** For each held-out video, the prompt-only score comes from the stored raw entry, or for older videos from the stored score. Retraining therefore needs no CLIP run. A held-out video with neither is left out of the comparison.
- **Share curve.** `s = min(0.8, 0.8 × gain / 0.25)`, where `gain` is the learned model's held-out agreement minus the prompt-only agreement. If the blend at that share doesn't beat the prompt-only agreement, `s` is stepped down (×0.75, ×0.5, ×0.25), then set to 0. The cap of 0.8 keeps a prompt share.
- **Where the blend applies.** Newly downloaded videos use the blended score. A full rescore of existing videos uses prompt-only scores, so the only way learning changes an existing video's tags is a reviewed proposal (Phase 4, release 5.0.0). This follows the first constraint in SPEC.md.
- **Library only.** Only labels on videos still in the library count as evidence. The rows of a trashed video stay in the table and count again if the video is restored.
- **Storage.** Models live in the `learned_tag_models` table under `BASE_PATH`, so backups and restores include them. Every retrain increments the model version.
- **Bulk weight.** Stored in `settings.json` under `learning.bulk_weight`. The default is 0.6 and the allowed range 0.5–0.67.

## Tests

- Use synthetic embeddings only: generated clusters where user labels separate cleanly, plus a noisy case.
- Verify that:
  - learned agreement beats the prompt-only baseline on the clean case;
  - a tag below the evidence threshold stays prompt-only;
  - ten bulk approvals shift the model less than ten single approvals, and at least half as much;
  - `ai_inferred` labels never change the trained model;
  - overridden videos never receive proposals.
