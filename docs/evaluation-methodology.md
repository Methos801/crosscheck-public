# Evaluation methodology

## Size local review budgets against real work

Start a new model or grouping comparison with a real review packet, a known defect
and its corrected revision. Include the callers, prior decisions and evidence that
the production reviewer would receive. Use the same model, loaded context, prompt,
configured output allowance, retry policy and request timeout on both versions.
Record input tokens, requested and generated output tokens, stop reason, elapsed
time and whether the reviewer found the actual defect.

Reserve space for the answer before choosing a route. A longer prompt and a slower
device can exhaust context or time before a model uses its output allowance. If
the review cannot fit, use a larger approved local instance or keep the packet
pending. Keep first replies and retries separately in the results. Use short
synthetic cases or a deliberately reduced limit to diagnose an observed failure
and label those runs with their actual limits.

## Question

Does CrossCheck improve the useful defect detection and completion evidence of an agentic coding workflow, at an acceptable cost in elapsed time, model usage, and human attention?

The question concerns measured outcomes. A higher number of reviewers, a plausible ledger, an exact quote, or a larger test count does not establish the answer. Early development observations are useful for choosing experiments; they do not establish general performance.

## Separate three evaluations

1. **Mechanism reliability:** deterministic cases test scope, ticket freshness, malformed reviews, failed verification, ledger damage, configuration boundaries, routing failure, and concurrency. These measure whether the software applies its rules.
2. **Review quality:** models review independent changes and clean controls. Human adjudication measures useful correct findings, missed defects, misleading findings, and unnecessary work.
3. **Workflow value:** matched tasks compare completion quality, elapsed time, API expenditure, subscription usage, and human effort with and without the review workflow.

Report them separately. A successful deterministic illustration is not a model-quality evaluation. A small planted-defect calibration is not an estimate of defect prevalence in production.

## Corpus

Start with a disclosed pilot corpus of at least 24 distinct change cases: 12 rights-cleared or public-license real fixes from more than one repository, six synthetic boundary or operational failures, and six clean or intentionally acceptable changes. Include at least two languages and both file-local and cross-file defects. This pilot size is a feasible starting design, not a claim of statistical sufficiency.

Choose cases before inspecting model results. Include concurrency, stale state, file or session timing, malformed external output, deletion or rename effects, encoding, and an apparently suspicious pattern that is correct in context. Record the full dependency and behavior context needed to adjudicate a finding. A small set of static synthetic files cannot establish practical performance across interdependent systems.

Partition calibration examples from evaluation cases. If model priorities or prompts are tuned on an example, do not count that example as unseen evaluation evidence. Track case families so near duplicates do not cross the split unnoticed. For a document-adapter study, use a separate corpus with rights-cleared sources, long-document windows, authentic but semantically misleading quotations, clean controls, and extraction failures.

## Comparison arms

| Arm | Setup | What it isolates |
|---|---|---|
| A: existing workflow | Same head model, task, tools, and independent CI/human decision; no CrossCheck | Baseline outcome |
| B: structured host review | Same CrossCheck scope and review protocol using host reviewers only | Benefit of review structure |
| C: hybrid review | Same protocol, with predeclared local and host routes | Incremental effect of heterogeneous capacity |

Hold permissions, task description, source snapshot, tool versions, and independent acceptance criteria constant. Match total allowed wall time or report the actual difference; do not claim a fairness-adjusted comparison without saying how the budget was matched. Record model-specific reasoning settings and context limits. Do not force one model into a setting known to make its output invalid merely to create equal labels.

Run at least three trials per case and arm during the pilot. Randomize arm order and rotate case order so warming, server contention, rate limits, and time-of-day effects do not systematically favor one arm. A crossover or paired design should preserve case identity in analysis. Repeated trials of one case are correlated; do not treat them as independent new defects.

## Ground truth and adjudication

Create a case dossier before the evaluation with the intended behavior, known defect, reproducible failure, affected source, plausible false alarms, and a clean version where available. Model findings should be reviewed against the complete case context, not merely the quoted lines.

Have a second qualified reviewer examine disputed, severe, and randomly sampled accepted findings without knowing the comparison arm where practical. Resolve disagreement explicitly and retain the original classifications. Distinguish a real defect, an optional improvement, an unsupported interpretation, a duplicate, a severity error, and an unreviewable claim.

For escaped defects, rerun independent tests and applicable real-use scenarios after the agent's final change. A reviewer that merely restates the planted issue is not proof of a correct fix. Preserve any regression introduced while responding to a finding.

## Measures

| Measure | Definition |
|---|---|
| Defect recall | Confirmed pre-existing defects usefully identified divided by evaluable pre-existing defects |
| Finding precision | Adjudicated correct, relevant findings divided by all substantive findings after duplicates are identified |
| Severe escape rate | Accepted final changes retaining or introducing a predefined blocker or major defect |
| False-positive burden | Human minutes and agent changes spent investigating or fixing incorrect findings |
| Completion evidence quality | Correct scope, current review, actual verification outcome, and truthful unexercised scenarios in the final record |
| Elapsed time | End-to-end task time; report review and waiting time separately |
| Frontier consumption | Observed input/output tokens, calls, or provider-supplied usage units for the head and frontier reviewers |
| API expenditure | Actual metered charges or tokens multiplied by the documented rate at the run date |
| Subscription consumption | Provider-visible usage units or quota change; never relabel saved allowance as cash savings |
| Local resource use | Measured device time and, where available, energy; report measurement method and contention |
| Human intervention | Minutes and interventions for configuration, adjudication, recovery, and final acceptance |
| Reliability | Completed, failed, timed-out, truncated, and invalid runs; report all attempted runs |

Local inference is not costless. If energy or amortized hardware cost is not measured, report it as unmeasured. Keep existing multipurpose hardware and new dedicated investment separate in any return-on-investment claim.

## Reporting

Publish per-case results and paired differences with medians and distributions, not just the best run. Show severe failures and clean-control behavior. For intervals, resample or otherwise model at the case level rather than pretending repeated trials are independent; explain the chosen method and its assumptions. A small pilot should report uncertainty openly and avoid broad superiority claims.

Report the date, operating system, runtime and host versions, model and quantization, prompt and adapter versions, context limits, generation settings, effective routing, endpoint limits, hardware, warm/cold state, and raw sanitized outcome records. Include a machine-readable dataset and an explanation of exclusions fixed before looking at results. Any post hoc exclusion belongs in an explicit sensitivity analysis.

## Go/no-go interpretation

Use absolute reliability requirements for the evidence mechanism: no accepted stale record, no passing verification inferred from a failed command, and no silent routing outside the configured boundary in the selected test cases. These are scoped observations, not mathematical proofs.

For quality and cost, set pilot success criteria before running the study. A reasonable decision is whether hybrid review produces useful additional detections or lower frontier use without unacceptable severe escapes, false-positive effort, or delay. Publish the tradeoff even if the result favors host-only review or shows that more review is not worth its cost for small changes.

## Current result

No comparative result is supplied by this preview. The demonstration uses deterministic synthetic data. Historical development calibration and live rehearsals remain labeled as such until a public, reproducible evaluation is run.
