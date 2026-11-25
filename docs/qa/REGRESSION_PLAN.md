# REGRESSION PLAN & INDEPENDENT BENCHMARK PROTOCOL DRAFT (Task A01 / A01b)

> **Scope & Non-Claim Notice**: This plan defines deterministic, 100% synthetic regression fixtures, hardened invariant oracles, and an independent benchmark protocol draft for Product Classifier V2, reconciled against the completed C01 audit (`docs/audit/LEGACY_AUDIT.md`, commit `5c3cacb`). Passing `tests/fixture_checks/` verifies **fixture integrity and oracle structure only** — it makes **no claim** that the AI Engine passes V1 parity, V2 policy, real vision accuracy, or proven Qwen predictions.

---

## 1. Fixture Architecture, `.gitignore` Compliance & Reproducibility

Because `.gitignore` excludes `*.csv`, `*.xlsx`, and `*.jsonl` (to prevent committing private customer files), A01/A01b commits:
- `tests/fixtures/synthetic/generator.py` — pure-Python deterministic generator reproducing CSV (`;` UTF-8 BOM, `,` UTF-8), XLSX (`openpyxl`), synthetic PNGs (RGB, RGBA alpha, identical-pixel cross-row pairs, corrupt bytes, non-media HTML), minimal valid synthetic PDFs (2-page and 7-page), and JSONL checkpoints (V2 partial, truncated tail, signature mismatch, and V1 legacy failed→classified upgrade + cache last-wins) on demand into any test directory.
  - **Byte-level vs Semantic Reproducibility**: CSV, PNG, PDF, and JSONL fixtures are **byte-level reproducible** (identical SHA-256 across runs). XLSX fixtures generated via `openpyxl` are **semantically reproducible** (identical sheet names, header row, and cell values) because `openpyxl` writes runtime ZIP entry timestamps (`ZipInfo.date_time`) inside `.xlsx` archives even when workbook core properties (`created`/`modified`) are fixed.
- `tests/fixtures/synthetic/manifest.json` (`v1.1.0`) — machine-readable registry of 31 test cases reconciled with `docs/audit/LEGACY_AUDIT.md` (zero unresolved `pending C01` items; all 5 `pending_PO` items strictly preserved).
- `tests/fixtures/synthetic/mock_downloads.json` — 13 mock HTTP/decode outcomes using RFC 2606 `.invalid` URLs only (zero live network).
- `tests/fixtures/synthetic/mock_backend_progress.json` — 4 mock backend job lifecycle/progress scenarios (no backend/UI implemented).

---

## 2. Hardened System Invariants & Legacy vs V2 Vocabulary Separation

1. **Strict Vocabulary Separation (`oracle_validators.py`)**:
   - **Legacy V1 (`schema_mode="v1_legacy"`)**: `status ∈ {"classified", "failed"}`, `classification ∈ {"personalized", "fixed"}` (or `""` when `failed`), review flag `review_required: bool`.
   - **Public V2 (`schema_mode="v2_public"`)**: `status ∈ {"completed", "failed"}`, `classification ∈ {"PER", "FIX"}` (or `""`/`None` when `failed`), review flag `needs_review: bool`.
   - Cross-vocabulary contamination is strictly rejected; legacy and public values are never silently equated.
2. **Row Conservation, Strict Types & All 6 Original Fields**:
   - `row_index` and all counts must be strict integers (`type(x) is int`; booleans `True`/`False` are rejected).
   - Every result record MUST contain **all 6 original input columns** (`provider`, `title`, `product_type`, `size`, `thumbnail`, `designs`) matching the input verbatim. Missing original fields fail validation.
   - Completed job: `PER + FIX + FAILED == input_rows`, every `row_index` in `0..N-1` appears exactly once.
   - Interrupted job: caller MUST supply independent `pending_count` and/or `pending_indices` (non-tautological check: `processed + pending_count == total`, disjoint `processed ∩ pending_indices == ∅`, `processed ∪ pending_indices == 0..total-1`).
