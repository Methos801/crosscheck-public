#!/usr/bin/env python3
"""Run a synthetic, offline CrossCheck evidence-lifecycle demonstration.

The actual CrossCheck engine evaluates the gates. Reviewer responses are scripted
fixtures, not model judgments. All Git and ledger writes occur in a disposable
temporary repository. No inference endpoints, credentials, or host hooks are used.
"""
from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src"
if SOURCE.is_dir():
    sys.path.insert(0, str(SOURCE))

from crosscheck import __version__, config, engine

SESSION = "synthetic-public-demo"
BUGGY = "def total_cents(lines):\n    return sum(price for price, quantity in lines)\n"
QUANTITY_FIXED = (
    "def total_cents(lines):\n"
    "    return sum(price * quantity for price, quantity in lines)\n"
)
FULLY_FIXED = (
    "def total_cents(lines):\n"
    "    if any(price < 0 or quantity < 0 for price, quantity in lines):\n"
    "        raise ValueError('price and quantity must be nonnegative')\n"
    "    return sum(price * quantity for price, quantity in lines)\n"
)
PRICING = (
    "from demo_shop.totals import total_cents\n\n"
    "def quote(lines, delivery_cents=0):\n"
    "    return total_cents(lines) + delivery_cents\n"
)
CHECKOUT = (
    "from demo_shop.pricing import quote\n\n"
    "def receipt(lines, delivery_cents=0):\n"
    "    return {'currency': 'USD', 'total_cents': quote(lines, delivery_cents)}\n"
)
VERIFY = '''import json
import sys
from demo_shop.checkout import receipt

results = []
cases = [
    ("quantity-and-delivery", [(1000, 2), (250, 4)], 500, 3500),
    ("empty-basket", [], 0, 0),
    ("zero-quantity", [(1000, 0)], 0, 0),
]
for name, lines, delivery, expected in cases:
    actual = receipt(lines, delivery)["total_cents"]
    results.append({"case": name, "expected": expected, "actual": actual,
                    "passed": actual == expected})
if "--negative" in sys.argv:
    rejected = False
    try:
        receipt([(1000, -1)])
    except ValueError:
        rejected = True
    results.append({"case": "reject-negative-quantity", "passed": rejected})
print(json.dumps({"checks": results, "passed": all(r["passed"] for r in results)}))
raise SystemExit(0 if all(r["passed"] for r in results) else 1)
'''


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True,
                   capture_output=True, stdin=subprocess.DEVNULL)


def write(root: Path, rel: str, content: str) -> None:
    destination = root / rel
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")


def verify(root: Path, negative: bool = False) -> tuple[str, dict]:
    args = [sys.executable, "-B", "verify_checkout.py"]
    if negative:
        args.append("--negative")
    result = subprocess.run(args, cwd=root, capture_output=True, text=True,
                            stdin=subprocess.DEVNULL, timeout=15)
    if result.returncode not in (0, 1):
        raise RuntimeError("Fixture command failed unexpectedly: " + result.stderr)
    payload = json.loads(result.stdout)
    assert payload["passed"] == (result.returncode == 0)
    command = "python -B verify_checkout.py" + (" --negative" if negative else "")
    return command, payload


def record_verification(root: Path, cfg: dict, command: str, payload: dict) -> None:
    engine.record_verification(
        root, cfg, outcome="pass" if payload["passed"] else "fail",
        commands=[command], scenarios=[c["case"] for c in payload["checks"]],
        results=json.dumps(payload, sort_keys=True),
        not_exercised=["Real model review, host hooks, concurrent writers, currency conversion, and production deployment"],
        session_id=SESSION,
    )


def scripted_reviews(root: Path, cfg: dict) -> None:
    clean = {"verdict": "clean", "findings": [],
             "not_checked": ["Synthetic fixture response; no model or independent reviewer ran."]}
    st = engine.status(root, cfg, SESSION)
    for rel in st["requirements"]["t0_files"]:
        ticket = engine.packet_prompt(root, cfg, "t0", rel, session_id=SESSION)
        engine.record_review(root, cfg, "t0", clean, "scripted-demo-fixture",
                             ticket=ticket["ticket"])
    for cluster in st["requirements"]["t1_clusters"]:
        ticket = engine.packet_prompt(root, cfg, "t1", cluster["id"], session_id=SESSION)
        engine.record_review(root, cfg, "t1", clean, "scripted-demo-fixture",
                             ticket=ticket["ticket"])
    if st["requirements"]["t2_required"]:
        ticket = engine.t2_brief(root, cfg, SESSION)
        engine.record_review(root, cfg, "t2", clean, "scripted-demo-fixture",
                             ticket=ticket["ticket"])


