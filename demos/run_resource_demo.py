#!/usr/bin/env python3
"""Exercise CrossCheck's actual resource-aware planning without a model or network.

Resource/provider observations below are explicitly synthetic. Actual core code
selects eligible routes, forms packets, partitions local/host work, acquires OS
slot locks, delegates when busy/unavailable, and issues source-bound tickets.
Nothing is sent to a model, a host agent, a cloud service, or a user's project.
"""
from __future__ import annotations

import argparse
import copy
from contextlib import contextmanager
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "src"
if SOURCE.is_dir():
    sys.path.insert(0, str(SOURCE))

from crosscheck import __version__, config, discovery, engine, planner, runs, slots

SESSION = "synthetic-resource-demonstration"
LOCAL_URL = "http://127.0.0.1:1234/v1"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True,
                   capture_output=True, stdin=subprocess.DEVNULL)


def write(root: Path, relative: str, content: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def source_files() -> dict[str, str]:
    """Complete synthetic source; the long field table makes windowing visible."""
    return {
        "demo_shop/totals.py": (
            "def total_cents(lines):\n"
            "    if any(price < 0 or quantity < 0 for price, quantity in lines):\n"
            "        raise ValueError('values must be nonnegative')\n"
            "    return sum(price * quantity for price, quantity in lines)\n"
        ),
        "demo_shop/tax.py": (
            "def tax_cents(subtotal, rate_basis_points):\n"
            "    if subtotal < 0 or not 0 <= rate_basis_points <= 10000:\n"
            "        raise ValueError('invalid tax inputs')\n"
            "    numerator = subtotal * rate_basis_points\n"
            "    rounded = (numerator + 5000) // 10000\n"
            "    return rounded\n"
        ),
        "demo_shop/shipping.py": (
            "DELIVERY = {'pickup': 0, 'standard': 500, 'express': 1200}\n\n"
            "def delivery_cents(method, subtotal):\n"
            "    if method not in DELIVERY:\n"
            "        raise ValueError('unsupported delivery method')\n"
            "    if subtotal < 0:\n"
            "        raise ValueError('subtotal must be nonnegative')\n"
            "    if subtotal == 0:\n"
            "        return 0\n"
            "    return DELIVERY[method]\n"
        ),
        "demo_shop/pricing.py": (
            "from demo_shop.totals import total_cents\n"
            "from demo_shop.tax import tax_cents\n"
            "from demo_shop.shipping import delivery_cents\n\n"
            "def quote(lines, method='standard', rate_basis_points=0):\n"
            "    subtotal = total_cents(lines)\n"
            "    tax = tax_cents(subtotal, rate_basis_points)\n"
            "    delivery = delivery_cents(method, subtotal)\n"
            "    return {\n"
            "        'subtotal_cents': subtotal,\n"
            "        'tax_cents': tax,\n"
            "        'delivery_cents': delivery,\n"
            "        'total_cents': subtotal + tax + delivery,\n"
            "    }\n"
        ),
        "demo_shop/checkout.py": (
            "from demo_shop.pricing import quote\n\n"
            "def receipt(order_id, lines, method='standard', rate_basis_points=0):\n"
            "    if not order_id:\n"
            "        raise ValueError('an order identifier is required')\n"
            "    calculated = quote(lines, method, rate_basis_points)\n"
            "    result = {\n"
            "        'order_id': order_id,\n"
            "        'currency': 'USD',\n"
            "        'delivery_method': method,\n"
            "        'line_count': len(lines),\n"
            "        'tax_rate_basis_points': rate_basis_points,\n"
            "        'subtotal_cents': calculated['subtotal_cents'],\n"
            "        'tax_cents': calculated['tax_cents'],\n"
            "        'delivery_cents': calculated['delivery_cents'],\n"
            "        'total_cents': calculated['total_cents'],\n"
            "    }\n"
            "    return result\n"
        ),
        "demo_shop/export_fields.py": (
            '"""Deliberately large synthetic field table for a packet-window fixture."""\n'
            "EXPORT_FIELDS = {\n"
            + "".join(f"    'field_{i:04d}': 'Synthetic export column {i:04d}',\n" for i in range(1, 641))
            + "}\n\ndef column_label(key):\n    return EXPORT_FIELDS[key]\n"
        ),
    }


def configuration() -> dict:
    cfg = copy.deepcopy(config.DEFAULTS)
    cfg["routing"].update(
        scan_env=False, scan_ports=False, auto_load="never", env_credentials=False,
        allow_cloud_endpoints=False, max_local_concurrent=1,
        max_parallel_per_endpoint=1, local_packets_per_slot=2,
        packet_max_tokens=1600, slot_wait_s=0,
    )
    cfg["contention"] = []
    cfg["profiles"] = [
        {"match": "demo-local-small", "roles": ["t0"], "priority": 100,
         "context_cap": 8192, "prompt_style": "compact"},
        {"match": "demo-local-large", "roles": ["t0", "t1"], "priority": 200,
         "context_cap": 32768, "prompt_style": "structured"},
        {"match": "demo-local-seam", "roles": ["t1"], "priority": 90,
         "context_cap": 16384, "prompt_style": "structured"},
    ]
    return cfg


def synthetic_report() -> dict:
    return {
        "host": {"gpus": [{"name": "synthetic GPU", "vram_free_gb": 12.0}], "contention": []},
        "endpoints": [
            {"name": "local-workstation", "base_url": LOCAL_URL, "kind": "lmstudio",
             "scope": "loopback", "reachable": True, "max_parallel": 1,
             "models": [
                 {"id": "demo-local-small", "type": "llm", "loaded": True,
                  "loaded_context": 8192, "size_bytes": 4 * 1024 ** 3},
                 {"id": "demo-local-large", "type": "llm", "loaded": False,
                  "max_context": 32768, "size_bytes": 10 * 1024 ** 3},
                 {"id": "demo-local-seam", "type": "llm", "loaded": True,
                  "loaded_context": 16384, "size_bytes": 6 * 1024 ** 3},
             ]},
            {"name": "unapproved-cloud", "base_url": "https://models.example.com/v1",
             "kind": "openai", "scope": "cloud", "reachable": True,
             "models": [{"id": "demo-local-large", "loaded": True, "loaded_context": 32768}]},
            {"name": "unavailable-node", "base_url": "http://review-node.home.arpa:8000/v1",
             "kind": "openai", "scope": "lan", "reachable": False,
             "models": []},
        ],
    }


def route_summary(result: dict) -> dict:
    return {
        "role": result["role"],
        "selected": [{k: r[k] for k in ("endpoint", "model", "status", "context", "max_parallel")}
                     for r in result["routes"]],
        "excluded": result["excluded"],
    }


def job_summary(job: engine.Job) -> dict:
    record = job.summary()
    return {k: record[k] for k in ("done", "packets_total", "packets_finished",
                                  "delegated", "recorded", "stale", "errors")}


@contextmanager
def fixture_environment(name, value):
    previous = os.environ.get(name)
    os.environ[name] = str(value)
    try:
        yield
    finally:
        if previous is None:
            del os.environ[name]
        else:
            os.environ[name] = previous


def owned_fixture_job(root, cfg, report, turn):
    owner = runs.create(root, SESSION, turn)
    try:
        job_id, _ = runs.reserve(owner["run_id"], root, SESSION, owner["owner_token"], "t0", None)
        with fixture_environment("CROSSCHECK_WORKER_ID", job_id):
            job = engine.run(root, cfg, "t0", session_id=SESSION, report=report, env={})
        runs.publish(job_id, job.summary(), "done")
        return job_summary(job)
    finally:
        runs.close_turn(SESSION, turn)


def run() -> dict:
    scenarios = []
    checks = []

    def confirm(name: str, condition: bool) -> None:
        if not condition:
            raise AssertionError(name)
        checks.append({"check": name, "passed": True})

    with tempfile.TemporaryDirectory(prefix="crosscheck-resource-demo-") as directory:
        temp = Path(directory)
        root = temp / "synthetic-source"
        root.mkdir()
        with fixture_environment("CROSSCHECK_HOME", temp / "crosscheck-state"), \
             patch("crosscheck.net.request_json", side_effect=AssertionError("Network is forbidden in this fixture")) as http, \
             patch("crosscheck.net.port_open", side_effect=AssertionError("Port probing is forbidden in this fixture")) as ports:
            cfg = configuration()
            git(root, "init", "-q", "-b", "main")
            write(root, "README.md", "Synthetic public resource-planning fixture.\n")
            git(root, "add", "README.md")
            git(root, "-c", "user.name=Synthetic Fixture", "-c", "user.email=fixture@example.com",
                "commit", "-qm", "Synthetic baseline")
            engine.start_session(root, cfg, SESSION)
            sources = source_files()
            for relative, content in sources.items():
                write(root, relative, content)
            scope = engine.scope(root, cfg, SESSION)
            confirm("Six complete synthetic source files are in the session scope", len(scope["files"]) == 6)

            report = synthetic_report()
            ranked = discovery.routes(report, cfg, "t0")
            confirm("T0 selects the loaded role-eligible small model", len(ranked["routes"]) == 1 and ranked["routes"][0]["model"] == "demo-local-small")
            confirm("The effective context honors the loaded/profile cap", ranked["routes"][0]["context"] == 8192)
            scenarios.append({
                "id": "loaded-worker", "title": "Use the eligible model already in memory",
                "question": "Which available resource can do this bounded file review now?",
                "inputs": {"telemetry": "synthetic provider snapshot", "role": "t0", "auto_load": "never",
                           "loaded_context_tokens": 8192, "local_slots": 1},
                "observed": route_summary(ranked),
                "why_it_matters": "The frontier agent can use an already resident worker without requesting a larger model load. Eligibility, profile and context matter; this is not lowest-price or smartest-model optimization.",
                "source_functions": ["discovery.routes", "profiles.resolve"],
            })
            reasons = [item["reason"] for item in ranked["excluded"]]
            confirm("The larger unloaded model is not automatically loaded", any("not loaded" in reason for reason in reasons))
            confirm("A role-ineligible model is excluded from T0", any("does not allow t0" in reason for reason in reasons))
            confirm("A disallowed cloud endpoint is excluded", any("cloud endpoint (not allowed)" in reason for reason in reasons))
            discovery_cfg = copy.deepcopy(cfg)
            discovery_cfg["endpoints"] = [{"name": "unapproved-cloud", "base_url": "https://models.example.com/v1"}]
            candidate_policy = discovery.candidate_endpoints(discovery_cfg, {})
            confirm("Cloud candidate is marked not contacted before any probe", len(candidate_policy) == 1 and candidate_policy[0].get("billing_status") == "metered_or_public" and bool(candidate_policy[0].get("skipped")))
            scenarios.append({
                "id": "policy-exclusions", "title": "Availability does not override the user's routing policy",
                "question": "Why not send the packet to every listed model?",
                "inputs": {"allow_cloud_endpoints": False, "auto_load": "never", "role": "t0"},
                "observed": {"excluded": ranked["excluded"], "unreachable_endpoint_selected": False,
                             "inference_or_discovery_requests": 0, "candidate_policy": candidate_policy},
                "why_it_matters": "An installed but unloaded model, the wrong review role and an unapproved cloud endpoint are distinct reasons to avoid a route. Unreachable endpoints yield no route; the current route result does not emit a separate exclusion row for every unreachable endpoint.",
                "source_functions": ["discovery.candidate_endpoints", "discovery.routes"],
            })

            budget = engine._budget(ranked["routes"], cfg)
            packets = engine.t0_packets(root, scope["files"], budget, planner.base_ref(root, scope["base_commit"]))
            queued, offered = engine.split_packets(packets, lanes=1, routing=cfg["routing"])
            confirm("The default keeps all six files and every window in the local queue",
                    queued == packets and not offered)
            split = {**cfg["routing"], "hybrid": "split"}
            local, host = engine.split_packets(packets, lanes=1, routing=split)
            local_files = sorted({p["key"] for p in local})
            host_files = sorted({p["key"] for p in host})
            long_packets = [p for p in packets if p["key"] == "demo_shop/export_fields.py"]
            confirm("The large fixture is divided into overlapping source windows", len(long_packets) > 1)
            confirm("The one-lane/two-round plan keeps two small files local", local_files == ["demo_shop/tax.py", "demo_shop/totals.py"])
            confirm("The opt-in split offers four separate whole-file groups",
                    len(host_files) == 4 and not set(local_files).intersection(host_files))
            confirm("Every source window is assigned to exactly one lane", len(local) + len(host) == len(packets))
            delegation = [engine._delegation(p, "optional overflow: ask before sending to a host")
                          for p in engine._whole_targets(host)]
            scenarios.append({
                "id": "proactive-split", "title": "Keep the default queue local and preview an optional split",
                "question": "What happens when the review is larger than the local lane budget?",
                "inputs": {"changed_files": 6, "default_policy": cfg["routing"]["hybrid"],
                           "comparison_policy": split["hybrid"], "local_lanes": 1, "local_packets_per_slot": 2,
                           "source_token_budget": budget, "budget_is_estimated_source_tokens": True},
                "observed": {"default_local_packets": len(queued), "default_host_packets": len(offered),
                             "local_files": local_files, "host_files": host_files,
                             "packets_total": len(packets), "local_packets": len(local), "host_packets": len(host),
                             "large_file_windows": [{"start": p["unit"]["start"], "end": p["unit"]["end"]} for p in long_packets],
                             "delegations": delegation, "file_groups_preserved": True},
                "why_it_matters": "The default queues all six files locally. An operator who selects split mode can preview four whole-file handoffs. Sending them to a host requires separate approval. The round count estimates queue size.",
                "source_functions": ["engine._budget", "planner.t0_units", "engine.t0_packets", "engine.split_packets", "engine._delegation", "engine.Job.wait"],
            })

            optional = copy.deepcopy(cfg)
            optional["routing"]["auto_load"] = "if-free"
            load_report = {"host": {"gpus": [{"vram_free_gb": 8.0}], "contention": []},
                           "endpoints": [{"name": "empty-local-server", "base_url": LOCAL_URL,
                                          "kind": "lmstudio", "scope": "loopback", "reachable": True,
                                          "models": [{"id": "demo-local-small", "loaded": False,
                                                      "size_bytes": 4 * 1024 ** 3, "max_context": 8192}]}]}
            optional_ready = discovery.routes(load_report, optional, "t0")
            confirm("Explicit opt-in plus synthetic headroom can make one model loadable", optional_ready["routes"][0]["status"] == "loadable")
            load_report["host"]["contention"] = [{"name": "synthetic-render-job", "reserve_vram_gb": 4.0, "block_auto_load": True}]
            contended = discovery.routes(load_report, optional, "t0")
            confirm("A configured contention rule prevents automatic loading", not contended["routes"] and "auto-load blocked" in contended["excluded"][0]["reason"])
            scenarios.append({
                "id": "contention", "title": "Respect an occupied machine before loading more work",
                "question": "Should CrossCheck load another model while another workload owns capacity?",
                "inputs": {"auto_load": "if-free (explicit fixture opt-in)", "synthetic_free_vram_gb": 8.0,
                           "synthetic_model_size_gb": 4.0, "headroom_gb": 1.5,
                           "contention_rule": "synthetic-render-job blocks auto-load"},
                "observed": {"without_contention": route_summary(optional_ready), "with_contention": route_summary(contended), "model_loads_requested": 0},
                "why_it_matters": "The same installed model can be eligible when explicitly allowed and capacity is available, then excluded when a configured workload blocks loading. This protects model residency; it is not global GPU scheduling, process preemption or proof that all background activity is visible.",
                "source_functions": ["hostinfo.contention", "discovery._estimate_gb", "discovery.routes"],
            })

            busy_cfg = copy.deepcopy(cfg)
            busy_cfg["routing"]["hybrid"] = "local-first"
            lease = slots.try_acquire(LOCAL_URL, per_endpoint=1, total=1)
            confirm("The fixture acquires a real endpoint and machine lease", lease is not None)
            try:
                busy = slots.in_use(LOCAL_URL, per_endpoint=1, total=1)
                confirm("The acquired lease is visible to slot inspection", busy["machine"] == 1 and busy["endpoint"] == 1)
                confirm("A competing request cannot acquire the same endpoint", slots.try_acquire(LOCAL_URL, 1, 1) is None)
                busy_job = owned_fixture_job(root, busy_cfg, report, "busy-fixture")
                confirm("An actual engine job delegates all six file groups when the slot is occupied", len(busy_job["delegated"]) == 6)
                confirm("Busy fallback does not record invented local reviews", not busy_job["recorded"] and not busy_job["errors"])
                confirm("Busy fallback reports the slot reason", all("slots busy" in d["reason"] for d in busy_job["delegated"]))
            finally:
                if lease is not None:
                    lease.release()
            released = slots.in_use(LOCAL_URL, per_endpoint=1, total=1)
            confirm("The real slot leases are released after the fixture", released["machine"] == 0 and released["endpoint"] == 0)
            scenarios.append({
                "id": "busy-fallback", "title": "Hand off instead of building an invisible local queue",
                "question": "What if another CrossCheck job already holds the local capacity?",
                "inputs": {"per_endpoint_cap": 1, "machine_cap": 1, "slot_wait_seconds": 0,
                           "hybrid": "local-first only to isolate the busy-slot case"},
                "observed": {"slots_while_held": busy, "job": busy_job, "slots_after_release": released},
                "why_it_matters": "The actual engine checks a shared OS-backed lease before inference. This fixture's occupied lane causes a handoff with a reason, not a fake successful review. The zero wait is a demonstration setting; the candidate's built-in wait is 45 seconds. Caps coordinate this machine's CrossCheck processes, not every client on every machine.",
                "source_functions": ["slots.try_acquire", "slots.acquire", "slots.in_use", "engine._run"],
            })

            unavailable = {"host": {}, "endpoints": []}
            unavailable_job = owned_fixture_job(root, cfg, unavailable, "offline-fixture")
            confirm("No local route yields six explicit host handoffs", len(unavailable_job["delegated"]) == 6)
            confirm("The no-route job neither drops work nor fabricates review records", unavailable_job["packets_total"] == unavailable_job["packets_finished"] and not unavailable_job["recorded"])
            scenarios.append({
                "id": "unavailable-fallback", "title": "Keep the workflow useful when local inference is absent",
                "question": "Does the workflow depend on owning an always-on local model server?",
                "inputs": {"eligible_local_routes": 0},
                "observed": unavailable_job,
                "why_it_matters": "Each unavailable file remains visible with a suggested reviewer. The owner can retry locally or authorize a host route after checking the account and billing mode.",
                "source_functions": ["engine._run", "engine._whole_targets", "engine._delegation"],
            })

            requirements = engine.requirements(root, cfg, scope)
            coordinator = runs.create(root, SESSION, "system-fixture")
            try:
                packet = engine.packet_prompt(root, cfg, "t0", "demo_shop/totals.py", session_id=SESSION,
                                              run_id=coordinator["run_id"], owner_token=coordinator["owner_token"])
                system = engine.t2_brief(root, cfg, SESSION, run_id=coordinator["run_id"],
                                         owner_token=coordinator["owner_token"])
            finally:
                runs.close_turn(SESSION, "system-fixture")
            confirm("The delegated packet names a concrete file and has an issued ticket", packet["files"] == ["demo_shop/totals.py"] and bool(packet["ticket"]))
            confirm("The six-file change requires the head-level system review", requirements["t2_required"] is True)
            confirm("The system brief provides source scope and rehearsal guidance", "systems integrator" in system["brief"] and "rehearsals" in system["brief"])
            scenarios.append({
                "id": "head-system-review", "title": "Reserve system judgment for the coordinating agent",
                "question": "Who decides whether local findings add up to a working change?",
                "inputs": {"changed_files": 6, "t2_min_files": cfg["gate"]["t2_min_files"]},
                "observed": {"t0_files": requirements["t0_files"],
                             "t1_clusters": [c["files"] for c in requirements["t1_clusters"]],
                             "t2_required": requirements["t2_required"], "verification_required": requirements["verification_required"],
                             "system_brief_excerpt": system["brief"].split("## Changed files")[0].strip()},
                "why_it_matters": "Bounded workers contribute observations; the head receives seams, source interfaces and system hazards. A review hierarchy preserves a place for integration judgment and actual verification instead of treating worker agreement as acceptance.",
                "source_functions": ["engine.requirements", "planner.clusters", "engine.t2_brief", "prompts.t2_brief"],
            })
            confirm("No HTTP/model request was attempted", http.call_count == 0)
            confirm("No port probe was attempted", ports.call_count == 0)
            packet_example = {"tier": packet["tier"], "files": packet["files"], "ticket": packet["ticket"],
                              "ticket_note": "Actual ticket from this disposable run; identifiers vary between runs.",
                              "source_sha256": hashlib.sha256(sources["demo_shop/totals.py"].encode("utf-8")).hexdigest(),
                              "source_fingerprint": scope["files"]["demo_shop/totals.py"]["hash"],
                              "prompt": packet["prompt"], "source": sources["demo_shop/totals.py"]}
            fixture = {"files": [{"path": name, "lines": len(text.splitlines()), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                                  "source_fingerprint": scope["files"][name]["hash"]}
                                 for name, text in sorted(sources.items())],
                       "resource_snapshot": report, "provider_observations_are_synthetic": True,
                       "temporary_repository_removed_after_run": True}

    return {"schema_version": 1, "demo": "resource-aware-review-planning", "crosscheck_version": __version__,
            "proof_boundary": "Actual CrossCheck routing, packet planning, slot locks and delegation decisions with synthetic resource/provider inputs; no live model, native host or network.",
            "does_not_establish": ["model review quality", "real hardware or provider telemetry", "cost or latency savings",
                                   "native host execution", "arbitrary-task orchestration", "cluster-wide resource scheduling"],
            "fixture": fixture, "scenarios": scenarios, "packet_example": packet_example,
            "checks": checks, "all_assertions_passed": all(c["passed"] for c in checks),
            "network_requests_attempted": 0, "model_inferences": 0, "host_agents_launched": 0}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write the full observed result to this JSON file.")
    args = parser.parse_args()
    result = run()
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
