---
id: SPEC-ai-tag-studio
final_release: 5.0.0
companions:
  - brownfield.md
  - learning-model.md
  - phases.md
  - ../../../CLAUDE.md
sources: []
---

> **Canonical contract.** This SPEC and the files in `companions:` are the complete, preservation-validated contract for what to build, test, and validate. Source documents listed in frontmatter are for traceability — consult them only if you need narrative rationale or prose color this contract intentionally omits.

# AI Tag Studio

## Why

Tagging is the core of TeleSaved-AI, but the Tag Management page can't show or steer it. It shows a suggestion queue, a raw JSON mappings box and a one-time migration button. It never calls the backend's tag create, edit or delete routes. Nothing on screen shows how many videos carry a tag, how confident the AI was, or whether manual corrections changed anything. Those corrections barely teach the AI: a nudge of at most ±0.08, taken from the last 500 edits, applied only when a video is next tagged. The admin and owner of the library wants one place to see what the AI decided and why, to tune it, and to make their corrections genuinely train it. It must not take control of the library away from them.

## Capabilities

- **CAP-1**
  - **intent:** An admin sees every tag in one table with its video count split into AI-decided and person-decided, its confidence distribution, weight, threshold, and current feedback influence.
  - **success:** On a synthetic library, each row's counts equal a direct count of effective tags and overrides, and its distribution matches the stored scores for that tag.
- **CAP-2**
  - **intent:** An admin opens a tag and sees its videos sorted by confidence, with those nearest the threshold easy to find.
  - **success:** The drill-down lists exactly the videos the requester may access, ordered by that tag's stored score.
- **CAP-3**
  - **intent:** An admin moves a tag's threshold and sees how many videos would gain and lose the tag before committing. Applying re-tags the whole library from stored scores.
  - **success:** The preview counts equal the actual changes after apply. Applying finishes without re-reading frames, and no manually overridden video changes.
- **CAP-4**
  - **intent:** An admin changes a tag's weight and is told honestly which videos re-apply instantly and which need a full rescore, with an estimate for the latter.
  - **success:** Videos with stored raw scores re-tag instantly after a weight change. Those without are counted and offered a tracked full-rescore job. Newly processed videos store raw scores.
- **CAP-5**
  - **intent:** The AI learns from people's tag decisions on each tag and uses what it learned in that tag's score once it has enough evidence.
  - **success:** With synthetic embeddings where user labels separate cleanly, retraining raises agreement on held-out labels above the prompt-only baseline. A tag below minimum evidence keeps its prompt-only score.
- **CAP-6**
  - **intent:** An admin sees, per tag, what the AI learned from: one-by-one edits, bulk approvals and the weight they carry, and agreement on held-out edits.
  - **success:** The shown figures equal those computed from the label store for that tag at the last retrain.
- **CAP-7**
  - **intent:** Retraining produces proposed tag changes that a person reviews in Review Studio. They are grouped per tag and direction, can be approved as a batch with individual videos unticked, and are replaced when the model is retrained.
  - **success:** After retrain, the only changes to tags are the proposals people approve. Proposals from an older model version no longer appear.
- **CAP-8**
  - **intent:** Review decisions on proposals become training evidence. A single approval counts fully, a bulk approval counts at the configured bulk weight, and a rejection counts as a negative.
  - **success:** Ten bulk approvals move a tag's model less than ten single approvals and at least half as much. A rejected proposal appears as a negative label at the next retrain.
- **CAP-9**
  - **intent:** An admin creates tags, edits their label, group, color, hidden and locked state, and deletes custom tags after seeing how many videos the delete affects.
  - **success:** Each action round-trips through the existing tag routes. A delete shows the affected-video count before confirmation.
- **CAP-10**
  - **intent:** An admin works through tag suggestions from a pending-count badge, sees the suggested video, and merges a suggestion only into an existing tag.
  - **success:** Merging into a tag that doesn't exist is impossible from the UI, so a typo can no longer approve the suggestion as a new tag.
- **CAP-11**
  - **intent:** An admin edits display mappings with validation, and invalid input is rejected with a clear error.
  - **success:** Malformed input never reaches `POST /api/tags/mappings`, and a valid edit round-trips unchanged.
