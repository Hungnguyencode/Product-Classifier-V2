# TASK A01 — Independent Regression Fixture Design (Antigravity)
Read AGENTS.md, PROJECT_SPEC.md, CLASSIFICATION_POLICY.md, ACCEPTANCE_CRITERIA.md, BENCHMARK_BASELINE.md, ARCHITECTURE.md. Start from same approved base as Codex in separate worktree/branch research/test-fixtures. Record base commit. Codex is auditing core; do not depend on unreleased engine or edit core. Your first task is independent test design, not UI or actual AI benchmarking.

## Work
Create small, deterministic, synthetic test corpus with no customer content: CSV semicolon/comma UTF-8 BOM and XLSX if openpyxl available; required columns, missing/empty invalid input, non-ASCII, multi-URL separator/duplicate URL, same pixels in separate rows/source contexts. Use reserved example.invalid URLs and mock download outcomes (never network), simple synthetic raster/PDF where practical. No real personal images/names from source; fictional names or neutral placeholder fixture data. Make expected V1 legacy behavior distinct from V2 approved policy expectations; unresolved rule tie-breaks explicitly pending PO. Do not rewrite any human benchmark. Document expected row-level invariants, status/error separation, export round-trip, interrupted checkpoint, malformed JSON, OOM mock, partial valid/error, helper degradation, cache context and multi-image any PER. Add mock backend progress scenarios; no implementation of actual backend/UI.

Create fixture manifest with ID, purpose, inputs, expected status/label, policy scope (V1/V2/pending), rationale and test priority. For V1 assertions, point to notebook cell/function if independently verified, otherwise mark pending C01. For V2 style cases, cover family photo without visible face, custom illustration with name, generic typography, commercial sports fan art vs custom sports, pet stock vs personal, collage, ambiguous house/car, mockup person. Use textual evidence descriptors/mock predictions for visual policy cases rather than claiming synthetic drawings validate vision accuracy. Do not make real AI accuracy claims. Include independent benchmark protocol draft: stratification, blind labeling, template separation, FN78 dev-only, freeze, sampling weights, coverage and independent evaluation.

## Scope / deliverables
Allowed: tests/fixtures/synthetic/**, tests/fixture_checks/**, docs/qa/** only. Do not edit Codex docs/audit or tests/audit, AGENTS, shared handoff, original sources, src, GPU, policy or UI. No upload or network. No merge.
- tests/fixtures/synthetic/manifest.json plus small fixtures/generator.
- tests/fixture_checks/ tests validating fixture integrity and invariant oracle structure, runnable independent of engine; actual command/results.
- docs/qa/REGRESSION_PLAN.md (test matrix and expected behaviors, pending items, integration hook proposals).
- docs/qa/A01_REPORT.md (changed files, branch/base/commit, commands, results, skips, risks and next handoff).

## Acceptance
Fixture corpus reproducible and entirely synthetic; includes required input, output, error, resume, cache, aggregation, mock progress and V2 cases. All known unknowns marked pending; tests executed and their limited meaning clear. No claims of engine passing because fixtures pass. No overlapping edits with Codex. Stop after A01; PO and Codex review before engine integration. Return concise Vietnamese report and commit/diff summary.
