# HANDOFF — 2026-11-25

Current checkpoint is G2 PoC preparation. Main at `0f9a4e1` contains the reviewed G1b kit `c9cf605` and A02 `b08b085`. The G1b kit builds on reviewed C02 and A01b. PO reports the Kaggle synthetic run loaded all four models and matched 24/24 V1 rows, with 9 PER, 12 FIX, 3 failed, zero differing rows and zero recorded model errors. The extracted engine took 154.20 s, 6.42 s/row, and peaked at 3.41 GiB of allocated PyTorch GPU memory. Real customer-media parity remains pending.

C01 verified 4,409 rows, 5,561 intra-row-deduplicated URL occurrences, final counts of 514/3,368/527, the 600-row benchmark, and 4,015 checkpoint records plus 394 unseen. Historical elapsed time and recovery stages still lack full source logs. Original private files and labels remain unchanged.

C03 added local staging, a private official-CLI launch path, status and result reconciliation, and synthetic clean stop/resume. The local run recorded 123 passed and one direct PDF skip on this host. No C03 Kaggle job or transfer was performed. See the [UI contract](docs/engineering/C03_CONTRACT.md), [PoC guide](verification/c03/README.md) and [C03 report](docs/engineering/C03_REPORT.md).

Next dependency is written run approval and provider permission. Run the two synthetic attempts, confirm private visibility, download and reconcile the clean-stop checkpoint, and record actual logs and quota before the G2 decision. Authorized-media verification requires separate permission and an approved snapshot.