3. **Media Priority, Thumbnail Fallback & Multi-Image Aggregation (Reconciled with C01)**:
   - `split_urls` (`M13:10–11`): splits on `|`, trims, order-preserving intra-row dedup.
   - `fetch_bytes` (`M13:13–39`): 3 tries, 10/35s timeout, 30 MiB cap, Dropbox `dl=0 -> dl=1`; `401/403/404` break retry (`"HTTP 40"` substring), whereas `410` still retries.
   - `load_row_artworks` (`M13:75–98`): tries `thumbnail` ONLY if zero design images/pages decoded. A decoded design whose Qwen inference fails does **NOT** trigger thumbnail fallback in V1.
   - `combine_row` (`M15:136–193`): short-circuits on first `personalized`. If ALL details have error → `status="failed"`, `classification=""`. If ≥1 detail has no error → errored details (`label="uncertain"`, `confidence=0.0`) still participate in `uncertain` aggregation! Strict margin `> 0.03` (`0.0301` with `face_count > 0` → `personalized`, exact `0.03` → `fixed`). Strict review confidence `< 0.76` (`0.759` → `review_required=True`, `0.76` → `False` if no other trigger). Confidence ties select the first detail in order (`min()`).
4. **Cache Context & Restore Ordering (Reconciled with C01)**:
   - V1 `image_key` (`M15:11–12`): `SHA-256(str(img.size) + "|" + rgb_bytes)`. Cache hit shallow-copies detail overriding only `source/url/page/cache_hit`. Error details are never cached.
   - V1 restore (`R9:10141–10165`, `M17:5–42`): row merge is **first-wins EXCEPT `failed -> classified` upgrade** (`merge_checkpoint_legacy_v1`); image cache rebuild is **last-wins** across all valid non-error details of all valid records read (`rebuild_image_cache_legacy_v1`). Main (`M5:31`) retries `failed`; Resume (`R5:31`) skips `failed`.
   - V2 cache key must include image hash + source semantics + prompt context + policy/preprocess config + model revision (DECISION_LOG D10).
5. **Helper Degradation & Qwen Runtime (Reconciled with C01)**:
   - Missing helper (`None`) triggers `review_required=True` (RapidOCR `""`, YuNet `-1`, CLIP `({}, "unavailable", 0.0)`), whereas per-image errors on an initialized helper (`[OCR_ERROR]...`, `-1`, `"error:..."`) may NOT set `review_required=True` (`M11:5–53`, `M15:14–53, 176–193`).
   - Qwen CUDA OOM (`M15:90–134`) calls `empty_cache()` and retries once at 512px keeping original processor; double OOM creates uncached error detail.
   - `json_from_qwen` (`M15:55–65`) strips `<think>...</think>`, first non-greedy `{...}` regex; parse `None` creates uncached error detail (may embed raw snippet in error).
6. **Export Atomicity Distinction & Security**:
   - V1 (`M17:43–91`) writes each CSV and summary via temp file + `os.replace` **individually**: each file replacement is atomic, **NOT** the multi-file snapshot publication as a whole (crash between replaces can skew file generations). Core CSVs omit `row_index` (present in JSONL).
   - V2 exports sanitize spreadsheet formula prefixes (`=`, `+`, `-`, `@`) without mutating input files and redact logs (no OCR names, URL tokens, credentials, raw prompts).
7. **Progress Validation**:
   - Strict non-negative integer counts, strictly increasing `seq`, no transitions out of terminal states (`COMPLETED`, `FAILED`, `CANCELLED`), no direct `CREATED -> COMPLETED` jump when `total_rows > 0`. Unspecified intermediate V2 transitions remain pending contract approval.

---

## 3. Reconciled Regression Test Matrix (`manifest.json` v1.1.0)

