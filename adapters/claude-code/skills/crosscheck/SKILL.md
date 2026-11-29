---
name: crosscheck
description: Tiered review for any coding work that creates or changes code files. Use it while building, not only at the end. Review each finished file with cheap or local reviewers (T0), each group of related files at its seams (T1), the whole system for runtime hazards (T2), and record real-use verification before saying the work is done, fixed, working or ready. Also use it when asked to review, harden or ship code, or to use local models or cheap workers for review.
---

# Crosscheck

Running an app once is a smoke test. Use file, seam, and system review with explicit
verification to look for failures beyond startup, and keep the limitations visible.
The public pilot defaults to advisory mode. Lower-cost and local reviewers provide
additional evidence; their relative quality and efficiency must be evaluated.

## The rule

Respect the configured mode. In `enforce` mode, resolve BLOCK before describing the
work as complete, unless the user has authorized skipping review. In `warn` mode,
report WARN and the unresolved reviews or verification plainly; do not claim that
CrossCheck passed or force repeated review merely to turn advisory output into PASS.
In `off` mode, report that CrossCheck was skipped. Always distinguish a completed
implementation from completed review and verification.

The gate (`crosscheck_gate`) checks the review ledger against the files changed in this
session, by content hash. Any edit to a reviewed file makes its review stale.

## The review tree

| Tier | Scope | Who does it | When |
|---|---|---|---|
| T0 unit | one file (or one window of a big file) | local models first, then your cheapest subagents | as soon as a file is finished, before building on it |
| T1 seam | 2–6 related files: calls, shared state, order, formats | local mid-size models or a mid-tier subagent | when a group of related files is finished |
| T2 system | the whole change, run for real | you, or a strong subagent with the T2 brief | before the first "it works" run, and before reporting |
| Head | adjudicate findings, fix, verify | you | throughout |

You are the head. Do not do T0 yourself at frontier cost when a cheaper reviewer exists.
Do not skip T0 because the code "looks fine" or because a quick run passed.

## Procedure

1. **Start.** If hooks are not installed on this surface, call `crosscheck_session_start`
   at the beginning of the coding work. Calling it again (a resume) keeps the original
   baseline; `reset=true` only when the user asks to start over. Call `crosscheck_scan` once to see which
   local models and how much capacity are available. Do not load or unload models
   yourself; CrossCheck does not load models by default in this pilot. Automatic loading requires
   an explicit trusted user setting and remains subject to memory and contention checks.
2. **Build in units.** When a file is finished, call `crosscheck_review_start(tier="t0")`
   and keep working on code that does not depend on that file while it runs. Poll with
   `crosscheck_review_status`.
3. **Fan out to subagents at the same time as local review.** Local models take only what
   their capacity can clear quickly (Crosscheck caps local requests machine-wide, across
   every session); the rest comes back as `delegated` right away, while local review is
   still running. `crosscheck_review_status` answers early whenever it lists packets in
   `new_delegated`: start a subagent for each of those at once (each carries a
   `suggested_agent`), then poll again. For each one, call `crosscheck_packet_prompt`: it
   returns a `prompt` and a `ticket`. Give the prompt verbatim to your cheapest subagent
   (one file per subagent, several in parallel), and record the JSON it returns with
   `crosscheck_record_review`, supplying that exact ticket. Do not wait for local review to finish before
   starting them, and do not call `crosscheck_review_start` again for the same files
   while a job runs: it returns the running job.
   Do not edit a file while its review is out: the ticket pins the exact code, and a
   changed file makes the review stale. Deleted files are reviewed too: their packet
   shows the removed code and what still references it. Use bounded review packets so each reviewer has a clear scope. Sizing and per-surface subagent names are in
   [references/review-tree.md](references/review-tree.md) and
   [references/surfaces.md](references/surfaces.md).
4. **Adjudicate.** Read every blocker and major finding. Cheap reviewers over-report;
   that is the price of their recall, and judging them is your job. Fix what is real.
   For what is wrong, check the code first, then `crosscheck_resolve(status="dismissed")`
   with the concrete reason (what already prevents it). Dismissals are counted and
   listed in your report, so the user can audit them. `unconfirmed` findings quoted code
   that is not in the file: glance at them, but they do not hold the gate. A real defect
   you want to leave in place needs the user: `status="waived", user_approved=true`,
   quoting them.
5. **Seams.** When related files are done, run `crosscheck_review_start(tier="t1")`.
   Delegate the same way, to a mid-tier reviewer.
6. **System.** Before the first real run that you will report on, get
   `crosscheck_t2_brief` (brief + ticket) and do T2 yourself or with a strong subagent. Look at the
   change through the [hazard lens](references/hazard-lens.md). The T2 result must list
   **rehearsals**: concrete real-use scenarios that would expose what a smoke test hides.
   Record it with `crosscheck_record_review`, selecting tier `t2` and the exact issued ticket. Mark T2 findings
   fixed with `crosscheck_resolve`; the file must actually have changed. Edits to files
   without a T2 finding make T2 stale.
7. **Rehearse and record.** Run the rehearsals that apply: a second run or restart,
   real-size input, two things at once, the network or model endpoint going away mid-way,
   a cold start with nothing cached or loaded, another process holding the GPU or a
   file, the real launch context (Windows, the actual shell, the actual working folder).
   Then call `crosscheck_record_verification` with the outcome (`pass`, `fail` or
   `not-run`), the commands you ran, the scenarios, the results, and what you did
   **not** exercise. Record failures honestly: they stay in the history, and only a
   pass for the exact current code, with no later failure, satisfies the gate.
8. **Gate.** Call `crosscheck_gate`. In enforcement mode, resolve the listed BLOCK
   reasons. Fixes make the touched files stale; refresh their reviews and verification.
   In advisory mode, report WARN with its reasons and any incomplete checks. Never
   equate WARN, SKIP, or a hook allowing the turn to end with PASS.

## Proportionality

The gate scales on its own: one file with at most 40 changed lines needs only T0 and a
verification record; T1 starts at 2 related files; T2 starts at 3 files or 150 changed
lines. Non-code files are out of scope. Do not invent extra ceremony beyond this, and do
not skip what the gate requires.

## When the tools are missing

If the Crosscheck MCP server is not connected, follow the same tree by hand: one cheap
subagent per changed file using the T0 prompt shape in
[references/review-tree.md](references/review-tree.md), one mid-tier subagent per group
of related files, and your own T2 pass with the hazard lens. Keep a short ledger in your
reply (file, reviewer, verdict, findings fixed). The CLI (`crosscheck review`,
`crosscheck gate`) does the same from a terminal.

## Report

End coding work with a short review summary that states:

- T0 files and reviewers, T1 groups, and who performed T2.
- Findings fixed, dismissed with reasons, waived by the user, and still open.
- Commands and real-use scenarios actually executed, their outcomes, and what was not exercised.
- The exact gate decision: PASS, WARN with unresolved evidence, BLOCK with reasons, or SKIP.

A verification record is supplied evidence, not a command executor. Quote validation
checks text identity, not semantic support. The ledger is locally writable. Never
claim an independent assurance or tamper-resistant audit solely from these records.
