# BENCHMARK BASELINE — frozen V1
## Source verification (local static audit, 2026-11-25)
Root 4,409 rows, six providers; 5,568 raw nonempty design entries, 5,561 after exact trim/dedup within each row; not globally unique. Final files 514 PER / 3,368 FIX / 527 failed. Coverage 3,882/4,409=88.05%. 4,409 unique zero-based indices across final files, all six original fields equal root by row_index. Scoring 600 unique rows, AI labels agree with final classified files; 200 AI PER and 400 AI FIX.

| AI vs human | Human PER | Human FIX |
|---|---:|---:|
| AI PER | 190 | 10 |
| AI FIX | 78 | 322 |

| Metric | Raw 600 | Weighted classified population | V2 research target weighted |
|---|---:|---:|---:|
| Accuracy | 85.33% | 82.61% | >=90% |
| PER precision | 95.00% | 95.89% | >=90% |
| PER recall | 70.90% | 42.97% | >=80% |
| PER F1 | 81.20% | 59.35% | >=84% |
Weighted cells TP 492.885692, FP 21.114308, FN 654.124881, TN 2713.875119; weights sum 3882. Formula: sum weight by confusion cell, then compute metric. Coverage separate, not an accuracy metric. Weights from Scoring are tied to original sampling strata (AI V1 label/provider); preserve these for paired V2 estimates on same benchmark, never reweight by new prediction. Failed/unavailable V2 records: report paired cohort, failures and coverage separately; define all-cohort denominator/abstention treatment before run; no dropping hard samples silently. Weighted estimates do not describe all failed rows or new independent data.

## Freeze and split
Do not edit original workbook or human labels. Use new versioned adjudication table with sample ID, old label, proposed V2 label, rationale, adjudicator, date, policy version; preserve V1. FN78 review is a development/error-analysis subset; not held-out. Independent sample plan: pre-register provider/label strata and sample size, include hard styles and previously failed cases if recoverable, blind human labels, avoid duplicate/template leakage across dev/test, freeze before model tuning. Report denominators, raw/weighted metrics, per provider, confidence intervals where applicable and template clusters. Do not claim V2 target achieved without actual evaluation.

## V1 historical stages (master context; only final outputs verified)
Initial 373/3343/693; postprocess 506/3224/679; final 514/3368/527. Historical Final QA flagged 382, including 366 proposed fixed public figure; no auto relabel. Missing stage notebooks/logs: not independently verified. Final failed groups: 404=248, 403=165, connect timeout=80, over 140MB=21, 401=5, non-HTTP=4, non-JPEG pixel limit=2, not media=1, MODEL_UNCERTAIN=1. Last code is a semantic/technical ambiguity; audit it rather than assume all failures download-only.

## Runtime baseline provenance
Master context: 4,015 in 43,212.5s (~10.76s/row, ~334.5 rows/h), 13h11 estimated overall initial classification. `download` confirms Tesla T4 model load and all 3 helpers available, but its running cell lacks completed duration/end time. Exact elapsed and Resume runtime not independently proven from these files. Embedded checkpoint proves 4,015 records and 394 unseen rows, not wall time. Do not present estimated full run as measured. Need original Kaggle run log/metadata for verification.
