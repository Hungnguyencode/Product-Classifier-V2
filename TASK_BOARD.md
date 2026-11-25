# TASK BOARD — 2026-11-25
| ID | Owner | Scope | Dependency | Status / deliverable |
|---|---|---|---|---|
| F00 | PO + ChatGPT | foundation, requirements, source inventory | none | Draft ready; PO review |
| C01 | Codex | read-only legacy audit + offline audit checks | G0 | Ready after approval; docs/audit/ |
| A01 | Antigravity | independent synthetic fixture corpus and oracle/test plan | G0 | Ready after approval; tests/fixtures/synthetic + docs/qa/ |
| C02 | Codex | extract exact V1 engine, differential tests | C01 + reviewed A01 + G1 | Blocked |
| C03 | Codex | remote interface and official Kaggle PoC | G1b + permission | Blocked |
| A02 | Antigravity | independent remote feasibility/QA | G1b + permission | Blocked |
| C04 | Codex | V2 policy, isolated GPU optimization | G1b + G2 decision | Blocked |
| A03 | Antigravity | UI, IO, progress on agreed contract | interface freeze | Blocked |
| C05 | Codex | integration, jobs, cache/recovery | C04 + A03 | Blocked |
| QA06 | Team | benchmark, independent holdout, performance | integrated release candidate | Blocked |
| R07 | Team | packaging, on-machine test, signoff | G6 | Blocked |
C01 branch audit/legacy-pipeline; A01 branch research/test-fixtures. No shared file edits in parallel; no merge before review. Remaining branches proposed only; exact names may be set by Codex.
