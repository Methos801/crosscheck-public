"""Offline helper checks; these do not qualify a live Cowork platform integration."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
NAMES = ("crosscheck-cowork", "crosscheck-documents", "crosscheck-verify")
HELPERS = [ROOT / "adapters" / "cowork" / name / "scripts" / "cc.py" for name in NAMES]


@pytest.fixture
def helper_run(tmp_path):
    root = tmp_path / "review"
    (root / "files").mkdir(parents=True)
    (root / "originals").mkdir()

    def invoke(*args):
        return subprocess.run([sys.executable, str(HELPERS[1]), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", timeout=10)

    return root, invoke


def test_cowork_helper_copies_are_identical():
    assert len({path.read_bytes() for path in HELPERS}) == 1


def test_cowork_receipts_match_and_reject_changed_or_missing_bytes(helper_run):
    root, invoke = helper_run
    source = root / "files" / "fixture.py"
    data = b"value = 1\n"
    source.write_bytes(data)
    (root / "expected.json").write_text(json.dumps({
        "fixture.py": "sha256:" + hashlib.sha256(data).hexdigest()
    }), encoding="utf-8")
    assert invoke("receipts", root).returncode == 0
    assert json.loads((root / "receipts.json").read_text())["fixture.py"]["status"] == "MATCH"
    source.write_bytes(data + b"changed = True\n")
    assert invoke("receipts", root).returncode == 1
    assert json.loads((root / "receipts.json").read_text())["fixture.py"]["status"] == "MISMATCH"
    source.unlink()
    assert invoke("receipts", root).returncode == 1
    assert json.loads((root / "receipts.json").read_text())["fixture.py"]["status"] == "MISSING"


def test_cowork_evidence_uses_actual_text_and_bounded_line_window(helper_run):
    root, invoke = helper_run
    (root / "files" / "fixture.py").write_text(
        "first = 1\nsecond = 2\nreturn_value = 3\nline_four = 4\nline_five = 5\n",
        encoding="utf-8")
    findings = [
        {"id": "exact", "file": "fixture.py", "line": 3, "evidence": "return_value = 3"},
        {"id": "nearby", "file": "fixture.py", "line": 1, "evidence": "return_value = 3"},
        {"id": "absent", "file": "fixture.py", "line": 3, "evidence": "invented nonexistent line"},
        {"id": "too_far", "file": "fixture.py", "line": 1, "evidence": "line_five = 5"},
    ]
    findings_path = root / "findings.json"
    findings_path.write_text(json.dumps(findings), encoding="utf-8")
    assert invoke("evidence", root, findings_path).returncode == 0
    result = {row["id"]: row["status"] for row in json.loads((root / "evidence.json").read_text())}
    assert result == {"exact": "CONFIRMED", "nearby": "CONFIRMED",
                      "absent": "UNCONFIRMED", "too_far": "UNCONFIRMED"}
    # A successful helper process is not evidence that every finding was confirmed.


def test_cowork_malformed_finding_envelope_is_not_a_success(helper_run):
    root, invoke = helper_run
    findings_path = root / "findings.json"
    findings_path.write_text('{"unexpected": "object instead of list"}', encoding="utf-8")
    assert invoke("evidence", root, findings_path).returncode != 0


def test_cowork_recheck_detects_stale_original_and_altered_reviewed_copy(helper_run):
    root, invoke = helper_run
    original = root / "originals" / "notes.txt"
    data = "Release notes\n\nThe review is pending.\n"
    original.write_text(data, encoding="utf-8")
    assert invoke("extract", root).returncode == 0
    reviewed_bytes = (root / "files" / "notes.txt.txt").read_bytes()
    assert reviewed_bytes == b"Release notes\nThe review is pending.\n"
    receipt = json.loads((root / "extract.json").read_text(encoding="utf-8"))["notes.txt"]
    assert receipt["text_sha256"] == hashlib.sha256(reviewed_bytes).hexdigest()
    assert invoke("recheck", root).returncode == 0
    original.write_text("Release notes\n\nThe review is complete.\n", encoding="utf-8")
    assert invoke("recheck", root).returncode == 1
    original.write_text(data, encoding="utf-8")
    (root / "files" / "notes.txt.txt").write_text("Altered reviewer text\n", encoding="utf-8")
    assert invoke("recheck", root).returncode == 1


def test_cowork_incomplete_extraction_cannot_claim_all_same(helper_run):
    root, invoke = helper_run
    cases = [{}, {"notes.txt": {"status": "EMPTY"}},
             {"notes.txt": {"status": "SKIPPED"}}]
    for report in cases:
        (root / "extract.json").write_text(json.dumps(report), encoding="utf-8")
        result = invoke("recheck", root)
        assert result.returncode == 1, result.stdout
        assert "ALL SAME" not in result.stdout
        assert "NOT EXTRACTED" in result.stdout
