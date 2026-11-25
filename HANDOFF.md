# HANDOFF — 2026-11-25

Current phase is G1b verification preparation. C01 and A01 were reviewed. C02 `5e3ec5c` and A01b `4db6bce` are present in approved integration base `3f25497`. PO reports independent offline verification of 113 passed with zero skips, including direct PDF rasterization. This branch adds a self-contained verification notebook and a 24-row synthetic corpus. See [kit and execution guide](verification/g1b/README.md) and [offline report](docs/engineering/G1B_KIT_REPORT.md).

C01 verified 4,409 rows, 5,561 intra-row-deduplicated URL occurrences, final counts of 514/3,368/527, the 600-row benchmark, and 4,015 checkpoint records plus 394 unseen. Historical elapsed time and recovery stages still lack full source logs. Original private files and labels remain unchanged.

The local run with the kit recorded 117 passed and one PyMuPDF skip. No Kaggle job, model download or customer-media transfer was performed. Next, PO can run the synthetic notebook on a T4 and review the downloaded report. Real-media parity requires a separately authorized snapshot and completed model comparison. Full G1b approval and subsequent phases remain pending.
