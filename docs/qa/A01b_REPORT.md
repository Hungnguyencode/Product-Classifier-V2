# A01b REPORT — Regression Oracle Hardening & C01 Reconciliation (Antigravity)

- **Task ID**: `A01b`
- **Owner**: Antigravity (independent QA support for C02)
- **Branch**: `qa/legacy-parity`
- **Base Commit**: `cdeb756` (`Integrate reviewed A01 regression fixtures`, containing reviewed C01 `5c3cacb` and A01 `ff9ac39`)
- **Date**: `2026-11-25`
- **Gate Status**: Stopped at A01b acceptance checkpoint; no merge to `main`, no edits to `src/`, Codex tests, or shared foundation docs.

---

## 1. Confirmed Findings Fixed (7/7)

| # | Finding | Fix in `oracle_validators.py` | Adversarial Negative Test |
|---|---|---|---|
| 1 | `validate_conservation` accepted records missing original input fields | Requires all 6 `REQUIRED_INPUT_COLUMNS` present and exact `str` match | `test_finding1_rejects_missing_or_mutated_original_fields` |
| 2 | Boolean `row_index` / counts accepted (`bool` subclass of `int`) | Added `_is_strict_int` rejecting `bool` across `row_index`, `pending_count`, `pending_indices`, and progress counts | `test_finding2_rejects_boolean_and_invalid_row_indices` |
| 3 | Interrupted conservation tautologically derived `pending = total - processed` | Requires caller-supplied `pending_count` and/or `pending_indices`; checks sum, disjointness, and full union `0..total-1` | `test_finding3_interrupted_conservation_requires_independent_pending` |
| 4 | `merge_checkpoint_idempotent` kept earlier `failed` over later valid `classified` | Separated `merge_checkpoint_legacy_v1` (first-wins except `failed -> classified` upgrade) + `rebuild_image_cache_legacy_v1` (last-wins) from `merge_checkpoint_v2_idempotent` | `test_finding4_legacy_v1_merge_upgrade_and_cache_last_wins` |
| 5 | Progress validation accepted negative counts and lacked sequencing/transition checks | Enforces non-negative strict ints, strictly increasing `seq`, terminal-state lock (`COMPLETED`/`FAILED`/`CANCELLED`), no `CREATED -> COMPLETED` jump when `total_rows > 0`, `export_mode` consistency; unspecified V2 transitions remain pending contract | `test_finding5_progress_validation_rejects_negative_bool_and_illegal_transitions` |
| 6 | Legacy V1 vs Public V2 vocabularies not strictly separated | Added `schema_mode` (`"v1_legacy"` vs `"v2_public"`): rejects cross-vocabulary contamination (`classified`/`personalized`/`fixed`/`review_required` vs `completed`/`PER`/`FIX`/`needs_review`) | `test_finding6_strict_vocabulary_separation` |
| 7 | Insufficient adversarial negative coverage | Added negative tests rejecting non-dict records, `uncertain`/`needs_review` as labels, non-bool review flags, and `failed` with non-empty classification | `test_finding7_malformed_and_contradictory_records_rejected` |

---

## 2. C01 Audit Reconciliation Summary

Reconciled all 31 cases in `tests/fixtures/synthetic/manifest.json` (`v1.1.0`) against `docs/audit/LEGACY_AUDIT.md` (`5c3cacb`):
- **Zero unresolved `pending C01` items remain**; all V1 expectations cite exact `M`/`R` cell and line ranges.
- Reconciled exact V1 behaviors: mixed valid/error (`M15:154-193`), strict `> 0.03` margin and `< 0.76` review threshold (`M15:164-193`), confidence tie first-wins, cache key `SHA-256(str(img.size) + "|" + rgb_bytes)` + restore row first-wins vs cache last-wins (`M15:11-12,90-134`, `M17:5-42`), CUDA OOM `empty_cache()` + 1×512px retry (`M15:90-163`), `<think>` strip + malformed JSON uncached error detail (`M15:55-65,90-175`), missing helper vs per-image helper error review-flag asymmetry (`M11:5-53`, `M15:14-53,176-193`), Main retry-failed vs Resume skip-failed (`M5:31`, `R5:31`), thumbnail fallback only on zero decoded designs (`M13:75-98`), and HTTP `401/403/404` break vs `410` retry (`M13:13-39`).
- **Per-file atomic CSV replace vs multi-file snapshot**: Documented in `FX-EXP-001` and `REGRESSION_PLAN.md` that V1 `os.replace` (`M17:43-91`) makes each individual CSV atomic, NOT the multi-file snapshot as a whole.
- **Byte-level vs Semantic XLSX reproducibility**: Documented in `FX-INP-002`, `REGRESSION_PLAN.md`, and `test_synthetic_generator.py` that CSV/PNG/PDF/JSONL are byte-level reproducible (SHA-256) whereas XLSX is semantically reproducible due to `openpyxl` zip timestamps.
- **All 5 `pending_PO` decisions kept strictly unresolved**: `FX-AGG-002`, `FX-AGG-003`, `FX-V2-006`, `FX-V2-008`, `FX-V2-011`. No V2 rules were invented.

---

## 3. Changed Files (Permitted Scope Only)

- `tests/fixture_checks/oracle_validators.py`
- `tests/fixture_checks/test_oracle_invariants.py`
- `tests/fixture_checks/test_manifest_integrity.py`
- `tests/fixture_checks/test_synthetic_generator.py`
- `tests/fixtures/synthetic/generator.py`
- `tests/fixtures/synthetic/manifest.json`
- `docs/qa/REGRESSION_PLAN.md`
- `docs/qa/A01b_REPORT.md`

---

## 4. Commands Executed & Actual Results

- **Environment**: Python `3.12.6`, `pytest 8.4.2`, `openpyxl 3.1.5`, `Pillow 12.0.0`, `pandas 2.3.3`.
- **Command**: `pytest -v tests/fixture_checks`
- **Result**: **16 passed, 0 failed, 0 skipped** (`1.18s`).
- **Scope of proof**: Verifies fixture integrity, C01 manifest reconciliation, and hardened oracle validators only. Makes **no claim** about AI Engine parity, real vision accuracy, or proven Qwen predictions.

---

## 5. Remaining Limitations & Next Dependency

1. **Five `pending_PO` policy decisions** remain unresolved pending PO adjudication before G3 (`C04`).
2. **Unspecified V2 progress transitions** (intermediate state edges beyond terminal-state lock and `CREATED -> COMPLETED` guard) remain pending formal V2 backend/UI contract approval (`A03`/`C03`/`C05`).
3. **Textual visual-policy descriptors** (`FX-V2-001..011`) remain policy expectations only, not proven Qwen predictions.
4. **Next dependency**: PO/ChatGPT review of A01b; Codex C02 can consume `oracle_validators.py` (`schema_mode="v1_legacy"`, `merge_checkpoint_legacy_v1`, `rebuild_image_cache_legacy_v1`) and reconciled `manifest.json` for G1b differential tests.
