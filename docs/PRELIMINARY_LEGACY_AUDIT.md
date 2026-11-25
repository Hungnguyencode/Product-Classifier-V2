# Preliminary static legacy audit — verified, not GPU execution
Cell numbers are zero-based notebook JSON indices. Main = Product_Classifier_Kaggle_Qwen35_Multivision_FIXED.ipynb; Resume = Product_Classifier_Kaggle_RESUME_4015_DETAILED_LOG.ipynb.

| Component | Main / Resume | Observed |
|---|---|---|
| Dependency | 2,3 / 2,3 | Version ranges, not full lock; executed transformers 5.20.2, HF hub 1.33.0, Pillow 12.3.0 |
| Config | 5 / 5 | 4 download workers, 8 row prefetch, 20 export interval; Resume disables retry of failed |
| Dataset | 7 / 7 | Embedded zlib/base64 CSV byte-identical to supplied root; SHA-256 verified |
| Restore | — / 9 | 4,015 unique records, row/dataset/run signatures match; 336 PER, 2,987 FIX, 692 failed; 394 missing |
| Qwen | 9 / 11 | NF4 double quant, float16, cuda:0, SDPA, eval |
| Helpers | 11 / 13 | RapidOCR, YuNet threshold .84/NMS .30, CLIP 11 captions CPU; helper failures degrade |
| Media | 13 / 15 | dedup URLs within row; 3 tries, 10/35s timeouts, 30MiB cap; PDF first 5 pages, image max 1400, EXIF/RGB white alpha; thumbnail only if no design decoded |
| Policy/inference | 15 / 17 | prompt, OCR/face/CLIP, Qwen 768, 512 OOM retry, greedy max 220 tokens, JSON parse; image hash cache; any PER short circuit |
| Checkpoint/export | 17 / 19 | JSONL fsync every row; validate dataset/run/row signature; atomic CSV/summary replace; internal needs_review overlaps labels |
| Main loop | 19 / 21 | parallel download, sequential inference; Resume detailed logs, same core |
| Summary | 21 / 23 | conservation assertions |

All 11 code cells in `download` match main exactly. Core model/media/policy/checkpoint cells in Resume match main exactly; config, loop and inserted checkpoint differ. Dataset SHA256: 60c7de98789413a5ac69a20ecfe78ba0c22682fa31a36bc723ad45865309f4fe. Embedded checkpoint SHA256: 4bab1309d202639fd803ae8a8e5b03cdaa9cb985063a6766e46b963dedf17997. Run signature 3239b5574d794880. Static parsing used no notebook execution, no network, no model.

## Risks for C01 to reproduce with fixtures
- Cache keys normalized image bytes only while prompt includes title/type and source (thumbnail vs design). Identical pixels may reuse wrong semantic context. Checkpoint reconstruction also reuses cached details. Separate fix from V1 parity.
- A failed image returns internal uncertain; combine_row rejects all-error group but mixed valid/error details can still influence selection. Test mixed valid FIX/error and valid PER/error; distinguish error from valid uncertain in proposed V2.
- Run signature omits prompt/config/model revisions beyond version/IDs/PDF cap; potential stale checkpoint. Audit complete fingerprint strategy, retain compatibility for frozen V1.
- Helper missing and OCR/CLIP/face failures can be degraded differently; test flags and observability; no silent success at production gate.
- All designs downloaded before classification; early PER only stops inference, not already attempted downloads. PDF truncation and thumbnail fallback reviewed. No explicit persistent URL download cache; image result hash cache exists. Audit ordering/concurrency and resume preservation of first valid result.
- 527 final failed includes MODEL_UNCERTAIN; recovery/postprocess logic unavailable, don't assume final CSV is direct output of core notebook.
- Runtime: file download has running cell metadata, no final timing; exact 12h claim needs Kaggle log.
