#!/usr/bin/env python3
"""Refresh hashes for an existing, deliberately reviewed public file selection.

This never adds files automatically. Add a new entry to the manifest's files
array only after reviewing that path and its content. Then run this command
after rebuilding the showcase and rerunning the affected checks. Hash refresh
is an integrity operation; it does not perform or replace content review.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from prepare_public_export import MANIFEST_PATH, no_symlink_components, relative_path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    manifest_file = ROOT / MANIFEST_PATH
    no_symlink_components(manifest_file, ROOT)
    manifest = json.loads(manifest_file.read_bytes())
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ValueError("An existing reviewed manifest with a nonempty files array is required")
    refreshed = []
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Invalid manifest entry")
        name = relative_path(entry.get("path")).as_posix()
        if name == MANIFEST_PATH or name.casefold() in seen:
            raise ValueError(f"Self-referential or duplicate selection: {name}")
        seen.add(name.casefold())
        source = ROOT / name
        no_symlink_components(source, ROOT)
        if not source.is_file() or ROOT not in source.resolve().parents:
            raise ValueError(f"Missing or escaped source: {name}")
        raw = source.read_bytes()
        refreshed.append({"path": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
    manifest["files"] = sorted(refreshed, key=lambda item: item["path"])
    manifest_file.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Refreshed {len(refreshed)} existing selected paths; no files were added and nothing was published.")


if __name__ == "__main__":
    main()
