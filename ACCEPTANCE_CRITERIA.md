# ACCEPTANCE CRITERIA — phase gates
| Gate | Required evidence | Pass condition |
|---|---|---|
| G0 foundation | source manifest, spec/policy, task ownership, privacy decision | PO confirms scope; missing sources documented; no cloud upload |
| G1 audit | cell/function lineage, exact config/prompt, dependency map, checkpoint proof, risk register, reproducible static/fixture tests | 4,015 valid checkpoint records, 394 absent; all tests reported; no policy edit; PO reviews audit before refactor |
| G1b V1 refactor | original vs extracted differential tests on identical fixtures and approved media, per-row diff with evidence | deterministic fixture parity 100% for label/status and review/aggregation behavior; real model differences investigated, not hidden; no unapproved behavior change |
| G2 remote PoC | 20–50 authorized/synthetic rows, official workflow, interruption test, actual logs, data approval/licensing | round trip and reconciliation verified; no secrets/data leak; explicit go/no-go for backend |
| G3 V2 policy | isolated prompt/rule diff, regression cases, FN analysis, independent plan | PO approves each change; no Final QA drift or third business class; no auto relabel |
| G4 local UI | mock backend demo, CSV/XLSX invalid/valid input, progress/export tests | user can complete flow without model configuration; row counts match |
| G5 integration | end-to-end test, retries, crash resume, export round-trip and security tests | no duplicate/missing row; idempotent recovery; error state honest |
| G6 quality/performance | frozen V1, V2 adjudicated, independent holdout, weighted/raw, per-provider, hardware profiling | report actual vs targets; regressions resolved or explicitly accepted by PO; never claim targets as guaranteed |
| G7 release | packaging, install on actual machine, user guide, audit and signoff | PO/company approval, rollback/version provenance and reproducible release |

## Invariants and mandatory scenarios
For complete job, PER+FIX+FAILED=input rows, exactly once per row, original fields retained; for interrupted job, processed+pending=total and partial outputs identified. Valid label only PER/FIX; failed label empty; needs_review flag not a label. Validate invalid/missing columns, duplicate content distinct rows, semicolon/comma/BOM and XLSX, blank and multi URL, thumbnail-only, PDF/page limits, auth/404/timeout/large/corrupt, no helper, Qwen malformed/OOM, uncertain, mixed media errors, cache source context, partial JSONL, changed input/config, interruption and resume, stale poll, export injection. Tests using stubbed inference do not validate AI accuracy. All test logs include command, pass/fail/skip counts, versions, commit; never count unrun as pass.

## Benchmark protocol
Fix corpus, media snapshot/hash where authorized, model revision and versions. Report sample raw and original design weights; independent cohort separately. Performance: cold/warm, one GPU baseline vs two workers vs batching one variable at a time; wall clock including failures, rows/h, p50/p95, stage timings, memory, utilization and setup time. Acceptance targets in PROJECT_SPEC are research targets, PO decides tradeoffs. No 2× speed assertion without measurement.
