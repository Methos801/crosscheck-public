# Security policy

This policy covers the public CrossCheck source demonstrator. Private vulnerability reporting availability must be checked in the repository's Security tab; this policy does not assume that the feature is enabled.

## Reporting a suspected vulnerability

If the repository offers **Security → Report a vulnerability**, use that private GitHub flow for a suspected credential disclosure, unauthorized routing destination, path escape, evidence-integrity failure, or comparable security issue. Confirm that the form is a private vulnerability report before submitting sensitive material.

If that private reporting control is not visible, do not put sensitive details, exploit credentials, private source, or working tokens in a public issue. Keep the details private and use a contact method independently verified with the maintainer. No unverified contact address or response-time guarantee is supplied here.

Include the package and adapter versions, operating system, a minimal sanitized reproduction, the expected and observed behavior, the trust boundary involved, and the affected commit or release when known. Supply only the minimum evidence necessary to reproduce the problem. Replace secrets with nonfunctional synthetic values and identify that substitution.

## Supported status

The public source version **0.2.2.dev0** is an advisory demonstrator. It has no established production support commitment. A later supported release must list its version and support scope explicitly. No enterprise service level or automatic patch policy is implied.

## Trust boundaries

CrossCheck is designed for trusted working environments. Its ledger is a local file, its review and verification records can be supplied by agents, and its hook may fail open. Content hashes detect changes to specific bytes; they do not prevent a local actor from changing the program or its records.

The user configuration is trusted. A repository configuration may tighten review requirements and add contention rules. It may not introduce routing endpoints or credentials. Explicit user endpoint entries can cause review source to be sent to those services. A loopback address can be forwarded by another application, so address classification alone does not establish where processing occurs.

Automatic cloud routing and heuristic credential pairing are disabled in the public candidate configuration. The host's own subagents remain governed by the host's account, data-handling, and provider settings. Local inference alone does not establish organizational privacy or security.

## Containment

If a suspected failure affects gate integrity, keep the result advisory, stop relying on `PASS` as an approval signal, preserve the relevant local evidence privately, and use independent review or CI for the change. Disable only the affected integration when practical. Do not publicly upload the raw ledger to explain the issue.

If a credential may have been exposed, revoke it through its issuer and inspect the affected service's own records. Deleting a public file or making a repository private does not reliably retract copies that others already obtained.

## Public disclosure

The maintainer should reproduce the issue with a synthetic fixture, develop and test a correction, and publish a release note that explains affected versions, impact, mitigation, and verification limits. Disclosure timing depends on impact and coordination; this policy makes no promise about a fixed disclosure interval.
