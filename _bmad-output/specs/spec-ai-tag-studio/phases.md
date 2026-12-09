# Delivery phases

Each phase ships on its own and is useful by itself. A later phase never needs an earlier one reworked.

**The final release of this spec is version 5.0.0, now shipped.** It ships Phase 4 and completes every capability. The earlier phases ship as 4.x releases.

| Phase | Capabilities | Delivers | Release |
|---|---|---|---|
| 1. Read-only studio | CAP-1, CAP-2, CAP-9, CAP-10, CAP-11, CAP-12, CAP-14 | Per-tag table and drill-down, vocabulary management, the fixed suggestions flow, a validated mappings editor, and the "prepare for learning" step. Review Studio starts writing labels, so training evidence builds up before the model exists. Fixes the current UI defects listed in brownfield.md. | 4.5.19 (shipped) |
| 2. Threshold preview and apply | CAP-3, CAP-13, CAP-15, the honest-reprocess part of CAP-4 | A draggable threshold with gain/lose preview, apply from stored scores, Scoring folded in, editable prompts (custom tags become AI-scorable), and full rescore labeled with an estimate. | 4.5.20 (shipped) |
| 3. Raw scores and learned model | the rest of CAP-4, CAP-5, CAP-6 | Raw scores stored for newly processed videos, instant weight re-apply where they exist, per-tag learned model, and learning stats with held-out agreement. | 4.6.0 (shipped) |
| 4. Proposals in Review Studio | CAP-7, CAP-8 | A "Model proposal" category grouped per tag and direction, batch approval with per-video untick, `bulk_confirmed` at the configured weight, and rejections as negatives. | **5.0.0 (final, shipped)** |

A minor version marks Phase 3 because it adds stored data: raw scores and learned models in the database. Fixes between phases ship as patch releases on the current minor version. They never take 5.0.0, which stays reserved for the completed spec.

Every phase:
- adds tests that use synthetic data only;
- updates `CHANGELOG.md`;
- keeps `build-telesaved-deb.sh` current, as `CLAUDE.md` requires.
