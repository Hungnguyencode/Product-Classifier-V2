# REGRESSION PLAN & INDEPENDENT BENCHMARK PROTOCOL DRAFT (Task A01)

> **Scope & Non-Claim Notice**: This plan defines deterministic, 100% synthetic regression fixtures, invariant oracles, and an independent benchmark protocol draft for Product Classifier V2. Passing `tests/fixture_checks/` verifies **fixture integrity and oracle structure only** — it makes **no claim** that the AI Engine passes V1 parity, V2 policy, or real vision accuracy.

---

## 1. Fixture Architecture & `.gitignore` Compliance

Because `.gitignore` excludes `*.csv`, `*.xlsx`, and `*.jsonl` (to prevent committing private customer files), A01 commits:
- `tests/fixtures/synthetic/generator.py` — pure-Python deterministic generator reproducing all CSV (`;` UTF-8 BOM, `,` UTF-8), XLSX (`openpyxl`), synthetic PNGs (RGB, RGBA alpha, identical-pixel cross-row pairs, corrupt bytes, non-media HTML), minimal valid synthetic PDFs (2-page and 7-page), and JSONL checkpoints (partial, truncated tail, signature mismatch) on demand into any test directory.
- `tests/fixtures/synthetic/manifest.json` — machine-readable registry of 31 test cases with ID, category, inputs, V1/V2 expected behavior, policy scope, priority, and pending dependencies (`C01`, `PO`).
- `tests/fixtures/synthetic/mock_downloads.json` — 13 mock HTTP/decode outcomes using RFC 2606 `.invalid` URLs only (zero live network).
- `tests/fixtures/synthetic/mock_backend_progress.json` — 4 mock backend job lifecycle/progress scenarios (no backend/UI implemented in A01).

---

## 2. Core System Invariants (Oracle Contracts)

1. **Row Conservation & Identity**:
   - Completed job: `PER + FIX + FAILED == input_rows`, every `row_index` in `0..N-1` appears exactly once.
   - Interrupted/cancelled job: `processed + pending == total_rows`; partial exports are explicitly marked `partial` and never `completed`.
   - All 6 original input fields (`provider`, `title`, `product_type`, `size`, `thumbnail`, `designs`) are preserved verbatim. No cross-row product deduplication even when image pixels are identical.
2. **Label / Status Separation**:
   - Business labels are strictly `PER` or `FIX`.
   - Technical failures have `status == "failed"` and empty/null business label (`""` or `None`). Never coerce a failed download, decode error, OOM, or malformed model output into `FIX`.
   - `needs_review` is an internal boolean metadata flag, never a third business class.
3. **Media Priority, Multi-Image Aggregation & Partial Errors**:
   - `designs` split on `|`, whitespace-trimmed, deduplicated within each row. `thumbnail` is fallback only when `designs` is empty or yields zero decodable images.
   - Multiple valid images: **any valid `PER` wins** (product-level priority).
   - All images failed: `status == "failed"`, empty label, error codes recorded.
   - Partial valid + error media: V1 `combine_row` risk (failed image mapped to internal `uncertain`) is tracked separately from V2 (valid label + error metadata; exact review flag behavior **pending PO**).
4. **Cache Context Separation (V1 Parity vs V2)**:
   - V1 caches by normalized image bytes hash only (`PRELIMINARY_LEGACY_AUDIT.md`, cell 15/17), ignoring `title`, `product_type`, and `source` (`thumbnail` vs `design`). Preserved in V1 parity mode as a documented risk.
   - V2 cache key must include image hash + source semantics + relevant prompt context + policy/preprocess config + model revision (DECISION_LOG D10).
