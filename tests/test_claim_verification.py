import json

import pytest

from crosscheck import claim_verification, engine, findings, ledger
from crosscheck.dispatch import Route


CODE = [
    "pub fn next_attempt(attempt: u8, cap: u8) -> u8 {",
    "    if attempt >= cap { return cap; }",
    "    attempt + 1",
    "}",
]
ASSERTION = "The guard passes (255 >= 255 is false), so the addition overflows."


def review(hazard="bounds-scale", problem=ASSERTION):
    return {"verdict": "issues", "findings": [
        {"hazard": hazard, "severity": "major", "line": 3, "evidence": "attempt + 1",
         "problem": problem, "fix": "Use a saturating increment."},
    ]}


@pytest.mark.parametrize(("hazard", "problem", "seam", "annotation"), [
    ("bounds-scale", ASSERTION, False, True),
    ("contracts", "The guard passes (`255 >= 255` is false).", False, True),
    ("bounds-scale", "The guard executes because 255 >= 255 is true.", False, False),
    ("bounds-scale", "The expression 1255255 >= 1255255 is false.", False, False),
    ("bounds-scale", "The calculation (1 + 255 >= 256 is true) passes.", False, False),
    ("bounds-scale", "The check 9 < 4 is true.", False, False),
    ("concurrency", ASSERTION, False, False),
    ("ordering-timing", ASSERTION, False, False),
    ("contracts", ASSERTION, True, False),
])
def test_literal_annotation_is_narrow(hazard, problem, seam, annotation):
    files = {"attempt.rs": CODE}
    if seam:
        files["caller.rs"] = ["pub fn call() {}"]
    finding = findings.normalize(review(hazard, problem), files, "attempt.rs")["findings"][0]
    original = dict(finding)
    claim_verification.annotate([finding], files)
    assert {k: v for k, v in finding.items() if k != "verification"} == original
    assert ("verification" in finding) == annotation
    if annotation:
        assert finding["verification"] == {
            "status": "contradicted", "method": "literal-comparison",
            "expression": "255 >= 255", "reported": False, "actual": True,
        }


@pytest.mark.parametrize("enabled", [False, True])
def test_local_record_preserves_claim_and_gate(repo, cfg_for, mock_server, monkeypatch, enabled):
    cfg = cfg_for(repo, mode="enforce")
    cfg["profiles"][0]["verify_findings"] = enabled
    monkeypatch.setattr(Route, "chat", lambda *_: json.dumps(review()))
    engine.start_session(repo, cfg, "claim")
    (repo / "attempt.rs").write_text("\n".join(CODE) + "\n", encoding="utf-8")
    job = engine.run(repo, cfg, "t0", session_id="claim", env={}, report={
        "host": {}, "endpoints": [
            {"name": "mock", "base_url": mock_server.base, "kind": "lmstudio", "reachable": True,
             "scope": "loopback", "models": [{"id": "good-coder-14b", "type": "llm", "loaded": True,
                                             "loaded_context": 32768}]},
        ],
    })
    [result] = job.summary()["recorded"]
    [finding] = result["findings"]
    assert finding["severity"] == "major"
    assert ("verification" in finding) == enabled
    assert result["verdict"] == "issues"
    [saved] = [row for row in ledger.records(repo) if row["kind"] == "review"]
    assert ("verification" in saved["findings"][0]) == enabled
    assert engine.gate(repo, cfg, "claim")["decision"] == "BLOCK"
