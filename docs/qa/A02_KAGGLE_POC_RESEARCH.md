# A02 — Minimal Kaggle Remote Backend Preparation & Research

- **Task ID**: `A02` (Phase 2 preparation — research & QA readiness only; **no remote execution, no credentials collected, no cloud upload**)
- **Branch**: `research/kaggle-poc`
- **Base Commit**: `3f25497` (includes C01 `5c3cacb`, A01 `ff9ac39`, A01b `4db6bce`, C02 `5e3ec5c`)
- **Date**: `2026-11-25`
- **Gate Note**: `G1b` real-media parity verification is still pending written data authorization. This document prepares the minimal `G2` Kaggle PoC design without modifying `src/` or implementing production backend/UI.

---

## 1. Legacy Cache Oracle Fix (Reconciled with C02 Engine)

Aligned `tests/fixture_checks/oracle_validators.py` and `tests/fixtures/synthetic/generator.py` with `src/product_classifier/checkpoint.py` (`CheckpointStore._record` and `CheckpointStore.restore`):
- Keyed legacy V1 cache rebuild by **`img_sha256`** (not `image_key`).
- Cached **only** details with truthy `img_sha256`, `not detail.get("error")`, and `detail.get("label") in {"fixed", "personalized", "uncertain"}`.
- Explicitly separated `record_format="raw_checkpoint"` (`{"row_index", "row_signature", "dataset_hash", "run_signature", "result": {...}}`) from `record_format="flattened"` (`{"row_index", "status", "classification", "details": [...]}`), rejecting mixed formats.
- Added regression test `test_legacy_v1_oracle_matches_actual_engine_checkpoint_schema` cross-checking `CheckpointStore.restore` directly against `merge_checkpoint_legacy_v1` and `rebuild_image_cache_legacy_v1`.

---

## 2. Official Kaggle API/CLI Capabilities: Verified vs Assumptions

### Official Source Links
1. Kaggle API Documentation: https://www.kaggle.com/docs/api
2. Official Kaggle API / CLI Repository: https://github.com/Kaggle/kaggle-api
3. Kaggle Notebooks Documentation: https://www.kaggle.com/docs/notebooks
4. Kaggle Efficient GPU Usage Guide: https://www.kaggle.com/docs/efficient-gpu-usage
5. Kaggle Terms of Use: https://www.kaggle.com/terms
6. Kaggle Privacy Policy: https://www.kaggle.com/privacy

### Capability Matrix

| Area | Verified (Official Docs / CLI Repo) | Assumptions / Must Measure in G2 PoC |
|---|---|---|
| **Auth** | Token via `~/.kaggle/kaggle.json` (or `KAGGLE_USERNAME` / `KAGGLE_KEY`); full user-account scope; phone verification required for GPU & internet. | Local Windows ACLs and secret handling for operator machine (never commit token). |
| **Job submission** | Private input uploaded via `kaggle datasets create` / `kaggle datasets version` (`"isPrivate": true`); notebook/script pushed and auto-executed via `kaggle kernels push -p <dir>` (`"is_private": true`, `"enable_gpu": true`, `"enable_internet": true`). | Exact `--accelerator NvidiaTeslaT4` / `machine_shape` behavior in the specific installed `kaggle` CLI version. |
| **Status polling** | `kaggle kernels status <user>/<slug>` reports lifecycle (`queued`, `running`, `complete`, `error`, `cancelAcknowledged`). | Exact error/rate-limit responses during long polling loops; no streaming live log API. |
| **Output download** | `kaggle kernels output <user>/<slug> -p <out_dir>` downloads files written to `/kaggle/working/` (up to ~20 GB disk cap) after completion. | Behavior when output directory contains large/many files or zip archives. |
| **Checkpoint recovery on interruption** | Hard **12-hour** session cap; interactive idle timeout ~20 min; background runs execute up to 12h. **Output retrieval after a hard 12h timeout or abrupt kill is unreliable/not guaranteed.** | Whether a soft self-stop (e.g., exiting cleanly at N rows or 10h) reliably persists `results.jsonl` for `kaggle kernels output` and next-run `kernel_sources` / dataset resume. |
| **Quotas & Dual T4 (`T4 x2`)** | ~**30 GPU hours/week** per phone-verified account (resets Saturday 00:00 UTC); `T4 x2` (2 × 16 GB VRAM, ~29–30 GB RAM, 4 CPU cores) deducts **1:1** wall-clock time. P100 retired. | Cold-start pip/model load overhead on `T4 x2`. Current V1 engine uses only `cuda:0` (1 × T4); 2nd T4 is unused until post-parity multi-worker optimization is measured. |
| **Commercial Use & Data Privacy** | Standard Kaggle Terms of Use restrict general platform use to **personal, non-commercial use** (outside specific competition licenses). Private datasets/notebooks are access-controlled per account, but lack enterprise DPA/retention SLAs. | **Legal/PO Go/No-Go gate**: written company approval is required before uploading any real customer CSV, URLs, or artwork. **No multi-account quota evasion** (D07). |