| ID | Category | Scope | Priority | V1 Verified Behavior (`LEGACY_AUDIT.md`) | V2 Expected | Pending |
|---|---|---|---|---|---|---|
| `FX-INP-001` | `input_schema` | `engine_invariant` | P0 | UTF-8 BOM `;`, exact 6 cols, 20-hex `row_signature` (`M7:3497-3515`) | Valid, 6 cols preserved | — |
| `FX-INP-002` | `input_schema` | `V2_approved_direction` | P0 | Not supported (`M7:3497-3512`) | Valid CSV `,` (byte-repro) & XLSX (semantic-repro) | — |
| `FX-INP-003` | `input_schema` | `engine_invariant` | P0 | Validation error (`M7:3497-3512`) | Validation error, no guessing | — |
| `FX-INP-004` | `input_schema` | `V1_parity` | P0 | `split_urls` trim/order-dedup `\|`, first `personalized` wins (`M13:10-11`, `M15:136-163`) | `PER` | — |
| `FX-INP-005` | `input_schema` | `V1_parity` | P0 | Thumbnail only if 0 designs decoded; decoded design + Qwen fail never falls back (`M13:75-98`) | Same | — |
| `FX-CACHE-001` | `cache_context` | `V1_vs_V2_divergent` | P0 | `SHA-256(size\|rgb)` hit reuses old label/reason; restore row first-wins vs cache last-wins (`M15:11-12,90-134`, `M17:5-42`) | Context-aware cache key | — |
| `FX-MEDIA-001` | `media_download` | `engine_invariant` | P0 | 3 tries, 10/35s, 30MiB, 401/403/404 break vs 410 retry, `MAX_IMAGE_PIXELS=180M` (`M5:1-12`, `M13:13-39`) | `failed`, empty label | — |
| `FX-MEDIA-002` | `media_download` | `V1_parity` | P1 | RGBA white-bg RGB, Lanczos 1400, PDF 5p cap (`M13:41-98`) | Same | — |
| `FX-AGG-001` | `aggregation_error` | `V1_parity` | P0 | 2 `fixed` + 1 `personalized` → `personalized`, short-circuit (`M15:136-163`) | `PER` | — |
| `FX-AGG-002` | `aggregation_error` | `pending_PO` | P0 | Valid `fixed` + error detail (`face>0`, `0.0301`) → `personalized(0.0, review=True)`; exact `0.03` → `fixed` (`M15:154-193`) | Valid label + error metadata; review flag TBD | **PO** |
| `FX-AGG-003` | `aggregation_error` | `pending_PO` | P0 | Strict `>0.03` margin, strict `<0.76` review, confidence tie first-wins (`M15:164-193`) | Strictly PER/FIX; tie-break TBD | **PO** |
| `FX-RT-001` | `helper_degradation` | `V1_vs_V2_divergent` | P1 | Missing helper sets `review_required=True`; per-image error may not (`M11:5-53`, `M15:14-53,176-193`) | Explicit `helper_degraded` flag for both | — |
| `FX-RT-002` | `qwen_runtime` | `V1_vs_V2_divergent` | P0 | `<think>` strip, first `{...}`; `None` → uncached error detail (`uncertain`, `0.0`) (`M15:55-65,90-175`) | `failed` (`QWEN_MALFORMED_JSON`), redacted | — |
| `FX-RT-003` | `qwen_runtime` | `V1_parity` | P0 | CUDA OOM → `empty_cache()` + 1×512px retry; double OOM → uncached error detail (`M15:90-163`) | Same | — |
| `FX-CP-001` | `checkpoint_resume` | `engine_invariant` | P0 | Row first-wins except `failed->classified` upgrade; cache last-wins; M5 retries failed vs R5 skips (`M5:31`, `R5:31`, `R9:10141-10167`, `M17:5-42`) | Independent pending conservation | — |
| `FX-CP-002` | `checkpoint_resume` | `engine_invariant` | P0 | `M17:5-42` skips malformed/signature-error JSONL lines; retains valid prefix | Quarantine malformed tail + warning | — |
| `FX-CP-003` | `checkpoint_resume` | `V1_vs_V2_divergent` | P0 | `run_signature` (16-hex) omits prompt/helper/retry (`M5:35`, `M17:5-42`) | Full config/prompt/model fingerprint | — |
| `FX-EXP-001` | `export_roundtrip` | `V1_vs_V2_divergent` | P0 | Per-file `os.replace` atomic, NOT whole multi-file snapshot; core CSV omits `row_index` (`M17:43-91`) | Sanitized CSV/XLSX + redacted log + snapshot gen | — |
| `FX-PROG-001` | `mock_backend_progress` | `V2_approved_direction` | P1 | N/A (`R21` stdout logs only) | 4 progress lifecycles; unspecified transitions pending contract | — |
| `FX-V2-001` | `v2_policy_style` | `V1_vs_V2_divergent` | P0 | Prompt rule A allows no-face photo, but uncertain + `face=0` → `fixed` (`M15:1-9,164-175`) | `PER` (textual descriptor only, not proven Qwen) | — |
| `FX-V2-002` | `v2_policy_style` | `V1_vs_V2_divergent` | P0 | Illustration exception conflicts with rule B (`M15:1-9`) | `PER` (custom illustration with name) | — |
| `FX-V2-003` | `v2_policy_style` | `V1_parity` | P0 | `fixed` (`M15:1-9`) | `FIX` | — |
| `FX-V2-004` | `v2_policy_style` | `V2_approved_direction` | P0 | `fixed` (`M15:1-9`) | `FIX` (commercial sports fan art, no public-figure inference) | — |
| `FX-V2-005` | `v2_policy_style` | `V2_approved_direction` | P0 | `personalized` (`M15:1-9`) | `PER` (custom sports portrait with name) | — |
| `FX-V2-006` | `v2_policy_style` | `pending_PO` | P1 | No pet-cutout rule in `M15:1-9` | Pending PO (pet stock vs personal pet) | **PO** |
| `FX-V2-007` | `v2_policy_style` | `V2_approved_direction` | P1 | `personalized` (`M15:1-9`) | `PER` (commemorative collage) | — |
| `FX-V2-008` | `v2_policy_style` | `pending_PO` | P1 | `fixed` (`M15:1-9`) | Pending PO (ambiguous house/car/object) | **PO** |
| `FX-V2-009` | `v2_policy_style` | `V1_vs_V2_divergent` | P0 | Prompt-only mockup instruction (no crop, `M13:75-98`); uncertain + `face=1` → risk `personalized` (`M15:1-9,164-175`) | `FIX` (ignore mockup model) | — |
| `FX-V2-010` | `v2_policy_style` | `V1_parity` | P1 | Tarot `fixed`; real-person photo at religious event `personalized` (`M15:1-9`) | Same (`FIX` / `PER`) | — |
| `FX-V2-011` | `v2_policy_style` | `pending_PO` | P2 | Photorealistic exception → `fixed`/`uncertain` (`M15:1-9`) | Pending PO (realistic painting with ambiguous name) | **PO** |
| `FX-GUARD-001` | `policy_guardrail` | `engine_invariant` | P0 | Guardrails enforced | No editable proof, no Final QA auto-relabel, no count hardcoding | — |