def run() -> dict:
    cfg = copy.deepcopy(config.DEFAULTS)
    cfg["gate"]["mode"] = "enforce"  # Explicit only inside this disposable fixture.
    cfg["routing"].update(scan_env=False, scan_ports=False, auto_load="never",
                          allow_cloud_endpoints=False, env_credentials=False)
    cfg["endpoints"] = []
    events: list[dict] = []

    with tempfile.TemporaryDirectory(prefix="crosscheck-synthetic-") as temporary:
        root = Path(temporary)
        git(root, "init", "-q", "-b", "main")
        git(root, "config", "user.name", "Synthetic demo")
        git(root, "config", "user.email", "demo@example.invalid")
        write(root, "README.md", "Synthetic disposable fixture. No real customer or project data.\n")
        write(root, "verify_checkout.py", VERIFY)
        git(root, "add", "README.md", "verify_checkout.py")
        git(root, "commit", "-q", "-m", "Synthetic baseline")
        engine.start_session(root, cfg, SESSION)
        write(root, "demo_shop/totals.py", BUGGY)
        write(root, "demo_shop/pricing.py", PRICING)
        write(root, "demo_shop/checkout.py", CHECKOUT)

        def gate_event(name: str, expected: str, **details) -> dict:
            gate = engine.gate(root, cfg, SESSION)
            assert gate["decision"] == expected, (name, gate)
            event = {"stage": name, "decision": gate["decision"],
                     "missing_count": len(gate["status"]["missing"]),
                     "scope_files": sorted(gate["status"]["scope"]["files"]), **details}
            events.append(event)
            return gate

        initial = gate_event("missing-current-reviews", "BLOCK")
        assert initial["status"]["requirements"]["file_count"] == 3
        assert initial["status"]["requirements"]["t2_required"]
        command, failing = verify(root)
        assert not failing["passed"]
        record_verification(root, cfg, command, failing)
        ticket = engine.packet_prompt(root, cfg, "t0", "demo_shop/totals.py", session_id=SESSION)
        engine.record_review(root, cfg, "t0", {
            "verdict": "issues", "findings": [{
                "severity": "major", "hazard": "contracts", "file": "demo_shop/totals.py",
                "line": 2, "evidence": "return sum(price for price, quantity in lines)",
                "problem": "The quantity is ignored: the fixture undercharges a multi-item basket.",
                "fix": "Multiply each unit price by its quantity before summing.",
            }], "not_checked": ["Scripted finding; not discovered by a model."]
        }, "scripted-demo-fixture", ticket=ticket["ticket"])
        issue = gate_event("planted-defect-and-failing-verification", "BLOCK", checks=failing["checks"])
        assert issue["status"]["open_findings"]

        stale = engine.packet_prompt(root, cfg, "t0", "demo_shop/totals.py", session_id=SESSION)
        write(root, "demo_shop/totals.py", QUANTITY_FIXED)
        rejected = False
        try:
            engine.record_review(root, cfg, "t0", {"verdict": "clean", "findings": []},
                                 "scripted-demo-fixture", ticket=stale["ticket"])
        except ValueError as exc:
            rejected = "stale ticket" in str(exc)
        assert rejected, "A review issued before the edit must be rejected."
        events.append({"stage": "pre-edit-review-ticket", "decision": "REJECTED_STALE"})
        scripted_reviews(root, cfg)
        gate_event("fresh-scripted-reviews-need-verification", "BLOCK")
        command, passing = verify(root)
        assert passing["passed"]
        record_verification(root, cfg, command, passing)
        gate_event("current-reviews-and-passing-checks", "PASS", checks=passing["checks"])

        write(root, "demo_shop/checkout.py", CHECKOUT + "\n# Later edit changes the reviewed bytes.\n")
        changed = gate_event("later-edit-invalidates-evidence", "BLOCK")
        assert any(item["tier"] == "t0" for item in changed["status"]["missing"])
        scripted_reviews(root, cfg)
        command, passing = verify(root)
        record_verification(root, cfg, command, passing)
        gate_event("reviews-and-checks-refreshed", "PASS")

        command, expanded = verify(root, negative=True)
        assert not expanded["passed"]
        record_verification(root, cfg, command, expanded)
        failed = gate_event("newly-exercised-negative-input-fails", "BLOCK", checks=expanded["checks"])
        assert any("verification" in problem for problem in failed["problems"])
        write(root, "demo_shop/totals.py", FULLY_FIXED)
        scripted_reviews(root, cfg)
        command, final = verify(root, negative=True)
        assert final["passed"]
        record_verification(root, cfg, command, final)
        gate_event("negative-input-fixed-and-reverified", "PASS", checks=final["checks"])

    return {
        "schema_version": 1, "demo": "synthetic-evidence-lifecycle",
        "crosscheck_version": __version__, "all_demo_assertions_passed": True,
        "engine": "actual CrossCheck Python engine", "reviewer": "scripted fixtures; no model",
        "network_calls": 0, "repository": "disposable synthetic repository removed after run",
        "scope": "Gate bookkeeping, stale tickets, changing bytes, and actual fixture test outcomes",
        "does_not_establish": ["model review quality", "native host integration", "production readiness", "cost savings"],
        "events": events,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Optional destination for the JSON result.")
    args = parser.parse_args()
    result = run()
    rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8", newline="\n")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
