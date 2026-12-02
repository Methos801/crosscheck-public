# Contributing to CrossCheck

This policy applies to the public advisory demonstrator at [Methos801/crosscheck-public](https://github.com/Methos801/crosscheck-public). Use its [issue tracker](https://github.com/Methos801/crosscheck-public/issues) for a bounded proposal or reproducible bug, and its pull requests for reviewed changes.

## What to contribute

The most useful changes improve the reliability of a review record or help another person reproduce an observed result. Examples include a failing regression for stale scope, a native-host compatibility record, a sanitized provider response fixture, or a bounded adapter with an explicit trust boundary.

Discuss large changes before implementation. Keep general-purpose scheduling, distributed coordination, new document formats, and additional providers separate from the small change that proves each capability. Document unavailable capabilities directly.

## Development setup

Run all review, test and build work locally. Keep GitHub Actions disabled for this
repository and follow the [local publication checks](docs/local-verification.md)
before a push, release PR or tag.

Use Python 3.11 or newer and Git. From a checkout of the public repository:

```bash
python -m venv .venv
```

Activate `.venv` using the command appropriate to your shell, then run:

```bash
python -m pip install -e '.[test]'
python -m pytest -q
```

Core tests use temporary repositories and simulated provider responses. Tests that require network services, paid models, hardware, or real host sessions must be separately selected and documented before they run. Do not use a personal repository or live credentials as a test fixture.

For a release candidate, also build and install the wheel in a fresh environment. The complete installed-package and host checks are described in [Release and promotion](docs/release-and-promotion.md).

## Scope and correctness

Keep source scope, review evidence, and verification outcome separate. A correct quote can still support a wrong conclusion. A valid JSON envelope can still contain a poor review. A current fingerprint can still identify an incomplete scope. Tests should challenge those distinctions.

For a behavioral change, add a test that fails for the original failure and passes for the correction. Where a regression protects a release-critical invariant, remove or weaken the correction once to confirm that the regression detects it. Do not inflate test count with checks that merely repeat implementation details.

Changes affecting configuration must preserve the distinction between the trusted user file and the repository file. Project configuration may tighten requirements but must not add a destination for source content, credentials, or a weaker gate. Validate both accepted and rejected settings.

Changes affecting concurrent routing must identify whether the limit is per process, per machine, per endpoint URL, or global. Client timeout is not proof that the server stopped generating. Include a scenario with multiple independent jobs and a failed worker when those behaviors are changed.

## Adapter contributions

Document the exact host name, host version, operating system, model selection, tool availability, and observed protocol. A raw MCP request or unit test does not prove the host honors a stop hook. Complete [Host verification](docs/host-verification.md) for any new claim of native-host enforcement.

Use account-available model choices and keep provider-specific model identifiers confined to adapter configuration. Do not imply that a development-account identifier is universally available. Skill-only workflows must identify the absence of external enforcement.

Keep duplicated skill assets synchronized through a deterministic comparison. If a helper is distributed in several skill folders, a test must detect an accidental difference before packaging.

## Privacy and provenance

Submit material you are authorized to contribute. Do not include client or employer documents, private source, transcripts, exported ledgers, personal paths, internal hostnames, environment values, API keys, or screenshots showing private sessions.

Synthetic fixtures should explain the planted defect and include a clean control. Real bug examples require permission, a permitted source license, a minimized reproduction, and preservation of required notices. Keep attribution and dependency provenance accurate; do not erase legitimate third-party credits when sanitizing personal metadata.

CrossCheck is licensed under the [MIT License](LICENSE), copyright (c) 2026 Jacob Davis. Contributions must be compatible with that license and preserve required third-party notices. Keep private development history, internal work records and unrelated material out of public changes. Publishing the source does not create a hosted service or a production support commitment.

## Pull requests

Explain the observed problem, the change, the resulting behavior, and how the result was checked. Identify environments you did not exercise. Include before-and-after evidence where practical. Never use a self-reported CrossCheck result as the only approval evidence for a change to CrossCheck itself.

A maintainer may request a targeted correction or additional evidence for a concrete unresolved risk. Broad, repeated testing is not a substitute for a clear regression.
