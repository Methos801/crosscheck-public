# CrossCheck for Microsoft 365 Copilot Cowork

**Adapter version reviewed: 1.2.0-Cowork. Public edition: preview, not released.**

This adapter applies CrossCheck's review tree through Cowork workers and receipt-based verification. It is a separate workflow from the Python CLI/MCP core. It provides three skills and a helper distributed with each skill:

| Skill | Role | Inputs |
|---|---|---|
| `crosscheck-cowork` | Scope, acquire, and review code through file and seam workers | Pushed GitHub changes or uploaded code |
| `crosscheck-documents` | Review sections and the whole document against supplied sources | Uploaded or connector-accessible DOCX, PDF, text, or Markdown |
| `crosscheck-verify` | Recheck receipts, coverage, rulings, rehearsals, and worker accounting; write the final Review Record | A review packet produced by either reviewing skill |

The three `scripts/cc.py` copies must remain identical unless a later version deliberately splits their interfaces and tests them separately.

## Scope and receipt types

For GitHub content, the workflow compares the fetched copy's Git blob hash with the source blob identity retrieved through the connector. If the connector cannot return byte-exact content, the workflow discloses the fallback and the weaker evidence; a spot check is not a byte-exact receipt.

For uploaded code or documents, the workflow uses a SHA-256 receipt or a service-supplied receipt as applicable. The helper extracts and numbers content, produces review windows, and re-extracts at verification time. A receipt binds particular content; it does not prove that the reviewer understood it or that extraction preserved every material feature.

The GitHub route covers pushed content the connector can reach. Uploaded routes do not require a pushed GitHub change. Neither route observes an unrelated local working tree continuously.

## Installation pattern

The development record used the Cowork skills directory or a plugin containing `.claude-plugin/plugin.json` and `skills/`. Confirm the path and plugin support in the exact target host before installing.

For the skills-directory pattern, preserve these folder names and the helper beneath each one:

| Destination | Required contents |
|---|---|
| `Documents/Cowork/skills/crosscheck-cowork/` | `SKILL.md` and `scripts/cc.py` |
| `Documents/Cowork/skills/crosscheck-documents/` | `SKILL.md` and `scripts/cc.py` |
| `Documents/Cowork/skills/crosscheck-verify/` | `SKILL.md` and `scripts/cc.py` |

Start a new conversation if the host discovers skills only when a conversation starts. Verify that selected workers actually have the required connector or file tools. Model identifiers in the adapter reflect observed availability in the development environment; confirm them for the current account instead of assuming they are universal.

## What the helper checks

The helper supports receipts, source numbering, review windows, source-text correspondence checks, extraction comparisons, and some mechanical document checks. DOCX extraction attempts to retain emphasis and footnote context. PDF extraction depends on an available extractor, and scanned or unextractable content requires an explicit fallback with its limitations recorded.

The helper normalizes some punctuation and emphasis and permits partial text matches. A confirmed finding therefore does not guarantee exact identity of every word in the complete quotation. Inspect the full quotation and context. A plausible interpretation may still be wrong even when the quotation is authentic. Reviewers need the relevant surrounding source and must disclose whether a section is only part of a longer document. A window boundary must not be mistaken for the end of the document.

For document work, reviewers should not validate legal or other authorities from model memory. They should distinguish supplied source support, independently verified authority where available, and an unresolved claim. The public demonstration must use synthetic or rights-cleared material.

## Recorded evidence

The development record describes parallel workers, tool-access differences between worker types, an end-to-end code rehearsal, an uploaded-code rehearsal, and a long-document rehearsal. It also reports rejection of a planted fake quotation and corrections after extraction and windowing failures were observed.

Those are recorded development observations. The original document material is not included in the public demonstration. The local candidate adds targeted offline helper regressions, including rejection of empty or wholly uncheckable recheck manifests. Historical core tests did not cover this adapter. The new checks do not replace a fresh public-safe rehearsal or establish broad document-support claims.

## Limits

- There is no native stop hook in this adapter. The final verification step runs within the workflow and is not an independent enforcement service.
- There is no persistent Python core ledger or continuous working-tree fingerprint tracking. Staleness is checked through selected receipts and rechecks.
- There is no local-model routing through a local MCP server. Workers use the host's offered models and tools.
- Connector access can differ by worker. Assign acquisition to a worker with verified access; review can use the resulting verified packet.
- A reported `PASS`, `BLOCK`, or `INCOMPLETE` describes the workflow's evidence. It is not an assurance that a document or code change has no substantive defect.

## Qualification before public support

Use a synthetic code change and a rights-cleared long document. Verify missing-source behavior, a real finding, an authentic-but-misleading quotation, a fabricated quotation, changed content at final verification, a section boundary, failed extraction, and a worker with unavailable tools. Record raw sanitized worker outputs and the final verification decision. Do not publish private source text or transcripts.