5. **Checkpoint, Resume & Export Round-Trip**:
   - Durable JSONL checkpoint validates `dataset_sha256`, `run_signature`/config fingerprint, and `row_signature`. Mismatched input or policy rejects stale checkpoint reuse.
   - Truncated/malformed trailing JSONL line is quarantined so valid prefix rows are preserved and the incomplete row is re-queued.
   - Merge by `(job_id, row_index)` is idempotent, preserving the first valid result.
   - Exports (`Personalized.csv`, `Fixed.csv`, `Failed.csv`, combined CSV/XLSX, summary, technical log) sanitize spreadsheet formula prefixes (`=`, `+`, `-`, `@`) without mutating the input file. Technical logs are redacted (no raw OCR names, no URL tokens, no credentials, no raw prompts).
6. **Helper Degradation & Qwen Runtime**:
   - RapidOCR / YuNet / CLIP unavailability degrades with explicit telemetry flags (never silent full-helper success at production gate).
   - Qwen CUDA OOM retries at 512px (from 768px); double OOM fails technically. Malformed Qwen JSON fails technically in V2 (exact V1 behavior pending C01).
7. **Policy Guardrails**:
   - No editable/placeholder requirement; no Final QA auto-relabel; no public-figure inference from faces or names; no hardcoded target counts (e.g., 514/132).

---

## 3. Regression Test Matrix (`manifest.json`)

