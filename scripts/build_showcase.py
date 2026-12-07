#!/usr/bin/env python3
"""Refresh the offline source reader from the current repository files.

The visual layout lives in docs/index.html. This script replaces only its three
embedded JSON data blocks, keeping complete current source and fixture records
available offline. It does not run models, modify runtime code or publish.
"""
from __future__ import annotations

import json
import os
import re
from tempfile import NamedTemporaryFile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/index.html"
SOURCES = (
    "README.md", "LICENSE", "docs/portfolio-guide.md", "docs/engineering-case-study.md",
    "docs/design-decisions.md", "docs/evidence-and-claims.md", "docs/architecture.md",
    "docs/compatibility.md", "docs/host-verification.md", "docs/evaluation-methodology.md",
    "docs/preparation-validation.md", "docs/walkthrough-transcript.md",
    "docs/capabilities.json", "docs/evidence/resource-demo.json", "docs/evidence/gate-demo.json",
    "docs/evidence/media.json", "docs/evidence/validation.json", "docs/host-run-record.json",
    "docs/PUBLICATION.md", "docs/release-and-promotion.md", "docs/local-verification.md",
    ".github/ISSUE_TEMPLATE/bug_report.yml", "demos/README.md", "demos/run_demo.py",
    "demos/run_resource_demo.py", "src/crosscheck/discovery.py", "src/crosscheck/engine.py",
    "src/crosscheck/hostinfo.py", "src/crosscheck/profiles.py", "src/crosscheck/planner.py",
    "src/crosscheck/runs.py", "src/crosscheck/recovery.py", "src/crosscheck/owned_worker.py",
    "src/crosscheck/slots.py", "src/crosscheck/findings.py", "src/crosscheck/ledger.py",
    "src/crosscheck/prompts.py", "src/crosscheck/claim_verification.py", "src/crosscheck/config.py", "src/crosscheck/server.py",
    "src/crosscheck/dispatch.py", "src/crosscheck/cli.py", "src/crosscheck/net.py",
    "tests/test_publication_candidate.py", "tests/test_public_export.py",
    "tests/test_cowork_helper.py", "tests/test_concurrency.py", "config.example.toml",
    "pyproject.toml", "CONTRIBUTING.md", "SECURITY.md", "SUPPORT.md", "CHANGELOG.md",
    "adapters/cowork/README.md", "scripts/prepare_public_export.py",
    "scripts/build_showcase.py", "scripts/refresh_public_manifest.py",
)


def replace_block(page: str, identity: str, value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    pattern = r'(<script type="application/json" id="' + re.escape(identity) + r'">)[\s\S]*?(</script>)'
    result, count = re.subn(pattern, lambda match: match.group(1) + encoded + match.group(2), page)
    if count != 1:
        raise ValueError(f"Expected one {identity} data block; found {count}")
    return result


def main() -> None:
    page = PAGE.read_text(encoding="utf-8")
    files = {relative: (ROOT / relative).read_text(encoding="utf-8") for relative in SOURCES}
    resources = json.loads(files["docs/evidence/resource-demo.json"])
    lifecycle = json.loads(files["docs/evidence/gate-demo.json"])
    for identity, value in (("repository-data", files), ("resource-data", resources),
                            ("lifecycle-data", lifecycle)):
        page = replace_block(page, identity, value)
    with NamedTemporaryFile(dir=PAGE.parent, delete=False) as output:
        pending = Path(output.name)
    try:
        pending.write_text(page, encoding="utf-8", newline="\n")
        if os.name == "posix":
            # Rebuilding a shared checkout must keep the page readable by its server.
            pending.chmod(PAGE.stat().st_mode & 0o777)
        pending.replace(PAGE)
    finally:
        pending.unlink(missing_ok=True)
    print(json.dumps({"embedded_complete_documents": len(files),
                      "resource_scenarios": len(resources.get("scenarios", [])),
                      "lifecycle_events": len(lifecycle.get("events", [])),
                      "page_bytes": len(page.encode("utf-8")), "published": False}, indent=2))


if __name__ == "__main__":
    main()
