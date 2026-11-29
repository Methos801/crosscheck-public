# Demonstrator validation

This is the dated **November 29, 2026, America/New_York, prepublication MIT baseline** for core **0.2.2.dev0**. It distinguishes checks performed on the preparation files, earlier presentation evidence and work that remains unqualified. The preserved [machine-readable record](evidence/validation.json) contains those counts, versions, source hashes, observed gate results and the corrected exporter finding.

The public edition updates publication wording and its README. The old README hash and wheel below identify the preparation version; they do not identify a wheel rebuilt from the public README. Inspect the [public CI workflow](https://github.com/Methos801/crosscheck-public/actions/workflows/ci.yml) for build, installation, smoke and regression results tied to the public commit under review. Historical results are not relabeled as a new public run.

## Hosted-presentation revision checks

The public presentation is now available at https://methos801.github.io/crosscheck-public/. GitHub Pages serves the public `main` branch's `/docs` folder. The repository About website and README provide the direct presentation link; a visitor needs no local server or model account.

For the README revision that adds this public landing page, the full existing suite was run again on November 29, 2026: **105 passed, zero failures/errors/skips, 2 existing dependency warnings, 39.95 seconds**. All 35 captured inputs stayed unchanged during the run. All 34 inputs other than the revised README match the initial public commit. This is documentation and presentation work; runtime behavior and the MIT license are unchanged.

A fresh wheel embeds the revised README. All 20 runtime files match source, wheel, installation and suite inputs. MIT metadata and license bytes match. Installed advisory WARN/exit 0, enforced BLOCK/exit 2, invalid-command rejection and the offline network guard passed; the smoke attempted zero audited connection or name-resolution operations.

Hosted-presentation revision wheel SHA-256:

```text
8919f300823c804461c32c9ff256b5585abb55ca90d471c4f9e912be5d087880
```

Hosted-presentation revision README SHA-256:

```text
aa8b3425e2a771a1e6e1799814d5a8fda30501fc0cc25adb749303a1287770f8
```

The `pages_revision` section in the [machine-readable record](evidence/validation.json) retains these local results and their source hashes. The [public Actions runs](https://github.com/Methos801/crosscheck-public/actions) separately show CI and Pages deployment against each published commit. Earlier source-publication and prepublication results remain below with their original hashes.

## Initial public-source publication checks

After updating the public README and publication wording on November 29, 2026, the existing full suite was run again: **105 passed, zero failures/errors/skips, two existing dependency warnings, 39.04 seconds**. All 35 captured inputs remained unchanged during that run. Runtime code, package configuration and LICENSE still match the reviewed MIT preparation.

A fresh wheel was built and installed from the public copy. All 20 runtime files matched source, wheel and installation. The current public README was embedded in package metadata. The wheel declares `License-Expression: MIT` and `License-File: LICENSE`, and the complete license bytes match the source, build copy and installed file. Advisory WARN, enforced BLOCK, invalid-command rejection and the offline network guard all passed.

Initial public-copy wheel SHA-256:

```text
8ad587395b6889701e4b7288d8d5f4a91666aec9cc86e4ae7c39b38b7b09ace7
```

Initial public README SHA-256:

```text
be3a15668c3cc2d91e1460ccaa1e3baaa3cff1b09423e341914498317f5e162a
```

These are local publication checks. The `public_source_revision` section in the [machine-readable record](evidence/validation.json) retains their exact inputs and observations. Read the public Actions results for CI on the actual published commit. The earlier preparation results below remain preserved as history.

## Recorded prepublication results

| Check | Observed result | Boundary |
|---|---|---|
| Complete regression suite after MIT adoption and the exporter and Cowork corrections | **105 passed, zero failures/errors/skips, two dependency warnings, 40.85 seconds** | Linux, Python 3.12.14, MCP SDK 1.29.0, pytest 9.2.0 |
| Exact source during that run | Runtime, tests, exporter, README, project metadata, LICENSE and all three Cowork helpers stayed unchanged | Hashes are retained; this is a local execution record |
| Public snapshot exporter | **12 boundary cases passed**, included in the 105 | Selected files, changed bytes, path escape, protected paths, symlinks, unsafe destinations and clean Git initialization |
| Preparation wheel | Rebuilt and installed `crosscheck-0.2.2.dev0-py3-none-any.whl` after MIT adoption; preparation README embedded in metadata | Isolated source copy; existing build dependencies reused; this hash predates public wording updates |
| MIT package license | Metadata declares `License-Expression: MIT` and `License-File: LICENSE`; source, build, wheel and installed license bytes match | Metadata version 2.4; full license retained in the wheel and installed distribution |
| Installed package fidelity | All **20 runtime files** match source, wheel and installed bytes; import resolves outside the checkout | Separate virtual environment with system site packages, `--no-index --no-deps`; not fresh dependency resolution |
| Installed advisory gate | **WARN**, exit 0, on an unreviewed synthetic change | Missing review and verification remain visible |
| Installed enforcement gate | Valid **BLOCK** JSON, exit 2, on that same change | Enforcement explicitly enabled |
| Error control | Invalid command also exits 2, but is rejected as a valid BLOCK | Both result structure and process status are checked |
| Guarded installed CLI smoke | **Zero attempted socket or name-resolution operations** | Audit hook rejects and records attempts; the regression suite separately uses synthetic loopback HTTP fixtures |
| Resource demonstration rerun | **Seven scenarios; 28 assertions passed** | Actual core functions with synthetic resource observations; no HTTP/model request, port probe or host-agent launch |
| Evidence demonstration rerun | All **nine expected lifecycle events** passed | Scripted review records and synthetic source, with executed behavioral checks |
| Updated walkthrough | **140 seconds, 1920 × 1080, H.264/AAC narration** | Trimmed blank ending; recorded mechanism explanation, not a native-host session |

The warnings concern an AnyIO pytest private-API deprecation and a Pydantic settings unresolved `lifespan` forward reference. They are dependency warnings, not failed tests. This candidate does not claim to correct them.

The installed-wheel smoke used a fresh preparation wheel built after MIT adoption. All 20 runtime files, the preparation README, project metadata and LICENSE matched the exact inputs captured in that full suite. Package metadata identified MIT, the wheel and installed distribution carried the complete license, and installed metadata matched the wheel. The historical preparation wheel SHA-256 is:

```text
7c58e853226d7fa05ecb06c4eae62b52a17d70a009e685961fa9980d95142adb
```

## A concrete review finding that was corrected

The first exporter inherited Git environment variables during optional initialization. An inherited `GIT_DIR` could redirect Git outside the intended destination. The correction strips inherited `GIT_*` values, disables global/system configuration for initialization and its checks, and verifies the actual worktree and `.git` directory, an unborn `main` branch, no refs and no remotes.

The new regression supplies synthetic hostile repository paths and environment/global/system remote configuration. It verifies that the outside directory remains unchanged and the export receives only its own empty repository. An independent disposable reproduction also checked the corrected behavior.

The public presentation omits the private checkout URL and internal handoff records. The public repository starts from a reviewed snapshot with fresh history. Future imports must preserve that boundary. See [PUBLICATION.md](PUBLICATION.md).

## Windows CI finding and correction

The first private-branch CI run passed all four Linux combinations. Each Windows combination failed the same helper recheck: immediately after successful extraction, the unchanged reviewed copy was reported as changed. The helper had written text through platform text mode, which translated LF to CRLF on Windows, while its receipt hashed the original LF UTF-8 bytes.

All three helper copies now compute the UTF-8 bytes once, write them in binary mode and hash those same bytes. Recheck continues to compare the on-disk bytes independently. The existing regression now asserts exact LF output, receipt-to-disk hash equality, an unchanged successful recheck, and failure after changing either the original or reviewed copy. The failed CI run remains part of the private development record; it is not relabeled as a pass. Consult the subsequent exact-commit CI results for the corrected source.

## Resource decisions

The [retained resource output](evidence/resource-demo.json) preserves the inputs, actual decisions, reasons, source functions and assertions for the displayed example. Fresh runs may produce different review-ticket identifiers.

| Scenario | Actual mechanism shown |
|---|---|
| Loaded eligible worker | Role, loaded state, usable context and configured capacity affect route selection |
| Policy exclusions | Unloaded, role-ineligible, disallowed-cloud and unavailable choices do not become eligible merely because they were listed |
| Proactive partition | Six files become thirteen windows; two small file targets remain local and four whole-file targets become host assignments |
| Contention | Explicit `if-free` loading permission remains subject to configured competing-workload checks |
| Busy local slot | An actual held OS-backed lease produces six host handoffs and zero recorded reviews; release frees the slot |
| No local route | Six handoffs account for all thirteen windows without inventing review evidence |
| Head-level responsibility | Seam review, system review and verification requirements are generated; a brief is not an executed review |

Run from the repository root with Python 3.11 or later and Git available:

```bash
python demos/run_resource_demo.py
```

The fixture executes route, partition, lease and handoff behavior. It does not establish live model suitability, hardware telemetry accuracy, host execution, distributed scheduling, or a quality, speed or cost advantage. Its zero-wait busy-slot case exposes fallback immediately; the normal configured default is 45 seconds.

## Evidence lifecycle

The separate three-file checkout fixture records this sequence:

| Event | Result |
|---|---|
| Current reviews are missing | BLOCK |
| A planted finding and executed failing checks are recorded | BLOCK |
| An old review ticket is submitted after a source edit | REJECTED_STALE |
| Fresh scripted reviews exist but verification is missing | BLOCK |
| Current reviews and executed passing checks exist | PASS |
| A later edit changes reviewed bytes | BLOCK |
| Reviews and checks are refreshed | PASS |
| A newly exercised negative-input check fails | BLOCK |
| That case is corrected and the checks rerun | PASS |

```bash
python demos/run_demo.py
```

The [retained lifecycle record](evidence/gate-demo.json) contains those outcomes. The fixture executes its checks before recording results. The general verification API records supplied evidence; it does not itself execute or authenticate arbitrary commands. A PASS describes the configured evidence for the exercised scope and scenarios.

## Walkthrough and presentation

The updated narrated video retains the ten original chapter boundaries. Its blank ending was removed and export metadata stripped. The [media receipt](evidence/media.json) identifies the exact candidate asset and preservation checks. The original first 140 seconds and derivative have equal decoded sample counts, with measured waveform correlation of 0.99773. Re-encoding changes individual sample values.

The [on-screen chapter guide](walkthrough-transcript.md) reproduces and explains the visible presentation text. The selectable **Screen text** track is not a verified verbatim narration transcript. The video refers to the earlier 93-test preparation; the subsequent 105-test preparation run adds twelve public-export cases. The source reader is regenerated from complete current documents by `scripts/build_showcase.py`.

Before the MIT text refresh, the branch page was checked in desktop Chromium across all four principal views. The resource selector displayed two local file targets, four host targets and thirteen windows. The later failing case displayed BLOCK and the corrected case displayed PASS. The source reader displayed the current 105-test validation and publication instructions without the private clone URL. The new video played after seeking to the 40-second chapter, reported 140 seconds and 1920 × 1080 dimensions, and kept its correctly named Screen text track off initially. The page rebuild was idempotent. After MIT adoption, all 53 embedded complete documents, including LICENSE, were checked against the current source; the license-only refresh did not repeat the browser interaction checks.

The prior presentation revision was exercised in desktop Chromium across all four principal views, resource cases, source navigation, downloads, chapter seeking and keyboard navigation. Narrow layout was inspected in a desktop iframe. Those earlier checks do not qualify every browser, native mobile device or assistive technology.

## Remaining limits

The CI matrix separately targets Windows and Linux, Python 3.11 and 3.13, MCP 1.29.0 and MCP 2.x. The prepublication MIT commit passed all eight jobs: 105 tests per Ubuntu lane and 104 tests plus one existing symlink-privilege skip per Windows lane. Those results belong to the preparation commit. Read the [public Actions results](https://github.com/Methos801/crosscheck-public/actions/workflows/ci.yml) for the public commit's observed result.

No complete native Claude Code, Codex, Copilot CLI or live Cowork lifecycle, live model review, comparative quality/latency/cost study, fresh dependency resolution, production workload, independent security audit, ownership determination or public deployment was performed for this record. Those are separate claims, not prerequisites for an honestly scoped demonstrator. The [host protocol](host-verification.md), [compatibility matrix](compatibility.md) and [evaluation method](evaluation-methodology.md) describe the relevant follow-up.
