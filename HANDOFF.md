# HANDOFF — 2026-11-25

Current checkpoint is C04 offline review. Base `4416856` contains the reviewed C03 backend and A03 UI. The PO-confirmed G1b synthetic run loaded all four models and matched 24/24 V1 rows. C03 technical PoC processed 10 rows first and 14 on resume, with matching checkpoint SHA-256 and final 9 PER, 12 FIX, 3 failed. Two T4 devices were detected. Peak PyTorch allocated memory was approximately 3.4 GiB on the active GPU. Provider authorization and real customer-media parity remain open.

C01 verified 4,409 rows, 5,561 intra-row-deduplicated URL occurrences, final counts of 514/3,368/527, the 600-row benchmark, and 4,015 checkpoint records plus 394 unseen. Historical elapsed time and recovery stages still lack full source logs. Original private files and labels remain unchanged.

C04 adds an opt-in V2 engine with separate feature and context caches, transactional resume and one or two Qwen workers. V1, C03 and A03 modules remain unchanged. The offline checks account for 119 passed after rerunning the loopback-only UI test, plus one PyMuPDF skip. See the [C04 engine contract](docs/engineering/C04_CONTRACT.md), [benchmark kit](verification/c04/README.md) and [C04 report](docs/engineering/C04_REPORT.md).

Next dependency is authorized GPU benchmark execution, comparison of the three measured arms, and PO review of outstanding ambiguous policy cases. An approved media snapshot and provider permission are required before any customer-media or remote run. C04 completed offline preparation and stopped before remote benchmarking or merge.
