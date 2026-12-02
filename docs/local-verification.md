# Local verification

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
