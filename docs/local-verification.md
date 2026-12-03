# Local verification

### Maintainer publication

Keep GitHub Actions disabled on this Crosscheck repository. Run tests, model reviews,
benchmarks and builds on a maintainer-controlled machine. For a maintenance branch,
use `git -c core.hooksPath=.githooks push origin BRANCH`. Git passes the outgoing
commit IDs to the pre-push hook. A missing GitHub settings response pauses the push.
Keep existing user hooks in place if configured and invoke the preflight from those
hooks. The installed package never installs this hook into a consumer's repository.

Before opening a PR, run `python scripts/check_publication.py HEAD` and use that
same commit for the PR. Before merging, fetch the PR's current merge ref and check
that revision. Confirm its parents still match the base and PR head, and merge with
a matching-head condition. Recheck after either parent moves. Before publishing
a tag, check its target commit and push the tag with the maintainer hook.
Only the publication preflight needs read access to GitHub Actions settings.
Normal local reviews require no GitHub connection.

Installation downloads the public package. The local CLI and MCP server review the
working tree, and the review ledger stays on the machine. Routine review needs no
GitHub credentials, push, remote repository, or hosted workflow.

Use local models or an explicitly trusted self-hosted endpoint. If no local
model is available, keep the packet pending. Ask before sending code to a hosted
reviewer. A metered API requires approval of the provider, model, cost ceiling
and credential before accessing that credential.

Build the wheel with `python -m pip install build` and `python -m build --wheel`.
The public 0.3.0 artifact used `uv build --offline --wheel` with `SOURCE_DATE_EPOCH=1796169600` (UTC midnight on December 2, 2026). Compare the SHA-256 of an independent build with the release asset.
In a fresh virtual environment install the wheel and pytest. Run
`crosscheck --version` outside the checkout and `python -m pytest -q` against it.
Record the revision, environment, results and any omissions in the release PR.

## Desktop setup

Install the public wheel in a dedicated virtual environment. On Windows its executable is `<venv>\Scripts\crosscheck.exe`. On macOS or Linux use `<venv>/bin/crosscheck`. A fresh `--version` should report `0.3.0`. The private and public wheels share a package name and version, so use the artifact checksum in the public release and keep the environments separate. Installed hook commands also need the public executable first on the host's PATH, or an absolute public executable path in their local hook entries.

| Host | Local setup |
|---|---|
| Codex | Register the public executable with `serve` as its argument. Merge the public Codex hook entries with existing hooks. Review the session-start, turn-start, post-compaction and stop commands in the host’s hook trust screen. |
| Claude Code | Install the `adapters/claude-code` plugin from the public checkout and launch with the public executable on PATH. Check the plugin version and the version returned by the running server. |
| Claude Desktop | Add the absolute executable and the single argument `serve` to the desktop app’s local MCP servers. Reconnect and call `crosscheck_version`. |
| GitHub Copilot and VS Code | Install the public `adapters/copilot` plugin locally, then register the public executable and `serve` in the host's MCP settings. Verify both the plugin and server versions. |
| Antigravity | Register the local server and add the public `skill/crosscheck` directory to its global skills. Check which executable the running host starts. |

Use a disposable repository with no remote. Start a session, change a code file and call the gate. The default public configuration reports WARN. An explicit user setting of enforce returns BLOCK for the same missing review. Older open clients can still be serving an earlier version. Reconnect them at a convenient break. The [native host protocol](host-verification.md) covers automatic callbacks.

## Owned review, recovery and cleanup

In a chat, open a foreground run, retain its session and owner token, and pass them to review starts. Heartbeat from the active turn. Use `crosscheck_review_runs` for owner and worker status, and `crosscheck_worklist` on resume. Review the first findings before launching dependent seams. If a fix changes a caller, recheck scope and obtain a current ticket. Save intended repairs before editing and compare recorded fingerprints on resume. Use `crosscheck_review_cancel` for a single owner. A stopped worker, a provider-confirmed cancellation and an idle endpoint are separate observations.

After verification passes, preview `crosscheck_finalize` and inspect the eligible packets before cleanup. A retry uses the same receipt. Verification, decisions, cancellation records and unresolved or peer-owned working material survive. Use `python -m crosscheck.qualify --help` to inspect the local model qualification interface. Role screening uses paired defective and clean examples; the result applies only to the tested deployment and workload.