| ID | Category | Scope | Priority | V1 Expected (Source / Pending) | V2 Expected | Pending |
|---|---|---|---|---|---|---|
| `FX-INP-001` | `input_schema` | `engine_invariant` | P0 | Valid CSV `;` UTF-8 BOM + Unicode (cell 7/7) | Valid, 6 cols preserved | C01 |
| `FX-INP-002` | `input_schema` | `V2_approved_direction` | P0 | Not supported in V1 notebook | Valid CSV `,` and XLSX | — |
| `FX-INP-003` | `input_schema` | `engine_invariant` | P0 | Validation error (missing col / empty) | Validation error, no guessing | — |
| `FX-INP-004` | `input_schema` | `V1_parity` | P0 | Trim + intra-row dedup `\|`, any PER wins (cell 13/15, 15/17) | Same | C01 |
| `FX-INP-005` | `input_schema` | `V1_parity` | P0 | Thumbnail fallback when `designs` blank (cell 13/15) | Same | C01 |
| `FX-CACHE-001` | `cache_context` | `V1_vs_V2_divergent` | P0 | Reuses first row result by pixel hash; keeps both rows (cell 15/17) | Context-aware cache key; independent evaluation | C01 |
| `FX-MEDIA-001` | `media_download` | `engine_invariant` | P0 | Failed w/ empty label for 401/403/404/timeout/>30MiB/non-HTTP/corrupt/not-media/pixel-limit | Failed w/ empty label (never FIX) | C01 |
| `FX-MEDIA-002` | `media_download` | `V1_parity` | P1 | RGBA→RGB white bg; 7p PDF capped at 5p (cell 13/15) | Same | C01 |
| `FX-AGG-001` | `aggregation_error` | `V1_parity` | P0 | 2 FIX + 1 PER → `PER` (cell 15/17) | `PER` | C01 |
| `FX-AGG-002` | `aggregation_error` | `pending_PO` | P0 | Mixed valid/error via `combine_row` (risk, cell 15/17) | Valid label + error metadata; review flag TBD | C01, PO |
| `FX-AGG-003` | `aggregation_error` | `pending_PO` | P0 | `uncertain`: `face>0` & `CLIP margin>0.03` → PER else FIX | Strictly PER/FIX; tie-break TBD | C01, PO |
| `FX-RT-001` | `helper_degradation` | `V1_vs_V2_divergent` | P1 | Degrades gracefully (cell 11/13) | Degrades with explicit observability flag | C01 |
| `FX-RT-002` | `qwen_runtime` | `V1_vs_V2_divergent` | P0 | Exact V1 malformed-JSON mapping pending C01 (cell 15/17) | `failed` (`QWEN_MALFORMED_JSON`), empty label | C01 |
| `FX-RT-003` | `qwen_runtime` | `V1_parity` | P0 | Single OOM 768→512 retry ok; double OOM failed (cell 15/17) | Same | C01 |
| `FX-CP-001` | `checkpoint_resume` | `engine_invariant` | P0 | Resume partial JSONL idempotently (cell 17/19) | Same | C01 |
| `FX-CP-002` | `checkpoint_resume` | `engine_invariant` | P0 | Truncated JSONL tail handling pending C01 | Preserve valid prefix, re-queue incomplete row | C01 |
| `FX-CP-003` | `checkpoint_resume` | `V1_vs_V2_divergent` | P0 | Rejects dataset/run mismatch (limited fingerprint, cell 17/19) | Full config/policy/model fingerprint check | C01 |
| `FX-EXP-001` | `export_roundtrip` | `V1_vs_V2_divergent` | P0 | Atomic split CSVs + conservation (cell 17/19, 21/23) | + combined XLSX, formula sanitization, log redaction | — |
| `FX-PROG-001` | `mock_backend_progress` | `V2_approved_direction` | P1 | N/A (V1 notebook) | 4 progress lifecycles (complete, interrupt/resume, stale poll, cancel) | — |
| `FX-V2-001` | `v2_policy_style` | `V1_vs_V2_divergent` | P0 | Risk FIX if uncertain (`face_count=0`) | `PER` (family photo without visible face) | C01 |
| `FX-V2-002` | `v2_policy_style` | `V1_vs_V2_divergent` | P0 | Risk FIX (V1 illustration exception) | `PER` (custom illustration with printed name) | C01 |
| `FX-V2-003` | `v2_policy_style` | `V1_parity` | P0 | `FIX` (generic typography) | `FIX` | — |
| `FX-V2-004` | `v2_policy_style` | `V2_approved_direction` | P0 | `FIX` (pending C01) | `FIX` (commercial sports fan art; no public-figure inference) | C01 |
| `FX-V2-005` | `v2_policy_style` | `V2_approved_direction` | P0 | `PER` (pending C01) | `PER` (custom sports portrait with personal name) | C01 |
| `FX-V2-006` | `v2_policy_style` | `pending_PO` | P1 | Pending C01 | Pending PO (pet stock vs personal pet cutout) | C01, PO |
| `FX-V2-007` | `v2_policy_style` | `V2_approved_direction` | P1 | `PER` (pending C01) | `PER` (commemorative photo collage) | C01 |
| `FX-V2-008` | `v2_policy_style` | `pending_PO` | P1 | `FIX` (pending C01) | Pending PO (ambiguous house/car/object) | PO |
| `FX-V2-009` | `v2_policy_style` | `V1_vs_V2_divergent` | P0 | Risk PER from mockup model face (`face_count=1`) | `FIX` (mockup person wearing generic artwork) | C01 |
| `FX-V2-010` | `v2_policy_style` | `V1_vs_V2_divergent` | P1 | Tarot FIX; personal religious event risk FIX | Tarot `FIX`; personal photo at religious event `PER` | C01 |
| `FX-V2-011` | `v2_policy_style` | `pending_PO` | P2 | Pending C01 | Pending PO (realistic painting with ambiguous name) | C01, PO |
| `FX-GUARD-001` | `policy_guardrail` | `engine_invariant` | P0 | Guardrails enforced | No editable proof, no Final QA auto-relabel, no count hardcoding | — |

---

## 4. Proposed Integration Hooks (For Review by Codex & PO)

