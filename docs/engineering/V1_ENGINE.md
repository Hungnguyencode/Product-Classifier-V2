# C02 · V1 engine interfaces and configuration

The importable package lives under `src/product_classifier`. Importing it uses only the standard library. The normal entry point is `run_v1(dataset, output_dir, classifier, mode="main")`. Pass a job-owned output directory and a classifier instance. An alternative media loader, checkpoint input directory, Resume seed, progress consumer, and deterministic executor/completion order are optional.

| Module | Interface and contract |
|---|---|
| `dataset` | `load_dataset(path, max_rows=None) -> Dataset` reads the V1 semicolon UTF-8 BOM CSV and checks the six columns in order. `Dataset.all_rows` covers the full input and supplies the index and signatures. `Dataset.rows` is the selected prefix for orchestration and export. `row_signature(row)` hashes sorted Unicode JSON. |
| `notebook_assets` | `load_embedded_dataset(notebook, max_rows=None)` and `read_resume_seed(notebook)` verify the approved original notebook hash and parse only literal constants. The embedded CSV stays in memory. An optional seed supplies the embedded bytes, signatures and minimum record count from Resume cell 9 to the store. |
| `media` | `MediaLoader(config).load_row(index, row)` returns `row_index, artworks, errors, design_url_count`. Artworks carry the normalized RGB image, URL, source, page and PDF page count. Optional session, PDF backend, sleep and jitter dependencies support offline fixtures. |
| `evidence` | `RapidOCRAdapter.read(image)` gives OCR text, `YuNetAdapter.count(image)` gives a face count, and `CLIPAdapter.score(image)` gives `(scores, top, photo_minus_art)`. Inject adapters per classifier instance. Use `None` to represent disabled helpers and keep V1 sentinels. |
| `qwen` / `prompt` | `QwenAdapter.infer(image, row, ocr, face_count, clip_top, clip_delta, is_thumbnail, image_limit=…)` returns `(parsed_dict_or_none, raw_text_prefix)`. A replacement backend implements this call plus `oom_error` (exception class) and `empty_cache()`. `build_messages` and `json_from_qwen` keep the exact legacy prompts and parser. |
| `classifier` | `V1Classifier(qwen, config=…, ocr=…, face=…, clip=…)` owns the legacy image-detail cache. `classify_image(artwork, row)` returns detail. `combine_row(row, fetched)` returns the complete legacy row result. Cache is cleared at the start of `run_v1` and rebuilt from that job's checkpoints. |
| `checkpoint` / `engine` | `CheckpointStore` supports `restore_seed`, `restore`, `pending`, `append`, `export` and explicit `archive`. `run_v1` restores, exports the initial snapshot, classifies in future-completion order, flushes and fsyncs each result, exports periodically and in `finally`, then returns the summary. Main retries failed rows. Resume skips recorded failed rows. An optional seed runs the original Resume pre-merge before ordinary restore. |

Use explicit `V1Classifier.load(output_dir, config=…, device_index=0)` only in a model runtime with permission to access the required assets. It initializes Qwen, then RapidOCR, YuNet and CLIP. Qwen device assignment is isolated in the adapter and defaults to CUDA 0. Each future independent worker can own a classifier and adapter. Media acquisition can be shared through the `load_row` contract. The current orchestrator uses one caller-thread inference loop. The mutable YuNet detector and image cache belong to that classifier.

## Runtime configuration

| Component | Frozen defaults |
|---|---|
| Orchestrator | 4 download threads, 8-row batches, checkpoint fsync after each result and CSV snapshots every 20 attempts. |
| Media | Connect/read timeout 10/35 s, 3 attempts, 30 MiB per response, first 5 PDF pages, 1400 px decode edge, Pillow max pixels 180M and truncated reads enabled. |
| Qwen | `Qwen/Qwen3.5-4B`, NF4 with double quantization, float16, SDPA, eval. Processor min pixels 224² and max 768². Greedy 220 new tokens, no thinking, pad token from EOS. Retry a CUDA OOM once at edge 512. |
| Helpers | RapidOCR defaults. YuNet `face_detection_yunet_2023mar.onnx`, input 320×320 initially, threshold 0.84, NMS 0.30, top_k 5000. CLIP `openai/clip-vit-base-patch32` on CPU with the original 11 captions. |
| Classification | Review below 0.76. For uncertain with at least one error-free detail, a face plus a rounded margin strictly above 0.03 can produce provisional personalized. Cache hashes normalized pixels and dimensions, independent of title/type/source. |
| Signatures | The dataset SHA-256 covers full input bytes. Row signature is 20 hex chars. Run signature is 16 hex chars over the pipeline version, both hub IDs and PDF cap, with the other original omissions preserved. |

The package declares optional `media`, `models` and `parity` dependency groups in `pyproject.toml`. Provision a compatible CUDA-enabled PyTorch build separately for real inference. The original notebook's environment and model revisions were incompletely pinned. A runtime package lock and an inventory of all authorized model artifacts are prerequisites for a real-media run. Notebook-only pip magic, dependency-range printing, Kaggle paths, tqdm rendering and IPython links are outside the package interface.

## Legacy results and IO boundary

The internal row classification is `personalized`, `fixed` or an empty string for failed. `uncertain` exists in per-image details and aggregation. Review stays in `review_required` and may also duplicate a classified row in `needs_review.csv`. There is no public PER/FIX normalization adapter in C02. The JSONL contains original row indices. The four conventional CSVs keep the original fields and extra columns without an index column. Atomic replacement is per file.

The caller supplies paths in place of notebook directory discovery. Resume progress is a structured callback containing counters and timing. It leaves out provider/title and model evidence. Snapshot data preserves legacy evidence and error strings, so keep these files and any explicit ZIP private. The engine returns conservation counts and preserves V1 restore precedence, including the truncated-tail append defect. See [coverage and outstanding cases](C02_COVERAGE.md).

## Offline invocation

Use the existing workspace Python and dependencies or install from an approved local wheelhouse. The second line is optional for the direct PyMuPDF raster case. Tests patch socket connections and inject synthetic model runtime objects.

```powershell
python -m pip install --no-index --find-links C:/path/to/wheelhouse pytest==8.4.2 openpyxl==3.1.5 Pillow==12.0.0 numpy==2.3.4
python -m pip install --no-index --find-links C:/path/to/wheelhouse "PyMuPDF>=1.25"
python -X utf8 -m pytest -q tests/parity -ra
python -X utf8 -m unittest discover -s tests/audit -p 'test_*.py' -v
python -X utf8 -m pytest -q tests/fixture_checks
```

The checkout must contain the nine private originals for C01 and both verified notebooks for C02. No fixtures or artwork need to be fetched. The PyMuPDF case reports a skip if the library is unavailable. The corresponding stub checks still execute.
