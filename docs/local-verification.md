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
In a fresh virtual environment install the wheel and pytest. Run
`crosscheck --version` outside the checkout and `python -m pytest -q` against it.
Record the revision, environment, results and any omissions in the release PR.