> **Practical Feasibility Verdict**: Kaggle is viable as a **low-cost batch PoC / temporary runner** for small-to-medium batches with clean soft-stop checkpointing, **not** as a 24/7 commercial production backend without legal/terms clearance or migration to dedicated cloud GPU.

---

## 3. Simplest Viable Local → Kaggle → Local Workflow

Keep the PoC strictly file-based and batch-oriented (no shared remote DB, no custom web tunnel, no multi-account tricks):

1. **Prepare private input bundle locally** (`job_dir/`): approved synthetic (or authorized) CSV + `dataset-metadata.json` (`"isPrivate": true`) + optional prior `results.jsonl` for resume.
2. **Upload/update private input dataset**:
   ```bash
   kaggle datasets create -p ./kaggle_input_pkg
   # or for subsequent jobs / resume:
   kaggle datasets version -p ./kaggle_input_pkg -m "job_<id>_run_<n>"
   ```
3. **Push & run private GPU kernel** (`kernel-metadata.json` with `"is_private": true`, `"enable_gpu": true`, `"enable_internet": true`, `"dataset_sources": ["<user>/<input-slug>"]`; runner script enforces a **soft row/time budget** so it exits cleanly before 12h and writes `results.jsonl` + CSVs + `summary.json` to `/kaggle/working/`):
   ```bash
   kaggle kernels push -p ./kaggle_kernel_pkg
   ```
4. **Poll until terminal state** (`complete` / `error` / `cancelAcknowledged`, e.g., every 30–60s):
   ```bash
   kaggle kernels status <user>/<kernel-slug>
   ```
5. **Download outputs & reconcile locally**:
   ```bash
   kaggle kernels output <user>/<kernel-slug> -p ./runtime/jobs/<job_id>/out
   ```
   Locally validate `results.jsonl` and exported CSVs using `oracle_validators.validate_conservation`, `merge_checkpoint_legacy_v1`, and `check_log_redaction`. If `remaining_rows > 0`, copy `results.jsonl` into `./kaggle_input_pkg/` and repeat steps 2–5.

---

## 4. Minimal G2 Acceptance Test Plan (20–50 Rows)

**Preconditions (Hard Gate)**: Written PO approval for G2 PoC; **20–50 synthetic or explicitly authorized rows only** (zero unauthorized customer PII/URLs); single phone-verified account; `kaggle.json` outside repo.

| Test Step | Action | Pass Condition |
|---|---|---|
| **T1: Privacy & Visibility** | Push private dataset + private kernel (`isPrivate`/`is_private: true`). | Both assets verified private; zero secrets/tokens in code, metadata, or logs. |
| **T2: Clean Batch Run (Run 1 — Soft Stop)** | Submit 20–50 rows with `MAX_ROWS=15` (or soft stop after 15 rows) to simulate planned interruption cleanly. | Status reaches `complete`; `kaggle kernels output` downloads `results.jsonl` + `summary.json`; local oracle verifies `processed=15`, `pending=total-15`, zero corrupted lines, all 6 original fields intact. |
| **T3: Resume Run (Run 2 — Remainder)** | Place Run 1 `results.jsonl` in private input dataset; push Run 2 for full 20–50 rows. | Run 2 restores 15 rows without re-inferring them; processes remaining rows; final `PER + FIX + FAILED == total`, every `row_index` `0..N-1` appears exactly once; idempotent merge passes. |
| **T4: Error & Disconnect Honesty** | Include synthetic unreachable `.invalid` / 404 rows in the 20–50-row set. | Unreachable rows end as `status="failed"` with empty label (`""`), never coerced to `FIX`; redacted logs contain no tokens/credentials. |
| **T5: Go/No-Go Record** | Record actual cold-start time, GPU model (`nvidia-smi`), quota deducted, wall time, and any API/output anomalies. | Written Go/No-Go decision for Kaggle PoC vs dedicated cloud GPU, citing Terms of Use & privacy findings. |
