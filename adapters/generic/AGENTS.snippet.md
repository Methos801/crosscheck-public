## Code review (Crosscheck)

For any work that creates or changes code files, follow the `crosscheck` skill. Review
each finished file (T0) before building on it, review related files at their seams (T1),
do a system review (T2) with real-use rehearsals, and record verification. Honor the configured mode: resolve BLOCK before claiming completion in enforcement
mode; in advisory mode report WARN and its missing evidence without claiming PASS.
If review is skipped, state that plainly. Send T0 packets to local models with `crosscheck_review_start`; spawn
`crosscheck_unit` agents in parallel for the packets it delegates, and `crosscheck_seam`
for delegated T1 groups.
