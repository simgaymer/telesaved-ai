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
| proposal rejected *(new)* | Person rejected a proposed add, or kept a tag a proposal wanted to remove | negative for a rejected add; positive for a rejected removal *(proposed)* | 1.0 |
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
- *Proposed:* approving applies through the same tag-save path as a manual edit, so the labels are written consistently. A single approval writes `user_confirmed`; a batch approval writes `bulk_confirmed`.

## Tests

- Use synthetic embeddings only: generated clusters where user labels separate cleanly, plus a noisy case.
- Verify that:
  - learned agreement beats the prompt-only baseline on the clean case;
  - a tag below the evidence threshold stays prompt-only;
  - ten bulk approvals shift the model less than ten single approvals, and at least half as much;
  - `ai_inferred` labels never change the trained model;
  - overridden videos never receive proposals.
