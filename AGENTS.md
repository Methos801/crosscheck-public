# Rules for agents working on Crosscheck

1. Deterministic first: scope, hashing, clustering, chunking, evidence checks, routing and
   the gate are code. Never move them into prompts.
2. The canonical skill is `skill/crosscheck/`. After editing it run
   `python scripts/sync_skill.py`; `tests/test_units.py::test_skill_copies_in_sync` fails otherwise.
3. Never print, log or store an API key value. Endpoints carry the variable name only.
4. Fail open in hooks on internal errors; fail closed in the gate on missing evidence.
5. Run `python -m pytest -q` before claiming anything works and say what was not run.
6. This repository uses its own gate: review your changes with Crosscheck.
7. Run Crosscheck reviews, benchmarks, tests and wheel builds locally. Never create,
   enable, dispatch or rerun a GitHub Actions workflow for Crosscheck.
8. Use the maintainer pre-push hook for this repository. Before opening or merging a
   release PR or publishing a tag, run `python scripts/check_publication.py REVISION`
   on the outgoing commit or fetched PR merge candidate. Pause publication on failure.
