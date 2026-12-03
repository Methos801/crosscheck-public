# Changelog

## 0.3.0 — Public advisory runtime update

- Cancel a session-owned run while another client finishes. Late results and delayed follow-ups cannot complete the cancelled owner's work.
- Recompute dependent reviews when files and callers change. Recover review tickets and repair intent after a restart. Verified cleanup retains the audit and other owners’ working material.
- Qualify local reviewers with paired faulty and clean fixtures. Model roles, output allowances and destination-specific credential consent apply to local routing. Hosted work requires a separate decision.
- The public wheel, Claude Code plugin, Copilot plugin and both marketplace entries now share the release version. Microsoft 365 Copilot Cowork continues on its separate release line.

## 0.2.2 — Public advisory edition

- Review an unpushed working tree using the installed program and an approved local model. The public gate remains advisory and automatic model loading is off by default.
- Keep repository publication checks on the maintainer’s machine. The release preflight checks the outgoing revision and the destination repository’s Actions setting.
- Preserve a complete local reply when a review retries after reaching its output allowance.
- Native editor enforcement remains unqualified. Cowork continues on its separate 1.2.0-Cowork release line.

## Public source demonstrator — November 29, 2026

The public source demonstrator at [Methos801/crosscheck-public](https://github.com/Methos801/crosscheck-public) starts from a reviewed snapshot with fresh history. It was prepared from Python core **0.2.1** and the separate **1.2.0-Cowork** adapter. The source version remains **0.2.2.dev0**. A final **0.2.2** package release, PyPI publication and hosted deployment have not been established by this source-publication entry.

### Preparation scope

- Use advisory gate behavior and no automatic model loading as the public candidate defaults.
- Supply a generic user configuration with cloud endpoint routing and heuristic credential pairing disabled, and endpoint discovery opt-in in the example.
- Correct CLI UTF-8 output and explicit session forwarding for delegated prompts and verification records; validate those behaviors with targeted regressions.
- Require the installed-package CI smoke test to distinguish an intended `BLOCK` from a generic command error.
- Reject Cowork rechecks that have an empty manifest or no successfully checked content, and add targeted offline helper regressions.
- Replace broad host compatibility and enforcement claims with versioned evidence labels and a native-host verification protocol.
- Provide synthetic mechanism demonstrations, a locally served presentation, an architecture explanation and complete source references.
- Add contribution, support, security, evaluation, and controlled-promotion guidance.
- Remove private deployment details, internal paths, unrelated repository links and private run material from the selected public snapshot.

### Evidence status

The prepublication MIT candidate recorded 105 passing local tests and an eight-job Linux/Windows CI matrix. Those dated records describe the checked preparation files, including the prepublication README and wheel. Inspect the [public CI workflow](https://github.com/Methos801/crosscheck-public/actions/workflows/ci.yml) for the actual public commit's build, installation, smoke and regression results. Native coding-host stop/resume qualification and a comparative quality/cost benchmark remain separate pending work.

### Component history relevant to the design

Core 0.2.1 added machine-wide request coordination, endpoint load serialization, early host delegation, and resilience to failed workers. Core 0.2.0 strengthened deleted-file scope, session continuity, stale-ticket handling, verification outcomes, malformed review rejection, configuration trust boundaries, and ledger integrity checks.

Cowork 1.2.0 added the document-review skill and an uploaded-code route. It uses receipt and extraction helpers within a workflow; it does not provide the Python core's local endpoint routing or native stop hooks. Its previous qualification uncovered additional CLI and extraction issues, which inform the public candidate's acceptance tests.

### License and release scope

MIT is adopted in the root [LICENSE](LICENSE), copyright (c) 2026 Jacob Davis. Public updates must retain the license notices, accurate evidence and experimental-host labels. A hosted site or package release is a separate publication choice; the demonstrator makes no performance or support guarantee.
