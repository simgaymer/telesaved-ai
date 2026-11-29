# Delivery phases

Each phase ships on its own and is useful by itself. A later phase never needs an earlier one reworked.

| Phase | Capabilities | Delivers |
|---|---|---|
| 1. Read-only studio | CAP-1, CAP-2, CAP-9, CAP-10, CAP-11, CAP-12, CAP-14 | Per-tag table and drill-down, vocabulary management, the fixed suggestions flow, a validated mappings editor, and the "prepare for learning" step. Review Studio starts writing labels, so training evidence builds up before the model exists. Fixes the current UI defects listed in brownfield.md. |
| 2. Threshold preview and apply | CAP-3, CAP-13, CAP-15, the honest-reprocess part of CAP-4 | A draggable threshold with gain/lose preview, apply from stored scores, Scoring folded in, editable prompts (custom tags become AI-scorable), and full rescore labeled with an estimate. |
| 3. Raw scores and learned model | the rest of CAP-4, CAP-5, CAP-6 | Raw scores stored for newly processed videos, instant weight re-apply where they exist, per-tag learned model, and learning stats with held-out agreement. |
| 4. Proposals in Review Studio | CAP-7, CAP-8 | A "Model proposal" category grouped per tag and direction, batch approval with per-video untick, `bulk_confirmed` at the configured weight, and rejections as negatives. |

Every phase:
- adds tests that use synthetic data only;
- updates `CHANGELOG.md`;
- keeps `build-telesaved-deb.sh` current, as `CLAUDE.md` requires.
