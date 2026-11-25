# TASK C01 — Legacy Pipeline Audit (Codex Technical Lead)
You are the technical lead of Product Classifier V2. Read AGENTS.md, PROJECT_SPEC.md, CLASSIFICATION_POLICY.md, ARCHITECTURE.md, BENCHMARK_BASELINE.md, ACCEPTANCE_CRITERIA.md, HANDOFF.md and docs/PRELIMINARY_LEGACY_AUDIT.md. Start from PO-approved base on branch audit/legacy-pipeline. Record base commit. This task is audit-only, not engine implementation.

## Sources
Read original files in legacy/private: Product_Classifier_Kaggle_Qwen35_Multivision_FIXED.ipynb, Product_Classifier_Kaggle_RESUME_4015_DETAILED_LOG.ipynb, download (JSON notebook), merged_designs_02-11-26.csv, final_personalized.csv, final_fixed.csv, final_failed.csv, Product_Classifier_Benchmark_600_Design_Sat_Human_Label.xlsx, FN_78_AI_FIX_Human_PER_review (1).xlsx. Verify source hashes against evidence/SOURCE_MANIFEST.json. If missing, report exact filename; don't invent or reconstruct sources. Never execute notebook bootstrap wholesale; safely parse JSON/AST literals and verify checkpoint bytes. No external URL calls/model loading, cloud upload or credential requests.

## Work
1. Trace every executable cell and function in both notebooks: dependency, config, embedded data, model setup, media download/retry/limits, PDF/image preprocessing, RapidOCR, YuNet, CLIP captions and scores, exact Qwen prompt/metadata/generation/parser/OOM, cache, aggregation including uncertain/error and thumbnail, checkpoint and exports. Distinguish code from markdown and observed outputs. Preserve exact V1 prompt and decision order; cite cell index/function/line. Compare `download` and Resume, identify changes and actual runtime evidence. Verify embedded 4015 checkpoint by hash, unique indices, dataset/run/row signatures and status counts; prove 394 missing vs failed. Verify final row conservation and benchmark metrics; separate final recovery from initial core. Do not run actual artwork URLs.
2. Build dependency/lineage map and proposed extraction mapping, with exact frozen V1 behavior and candidate interfaces. Identify V1 code vs V2 business changes vs optimization. Audit context-blind image cache, mixed invalid/valid aggregation, limited run fingerprint, helper degradation, queue memory, resume order, PDF truncation, URL auth and privacy. Do not repair these in this task. Propose differential tests using mocked dependencies/fixtures and an authorized frozen media plan. Note missing Postprocess/Recovery/QA and timing evidence. No Final QA prompt reuse.
3. Write reproducible offline audit checks (no GPU/network): source integrity, root/final indices and six fields, checkpoint signatures/counts, core cell equality, benchmark metrics. Tests should be runnable from repo root with documented dependency commands; use private fixtures by path, never copy customer data into git. Use synthetic stubs for edge cases if needed. Report skipped tests and limitations. No new code in src/.

## Allowed changes
Only docs/audit/** and tests/audit/**. Do not edit foundation files, legacy/private, src, task board, shared handoff, or Antigravity tests. Do not merge. Do not modify policy, labels, benchmark, model IDs, output data or infrastructure. Work in isolated branch.

## Deliverables
- docs/audit/LEGACY_AUDIT.md: source manifest checks, lineage cell/function map, observed code/config and runtime evidence.
- docs/audit/EXTRACTION_PLAN.md: proposed module/interface map, parity strategy, dependency/sequence and risk register with test plan.
- docs/audit/C01_REPORT.md: changes, commands, actual test results, missing inputs, unresolved risks, branch/base/commit and go/no-go recommendation for C02.
- tests/audit/ reproducible offline checks and run instructions. No customer rows/raw OCR/URLs in reports.

## Acceptance
All provided sources inspected and integrity accounted for, verified 4409 root/final conservation, 4015 checkpoint + 394 unseen, benchmark metrics independently reproduced, exact core map and config, explicit V1/V2 differences and known failure modes. Tests actually run, outputs summarized without PII. If blocked, state which gate cannot pass. Stop after C01; await PO review, no C02 or GPU PoC implementation. Return concise Vietnamese report with commit and diff summary.