- **C02 (V1 Parity Extraction — G1b)**: Import `tests.fixtures.synthetic.generator.generate_all` into a differential test harness comparing original notebook functions vs extracted `src/` engine on `FX-INP-001`, `FX-INP-004`, `FX-INP-005`, `FX-CACHE-001`, `FX-MEDIA-001..002`, `FX-AGG-001..003`, `FX-RT-001..003`, `FX-CP-001..003`. Use `oracle_validators.validate_conservation` and `validate_row_result_invariant` as post-run assertions.
- **C04 (V2 Policy — G3)**: Bind `FX-V2-001..011` textual/mock-evidence tests to the V2 prompt/aggregation unit layer (separating V1 parity tests from V2 policy tests). Lock `pending_PO` cases only after PO adjudicates them.
- **A03 / C03 / C05 (UI, IO, Remote PoC & Integration — G2/G4/G5)**: Feed `mock_backend_progress.json` into UI state-machine tests and `input_formula_injection` + `checkpoint_*` into IO/JobManager integration tests.

---

## 5. Independent Benchmark Protocol Draft (For G6 Preparation)

This protocol governs how V2 quality and performance will be evaluated without data leakage or metric distortion:

1. **Frozen V1 Baseline & Versioned Adjudication**:
   - Original V1 workbook (600 scored rows) and human ground-truth labels remain **strictly immutable**.
   - Any V2 policy re-adjudication of existing rows must live in a **new versioned adjudication table** with columns: `sample_id`, `v1_human_label`, `proposed_v2_label`, `rationale`, `adjudicator`, `date`, `policy_version`.
2. **FN78 Dev-Only Rule**:
   - The 78 false-negative rows from V1 (`FN78`) are strictly a **development / error-analysis subset**. They must NEVER be counted as an independent held-out test set.
3. **Independent Holdout Stratification**:
   - Pre-register sample size and strata **before** model/prompt tuning:
     - Stratify across all 6 providers (`provider` distribution).
     - Stratify across baseline predicted/business classes (`PER`, `FIX`) plus hard V2 style categories (family without face, custom illustration with name, commercial sports vs custom sports, pet stock vs personal, collage, house/car, mockup model, religious event).
     - Include a recoverable slice of previously failed rows (e.g., transient timeouts) if authorized media is available, reported separately.
4. **Template & Duplicate Separation (Leakage Prevention)**:
   - Cluster products by exact/perceptual image hash and title/template similarity before splitting.
   - Ensure no template cluster or identical artwork appears in both dev/prompt-tuning sets and the independent holdout set.
5. **Blind Human Labeling**:
   - Human annotators label the independent holdout **blind** to V1 and V2 AI predictions, using the frozen written V2 policy guide and recorded evidence notes.
   - Disagreements are adjudicated by PO with documented rationale.
6. **Freeze Protocol**:
   - Before running final evaluation, freeze and record SHA-256 hashes of: holdout manifest, authorized media snapshot, exact model revisions (`Qwen/Qwen3.5-4B`, RapidOCR, YuNet, CLIP), Python package versions, and policy/prompt version.
7. **Sampling Weights & Paired Estimates**:
   - On the paired V1 600-row benchmark, preserve the **original V1 sampling weights** (`sum = 3,882`) tied to original `(AI V1 label, provider)` strata. **Never reweight by new V2 predictions.**
   - Compute weighted metrics by summing original weights per confusion cell (`TP, FP, FN, TN`).
   - Report **raw sample metrics**, **weighted classified population metrics**, and **independent holdout metrics** in separate tables, with per-provider breakdowns and confidence intervals where applicable.
8. **Coverage & Abstention Treatment**:
   - Coverage (`classified / total_cohort`) is reported separately from accuracy/F1.
   - Define all-cohort denominator and abstention/failure treatment **before** the run; never silently drop hard or failed rows from the denominator.
9. **Hardware & Performance Profiling**:
   - Benchmark cold vs warm runs on identical approved corpus; vary one optimization variable at a time (1 GPU baseline → 2 workers → batching).
   - Report wall-clock time (including failures), rows/hour, p50/p95 latency, per-stage timings (download, decode, OCR, face, CLIP, Qwen, checkpoint), peak VRAM/RAM, GPU utilization, and setup time. Never assert speedup targets without measured evidence.
