# Cowork adapter changelog

## Public preview corrections — unreleased

The public preview preserves the adapter lineage at **1.2.0-Cowork**. Its component
version is independent of the proposed Python core candidate. The preview replaces
personal qualification narratives with generic documentation and adds a bounded
helper correction: rechecking an empty extraction manifest or a file that was not
successfully extracted must return an incomplete/failing result, never ALL SAME.
Extracted review text is also written as the exact UTF-8 bytes recorded in its
receipt, preventing Windows newline translation from invalidating an unchanged extraction.
Offline helper regressions are separate from a real Cowork session qualification.

## 1.2.0-Cowork — development lineage, November 28, 2026

- Added `crosscheck-documents` for uploaded or connector-read Word, PDF, and text documents.
- Added uploaded-code review without a GitHub source.
- Added source receipts using SHA-256 for uploads and provider fingerprints where available.
- Added document extraction, bounded windows, quotation checks, source rechecks, and helper scripts packaged beside all three skills.
- Documented fallback when reliable extraction is unavailable, and the limits of partial windows.
- Developer qualification found extraction-layout and partial-window interpretation failures, and recorded corrections. That qualification is historical development evidence, not a public benchmark or a guarantee of semantic correctness.

## 1.1.0-Cowork — development lineage, November 28, 2026

- Introduced byte receipts checked against source fingerprints read independently by the coordinator.
- Moved line numbering, windowing, and quote matching into deterministic helpers.
- Required the verifier to revisit source fingerprints and save a Review Record.
- Developer exercises identified Windows CLI text-encoding and selected-session issues in the Python core. The public core candidate includes proposed corrections and regressions.

## 1.0.0-Cowork — development lineage, November 28, 2026

Initial code-review and verification workflow adapter.

## Evidence limits

The source development record describes live Cowork experiments. No new Cowork worker,
connector, upload, or document session was run by preparing this public preview.
Core pytest coverage does not by itself prove this adapter's behavior inside Cowork.
The new offline helper tests exercise deterministic helper behavior only. The public
preview includes no actual client documents, internal skill scores, or private review
records from those experiments.
