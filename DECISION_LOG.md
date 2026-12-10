# DECISION LOG
| ID | Decision | Source/owner | Status |
|---|---|---|---|
| D01 | Artwork for print, PER/FIX, technical FAILED | PO master context | locked |
| D02 | Four models, no fifth/fine-tune | PO master context | locked |
| D03 | Original notebook exact parity before V2 | PO master context | locked |
| D04 | V2 style cues; no editable proof; no Final QA auto relabel | leader via PO context | locked direction |
| D05 | Freeze benchmark V1; separate adjudication & holdout | PO master context | locked |
| D06 | Local app, interchangeable backend, Kaggle PoC only | PO master context | locked direction |
| D07 | Company permission before cloud; no quota evasion | PO master context | locked |
| D08 | Python modular, SQLite/JSONL, Streamlit candidate | architect proposal | pending review |
| D09 | C01 audit-only; A01 synthetic fixtures first; no UI yet | architect proposal | pending PO review |
| D10 | Context-aware cache and config fingerprint | architect risk proposal | pending parity + tests |
| D11 | V2 rule priority/tie-break and mixed error behavior | architect draft | pending PO cases |
| D12 | Keep private originals outside Git | architect privacy proposal | pending company process |
| D13 | RC.27 uses Policy C byte for byte; hard cases are only flagged for review (label unchanged, confidence <= 0.6) | PO request 10/12/2026; 11,965-row experiment | adopted for RC.27; measured on the 160-row L4 benchmark (RELEASE_NOTES_RC27 4c-4f) |
| D14 | 7 Key Fob athlete-merchandise rows of the RC.27 sample are FIX (resellable unchanged); decided by design content, not product type; custom Key Fobs stay PER; no rule by product_type/title/provider/row/URL; QA reference updated with previous label kept; experiment outputs untouched | PO 10/12/2026 | adopted; no code or policy change |
| D15 | `needs_review` kept unchanged in RC.27; label-token probability measured (AUC 0.64-0.68) but not adopted | PO 10/12/2026 | deferred; needs an independent labelled set |
Future entry: date, decision, reason, alternatives, impact, evidence, approver, policy/config version. No implied approval from this document.