---

## 4. Proposed Integration Hooks (For C02 / C04 / A03 / C05)

- **C02 (V1 Parity Extraction — G1b)**: Use `tests.fixtures.synthetic.generator.generate_all` + `oracle_validators.validate_conservation(..., schema_mode="v1_legacy")`, `merge_checkpoint_legacy_v1`, and `rebuild_image_cache_legacy_v1` in differential tests against extracted `src/` modules.
- **C04 (V2 Policy — G3)**: Bind `FX-V2-001..011` to V2 prompt/aggregation tests; keep the 5 `pending_PO` cases unlocked until explicit PO signoff.
- **A03 / C03 / C05 (UI, IO, Remote PoC & Integration — G2/G4/G5)**: Use `validate_conservation(..., schema_mode="v2_public")`, `merge_checkpoint_v2_idempotent`, `validate_mock_progress_scenario`, and `input_formula_injection`.

---

## 5. Independent Benchmark Protocol Draft (For G6 Preparation)

1. **Frozen V1 Baseline & Versioned Adjudication**: Keep original V1 workbook (600 scored rows) and human labels strictly immutable; any V2 re-adjudication lives in a new versioned adjudication table (`sample_id`, `v1_human_label`, `proposed_v2_label`, `rationale`, `adjudicator`, `date`, `policy_version`).
2. **FN78 Dev-Only Rule**: `FN78` is strictly a development/error-analysis subset — never an independent holdout.
3. **Independent Holdout Stratification**: Pre-register sample size and strata across all 6 providers, baseline classes (`PER`/`FIX`), hard V2 styles, and recoverable previously failed rows before tuning.
4. **Template & Duplicate Separation**: Cluster by image hash and title/template similarity before splitting to prevent dev/test leakage.
5. **Blind Human Labeling**: Annotators label blind to V1/V2 AI predictions using frozen V2 written guidelines; PO adjudicates disagreements.
6. **Freeze Protocol**: Hash-lock holdout manifest, authorized media snapshot, exact 4-model revisions, package versions, and policy version before running evaluation.
7. **Sampling Weights & Paired Estimates**: Preserve original V1 weights (`sum = 3,882`) on the 600-row paired benchmark; never reweight by new V2 predictions. Report raw, weighted, and independent holdout metrics separately with per-provider breakdowns.
8. **Coverage & Abstention**: Report coverage separately; define all-cohort denominator before run; never silently drop hard or failed rows.
9. **Hardware & Performance Profiling**: Measure cold vs warm runs, one optimization variable at a time (1 GPU baseline → 2 workers → batching), reporting wall time, rows/h, p50/p95, per-stage timings, peak VRAM/RAM, utilization, and failure rates.