- **CAP-12**
  - **intent:** An admin prepares a legacy library for learning in one step that shows how many legacy tags will be labeled and how many were.
  - **success:** After the step, every legacy tag has a label row, and the counts shown match the rows written.
- **CAP-13**
  - **intent:** Weights and thresholds are edited only in the studio.
  - **success:** The separate Scoring screen is removed or redirects to the studio. No other UI writes weights or thresholds.
- **CAP-14**
  - **intent:** Tag decisions made in Review Studio become training evidence, just like tag edits on a video's page.
  - **success:** After a single Accept or tag edit in Review Studio, the label rows equal those the item tag save would write for the same change. A batch action writes bulk-weighted labels for every affected video. Today neither path writes any labels.
- **CAP-15**
  - **intent:** An admin edits the prompt phrases the AI uses to recognize a tag, including giving prompts to custom tags so the AI can score them. They see an estimate of the effect on the library before rescoring.
  - **success:** A newly processed video is scored with the edited prompts without an app restart. A custom tag given prompts gets AI scores on newly processed videos. The library estimate is labeled approximate, and running a rescore produces the exact effect.

## Constraints

- Learned tag changes are never applied automatically, only through reviewed proposals (CAP-7).
- Training uses only labels from people, never `ai_inferred` labels. Learning from its own output would reinforce its mistakes.
- Manual overrides always win. Threshold apply, weight re-apply, retraining and proposals never change a video with a manual override.
- Bulk approval weight is configurable within 0.5–0.67 of a single approval, default 0.6.
- The learned score's share of the blend grows only as the learned model's held-out agreement improves on the prompt-only baseline. If it doesn't beat the baseline, its share is zero. The existing feedback bias keeps applying alongside it.
- No new third-party Python dependency for learning; NumPy is already in the runtime. Any new import, packaged file or data file follows the `CLAUDE.md` package-builder rules. Learned models and proposals are data and live under `BASE_PATH`, not next to `app.py`.
- Drill-downs, previews, counts shown to a user, and proposals respect per-source access grants.
- Tests use synthetic data only, never data, files or visuals from a live instance. Learning tests use synthetic embeddings.
- A prompt edit never changes existing videos' tags by itself. Existing videos change only through threshold apply, rescore or reviewed proposals. The estimate from stored embeddings is labeled approximate: it scores each video's mean embedding instead of averaging per frame, and it leaves out the YOLO adjustments.
- The two reprocess speeds are labeled honestly. The full rescore runs as a tracked job and is never triggered by a threshold change.

## Non-goals

- Applying learned tag changes without review.
- Fine-tuning CLIP, GPU training, or adding an ML framework.
- A second review screen; proposals use Review Studio.
- Changing how videos are downloaded or how frames are extracted.

## Success signal

- On a synthetic library, an admin:
  - opens AI Tag Studio and sees per-tag counts and confidence;
  - drags one threshold, sees "+N gain, −M lose", applies it, and watches the library re-tag in seconds with every manual override untouched.
- After a batch of synthetic user edits, retraining fills Review Studio with grouped proposals. Approving and rejecting them changes that tag's held-out agreement at the next retrain.

## Release

The spec is complete when version **5.0.0** ships. That release carries Phase 4 and every capability above. Phases 1–3 ship as 4.x releases first. `phases.md` maps each phase to its release.

## Assumptions

- Minimum evidence before a tag's learned model gets a vote is 20 positive and 20 negative user labels. The team proposed this; you haven't confirmed it.
- Existing route permissions are reused: `tags.manage` for tag edits, while scoring and reprocessing keep their current permissions.
- Rejecting a proposed *removal* counts as a positive label for that tag. *(Confirmed 2026-12-09.)*
- Approving a proposal applies through the same tag-save path as a manual edit, so the labels are written consistently and the video becomes person-decided. *(Confirmed 2026-12-09.)*
- A batch rejection counts at the bulk weight, like a batch approval. *(Decided 2026-12-09.)*
- Prompt edits are audit-logged, and each tag's prompts can be restored to their defaults.
