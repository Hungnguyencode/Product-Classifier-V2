# ARCHITECTURE — đề xuất, chưa phê duyệt implementation
```mermaid
flowchart LR
  UI[Local UI] --> J[Job Manager]
  J --> IO[Input / Output]
  J --> DB[(SQLite local)]
  J --> B[Backend interface]
  B --> L[Local GPU worker]
  B --> K[Kaggle batch PoC]
  B --> C[Dedicated cloud future]
  L --> E[Shared AI Engine]
  K --> E
  C --> E
  E --> CP[Job results / checkpoint]
  CP --> J
```
## Boundaries
`io`: validate/normalize input, stable row_index, preserve original fields, safe export. `engine`: download/decode, evidence adapters (OCR/YuNet/CLIP), Qwen, aggregation. `policy`: versioned prompt + aggregation, V1 exact and V2 separate. `jobs`: manifest, durable state, progress, retries, reconciliation. `backends`: interchangeable local or remote adapter. `ui`: only job service, never imports GPU model. SQLite local single writer; JSONL durable worker checkpoint; no shared DB across remote machines. Choose Streamlit vs other GUI after requirements review, not yet locked.

## Contract draft for Codex review
JobManifest: schema_version, job_id, input_sha256, row_count, policy_version, model revisions, config fingerprint, backend, created_at. RowResult: job_id, row_index, row_signature, status, classification (PER/FIX/null), confidence, evidence/reason, source_used, error codes, review flag, attempts, timings, version provenance. External UI maps legacy personalized/fixed to PER/FIX. Job states CREATED/VALIDATED/QUEUED/RUNNING/INTERRUPTED/COMPLETED/FAILED/CANCELLED; separate row status. Backend methods submit(manifest, approved input), poll(job_id), fetch_results(job_id), resume(job_id), cancel if supported. Treat this as draft; no API guarantee yet. Durable result merge idempotent by job+row; checkpoint verifies dataset, config and row signature; atomic replace exports. Input file never mutated.

## Legacy and optimization boundaries
Start with exact V1 code behavior. Cache V1 hash ignores prompt context (title/type/source); log as risk. V2 cache key should include relevant context, model revision, policy/preprocess config, source semantics, bytes/hash; do not silently modify parity. Bound memory and download queues; isolate mutable YuNet per worker or lock. Two GPU workers, batching, and model placement tested in separate commits after parity; one process per GPU is candidate, not guarantee. Profile cold start, download, decode, OCR, face, CLIP, Qwen, checkpoint; measure wall time, rows/h, utilization, p50/p95 latency, peak VRAM/RAM and failures. Same approved corpus across configurations, cold/warm separately. Stop if OOM, drift or worse coverage; report actual data.

## Remote PoC
20–50 rows synthetic or authorized, no company data before written approval. Verify official API/CLI permissions, GPU launch, private job visibility, polling/log, outputs after interruption, quotas/runtime, licenses, company/cloud data rights, retention and secret storage. Treat remote as batch, not permanent service. Checkpoint availability after platform termination is unknown until measured. No workaround for auth or quota. Security review: URL allowlist/provider authorization, redirects and SSRF protection, size/time/decode bounds, output spreadsheet formula injection, redacted logs, data cleanup; assess changes separately from legacy parity. Fail closed on permissions.
