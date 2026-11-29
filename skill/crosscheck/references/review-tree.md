# Review tree: sizing, fan-out and worker prompts

## Why a tree

Separate file review from seam review and whole-system review so each reviewer has a
bounded scope. Local models and lower-cost host agents can contribute independent
passes, but independence of a pass does not guarantee different blind spots. The head
adjudicates findings and chooses reviewers according to observed task performance,
resource availability, and the stakes. Cost and quality improvements require evaluation.

```
head (you)                     adjudicate · fix · T2 or commission it · verify · gate
└── T2 system                  strong subagent or you, with crosscheck_t2_brief
    ├── T1 seam (group A)      mid-tier: 2–6 related files
    │   ├── T0 file a1         cheap/local: one file or one window
    │   └── T0 file a2
    └── T1 seam (group B)
        └── ...
```

## Fan-out sizing

- **T0:** one packet per changed file; big files are split into overlapping windows sized
  to the reviewer's real loaded context (about 40% of it for source, capped at 24K
  tokens). Run as many in parallel as the surface allows. Local endpoints take one
  packet at a time each unless configured otherwise; delegated packets go to subagents
  in parallel.
- **T1:** one packet per group of related files, found from imports, `class_name`/type
  references and, for namespace languages, the directory. Groups hold 2–6 files.
- **T2:** one pass over the whole change.

## Worker rules (for any T0/T1 reviewer, local or subagent)

- Review only what is in the packet. Do not open other files, browse or run tools.
- Output one JSON object and nothing else:
  `{"verdict": "clean|issues", "findings": [{"severity", "hazard", "file", "line",
  "evidence", "problem", "fix"}], "not_checked": [...]}`
- `evidence` is copied exactly from one line of the file. Crosscheck checks it; a quote
  that is not in the file makes the finding `unconfirmed`.
- At most 12 findings, most severe first. No style findings.
- `not_checked` says what could not be judged from this code alone.

The exact prompt for a packet is always `crosscheck_packet_prompt(tier, target)`. Use it
verbatim so local and subagent reviews are comparable.

## Tier defaults by surface

| Surface | T0 (cheap) | T1 (mid) | T2 (strong) |
|---|---|---|---|
| Claude Code | Haiku subagent `crosscheck-unit-reviewer` | Sonnet `crosscheck-seam-reviewer` | you or `crosscheck-system-reviewer` |
| Codex | `crosscheck_unit` agent on a cheap model, low effort | `crosscheck_seam` agent, medium effort | you |
| GitHub Copilot | `crosscheck-unit-reviewer` agent with a cheap or local model selected | `crosscheck-seam-reviewer` | you |
| Antigravity `/swarm` | worker per file | verifier | coordinator |
| Hermes | `delegate_task` per file with a local or cheap profile | delegated mid profile | parent |

Local models always come first through the MCP server, on every surface: Codex subagents
cannot switch model provider, so the MCP server is the one path to local models that
works everywhere.

## Local-model prompting

Small local models do better with:

- one file, numbered lines, and the hazard checklist as plain ids (`compact` style);
- structured output requested with a JSON schema when the server supports it (Crosscheck
  falls back automatically when it does not);
- `<think>` blocks stripped and one repair pass when the JSON is malformed;
- an explicit context length at load time. JIT loading can choose a small default and
  silently truncate the packet, so Crosscheck loads LM Studio models with the context it
  needs and passes `num_ctx` to Ollama.

Mid-size local models (roughly 27B dense or 35B MoE and up) get the `structured` style with
one-line hazard descriptions, and may take T1.

Run `crosscheck calibrate` after adding a model: it scores the model on planted defects
and adjusts its routing priority. Until then, trust it less.
