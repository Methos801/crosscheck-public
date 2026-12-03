"""Inspect synthetic trials and publish counts after a human checks the cited evidence."""
import argparse
import json
from pathlib import Path
import sqlite3
import statistics

from .qualification_cases import SEAMS, UNITS
from .trials import summarize


def report(path, suite=None, grades=None):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        deployments = dict(db.execute("SELECT suite,metadata FROM deployments"))
        if not suite and len(deployments) == 1:
            suite = next(iter(deployments))
        if suite not in deployments:
            raise ValueError("choose a suite from " + ", ".join(deployments))
        meta = json.loads(deployments[suite])
        rows = [json.loads(r[0]) for r in db.execute("SELECT result FROM trials WHERE suite=?", (suite,))]
    finally:
        db.close()
    if grades is None:
        return {"suite": suite, "trials": rows}
    if grades.get("suite") != suite:
        raise ValueError("grades do not match this deployment and suite")
    used = set()
    valid_faulty = 0
    for row in rows:
        if not row["faulty"] or not row["first_valid"]:
            continue
        valid_faulty += 1
        key = f"{row['case']}/{row['repeat']}"
        decision = grades.get("grades", {}).get(key)
        if decision is None:
            continue
        hit = decision.get("hit")
        if not isinstance(hit, bool) or not str(decision.get("reason") or "").strip():
            raise ValueError("each grade needs a boolean hit and an evidence reason")
        if hit and not any(f.get("evidence_ok") and f.get("id") == decision.get("finding")
                           for f in row.get("findings", [])):
            raise ValueError("a hit must reference an evidence-backed finding in its trial")
        row["adjudicated_hit"] = hit
        used.add(key)
    if used != set(grades.get("grades", {})):
        raise ValueError("unexpected grades outside the observed valid faulty trials")
    cases = (SEAMS if meta["role"] == "t1" else UNITS)[:meta["limit"]]
    metrics = summarize(rows, {c.key for c in cases}, meta["repeat"])
    seconds = sorted(r["seconds"] for r in rows if "seconds" in r)
    complete = (len(cases) == 6 and meta["repeat"] == 3 and metrics["missing"] == 0
                and len(used) == valid_faulty)
    return {"suite_version": meta["suite"], "model": meta["model"], "role": meta["role"],
            "context": meta["context"], "thinking": meta["thinking"], "style": meta["style"],
            **metrics, "graded_faulty": len(used), "scoring_complete": complete,
            "quality_floor_met": bool(complete and metrics["first_valid"] >= 0.9 * metrics["expected"]
                and min(metrics["adjudicated_hits"].values()) >= 2 and metrics["critical_alarms"] == 0),
            "median_reply_seconds": statistics.median(seconds) if seconds else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--suite")
    parser.add_argument("--grades", type=Path)
    args = parser.parse_args()
    grades = json.loads(args.grades.read_text(encoding="utf-8-sig")) if args.grades else None
    print(json.dumps(report(args.database, args.suite, grades), indent=2))


if __name__ == "__main__":
    main()
