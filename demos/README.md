# Reproducible CrossCheck demonstrations

These two complementary fixtures make the orchestration and evidence mechanisms inspectable. Both use actual candidate functions with deliberately synthetic inputs; neither claims a live model review or native-host session.

## Resource allocation and delegation

```bash
python demos/run_resource_demo.py
```

The resource fixture creates six complete synthetic source files and a synthetic provider/resource snapshot. Actual code selects an eligible loaded worker, excludes unsuitable routes, builds thirteen review packets, keeps two small files local and delegates four whole-file groups. Eight overlapping windows from the long file remain together. Additional scenarios exercise contention, a genuinely occupied operating-system slot, missing local routes and the generated system-review brief.

The fixture checks 28 assertions across seven scenarios. It forbids provider requests and port probes, launches no host agent and performs no model inference. These counts describe this fixture, not general performance or model quality. See the [recorded resource result](../docs/evidence/resource-demo.json) and [engineering case study](../docs/engineering-case-study.md).

## Evidence lifecycle

Run from the prepared source directory with Python 3.11 or later and Git available:

```bash
python demos/run_demo.py
```

To retain the result:

```bash
python demos/run_demo.py --output demo-result.json
```

The script imports the adjacent CrossCheck source, creates a temporary synthetic Git repository, executes a small checkout calculation, records explicitly scripted reviewer responses, and asks the actual CrossCheck engine for its decisions. It deletes the temporary repository when finished. It does not discover endpoints, load a model, send source files to a service, install hooks, or change your projects.

## What the demonstration proves

Three related files require file review, seam review, system review, and a verification record. A planted quantity error causes real fixture checks to fail. The demonstration then verifies that an old review ticket is rejected after a file changes; current scripted reviews alone remain insufficient; passing executed checks allow a gate PASS; a later byte change invalidates current evidence; and a later failing verification blocks again. Expanding the exercised cases to negative quantities reveals a second limitation, which is fixed and verified before the final PASS.

This is a reproducible demonstration of deterministic bookkeeping. The scripted reviewer messages are test fixtures. They do not show that an AI reviewer found the defects, that a host hook intercepted completion, or that the code is safe in production. A PASS covers the recorded evidence and exercised cases. It does not guarantee completeness of the checks or correctness of the reviewer's conclusions.

## Relationship to the page preview

The interactive page walkthrough illustrates these concepts in the browser. It does not execute Python or call a model. This script supplies a separate, runnable example using the real engine. Neither should be presented as a comparative model-quality benchmark.

## Scope and boundaries

Every source file, finding, reviewer identity, and transaction amount in the fixture is synthetic. The demonstration uses explicit enforcement mode only inside its temporary configuration. The proposed public pilot defaults to advisory mode. The script does not include real client records, local infrastructure details, network credentials, performance claims, or third-party datasets.

The commands recorded in the verification ledger are executed by the fixture. The ledger remains locally writable and the reviewer messages are intentionally scripted. This demonstration therefore does not establish tamper resistance, user-authenticated waivers, or independent attestation.
