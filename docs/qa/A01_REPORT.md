# A01 REPORT — Independent Regression Fixture Design (Antigravity)

- **Task ID**: `A01`
- **Owner**: Antigravity (independent worktree)
- **Branch**: `research/test-fixtures`
- **Base Commit**: `c5ed898` (`Initialize Product Classifier V2 foundation`)
- **Date**: `2026-11-25`
- **Gate Status**: Ready for PO & Codex review (stopped at A01 acceptance gate; no merge to `main`, no next phase started)

---

## 1. Deliverables & Changed Files (Permitted Scope Only)

All changes are strictly within `tests/fixtures/synthetic/**`, `tests/fixture_checks/**`, and `docs/qa/**`. Zero edits to `.gitignore`, `AGENTS.md`, `HANDOFF.md`, root foundation docs, `docs/audit/`, `tests/audit/`, `src/`, policy, or UI.

- `tests/fixtures/synthetic/__init__.py` — package marker.
- `tests/fixtures/synthetic/generator.py` — deterministic, zero-PII generator producing CSV (`;` UTF-8 BOM and `,` UTF-8), XLSX (`openpyxl`), invalid schema/empty CSVs, formula-injection CSV, synthetic PNGs (RGB, RGBA alpha, identical-pixel cross-row pair, corrupt PNG, HTML non-media), minimal valid PDFs (2-page and 7-page), and JSONL checkpoints (partial, truncated tail, signature mismatch).
- `tests/fixtures/synthetic/manifest.json` — 31 structured regression cases (`FX-INP-001..005`, `FX-CACHE-001`, `FX-MEDIA-001..002`, `FX-AGG-001..003`, `FX-RT-001..003`, `FX-CP-001..003`, `FX-EXP-001`, `FX-PROG-001`, `FX-V2-001..011`, `FX-GUARD-001`) separating V1 parity, V2 approved direction, and `pending_PO` / `pending C01` items.
- `tests/fixtures/synthetic/mock_downloads.json` — 13 mock HTTP/decode outcomes using RFC 2606 `.invalid` URLs only (zero live network).
- `tests/fixtures/synthetic/mock_backend_progress.json` — 4 mock backend lifecycle/progress scenarios (no backend or UI implemented).
- `tests/fixture_checks/__init__.py` — package marker.
- `tests/fixture_checks/conftest.py` — ensures repo root is importable when running `pytest tests/fixture_checks`.
- `tests/fixture_checks/oracle_validators.py` — engine-independent invariant oracle validators (row conservation, label/status separation, idempotent checkpoint merge, spreadsheet formula-injection sanitization, log redaction check, mock progress transition checks).
- `tests/fixture_checks/test_manifest_integrity.py` — manifest schema, unique IDs, `.invalid` URL safety, error coverage, and textual-descriptor checks.
- `tests/fixture_checks/test_synthetic_generator.py` — deterministic reproducibility, UTF-8 BOM/comma/XLSX cell parity, synthetic media & PDF checks, JSONL partial/truncated checks.
- `tests/fixture_checks/test_oracle_invariants.py` — positive & negative tests for all oracle invariants and mock progress scenarios.
- `docs/qa/REGRESSION_PLAN.md` — full 31-case test matrix, invariant contracts, integration hook proposals (C02/C04/A03/C05), and Independent Benchmark Protocol Draft.
- `docs/qa/A01_REPORT.md` — this task-specific handoff report.

---

## 2. Commands Executed & Actual Results

### Environment Versions
- Python: `3.12.6`
- pytest: `8.4.2`
- openpyxl: `3.1.5`
- Pillow (`PIL`): `12.0.0`
- pandas: `2.3.3`

### Test Run
- **Command**: `pytest -v tests/fixture_checks`
- **Result**: **13 passed, 0 failed, 0 skipped** (1.36s)
  - `test_manifest_integrity.py`: 4 passed
  - `test_oracle_invariants.py`: 5 passed
  - `test_synthetic_generator.py`: 4 passed

### Explicit Meaning of Test Results (No Overclaiming)
- Passing `tests/fixture_checks` verifies **only** that the synthetic fixture corpus is reproducible, `.invalid`-safe, schema-valid, and that the invariant oracle validators behave as specified.
- **It does NOT validate the AI Engine, V1 notebook parity, V2 prompt accuracy, real vision accuracy, or GPU/remote performance.** Engine tests remain unexecuted until C01/C02.

---

## 3. Known Limitations, Risks & Pending Dependencies

1. **Pending Codex C01 Audit**: Exact V1 notebook cell/function edge behaviors (e.g., exact error codes for malformed Qwen JSON, exact `combine_row` mixed valid/error behavior, exact truncated JSONL recovery, exact image hash cache implementation) are explicitly marked `pending C01` in `manifest.json` and must be reconciled after C01 completes.
2. **Pending PO Policy Adjudication**: Unresolved V2 tie-breaks (`FX-AGG-002` partial media error review flag, `FX-AGG-003` uncertain tie-break rule, `FX-V2-006` pet stock vs personal pet, `FX-V2-008` ambiguous house/car/object, `FX-V2-011` realistic painting with ambiguous name) are explicitly marked `pending_PO`. Do not lock or hardcode their labels before PO signoff.
3. **`.gitignore` Exclusion**: `.gitignore` excludes `*.csv`, `*.xlsx`, and `*.jsonl`; therefore table/checkpoint fixtures are generated deterministically at test time via `tests/fixtures/synthetic/generator.py` rather than committed as raw files.
4. **Synthetic Visual Limitation**: Synthetic PNGs/PDFs test IO, decoding, alpha compositing, PDF page capping, and pixel-hash caching only. V2 visual policy cases (`FX-V2-001..011`) use textual evidence descriptors and mock signals and cannot measure real Qwen/CLIP/OCR/YuNet vision accuracy.

---

## 4. Next Dependency / Handoff

- **Blocked / Waiting on**:
  1. PO review and acceptance of A01 deliverables (and adjudication of `pending_PO` cases before G3).
  2. Codex C01 completion and reconciliation of `pending C01` V1 references before C02 (V1 parity differential testing at G1b).
- **Central `HANDOFF.md`**: Untouched by Antigravity per `AGENTS.md`; integrator (Codex/PO) will reconcile central `HANDOFF.md` after review.
