#!/usr/bin/env python3
"""Validate or materialize the exact reviewed public snapshot without publishing.

Run without a destination to validate only. The manifest's file list excludes
the manifest itself; its validated bytes are copied separately. Unlisted files,
private Git history and local runtime state are never copied. --initialize-git
creates an empty main repository in the output; it adds no commit or remote.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = "docs/public-export-manifest.json"
FORBIDDEN_PARTS = {
    ".git", ".crosscheck", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea", ".vscode",
    "node_modules", "implementation", "upload",
}
FORBIDDEN_NAMES = {
    ".gitmodules", ".ds_store", "id_rsa", "id_ed25519",
    "credentials.json", "secrets.json", "secrets.toml",
}
FORBIDDEN_SUFFIXES = {
    ".pem", ".key", ".p12", ".pfx", ".jks", ".sqlite", ".sqlite3",
    ".db", ".log", ".pyc", ".pyo",
}


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def relative_path(value: object) -> PurePosixPath:
    if not isinstance(value, str) or not value or re.search(r'[\\\x00:*?"<>|]', value):
        raise ValueError("Manifest contains a nonportable or invalid relative path")
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or ".." in path.parts or path.as_posix() != value:
        raise ValueError(f"Unsafe relative path: {value}")
    parts = [part.casefold() for part in path.parts]
    if parts[:2] == [".github", "workflows"] and path.suffix.casefold() in {".yaml", ".yml"}:
        raise ValueError(f"GitHub Actions workflows cannot be exported: {value}")
    if any(part in FORBIDDEN_PARTS or part.startswith(".env") for part in parts):
        raise ValueError(f"Protected material cannot be exported: {value}")
    if parts[-1] in FORBIDDEN_NAMES or path.suffix.casefold() in FORBIDDEN_SUFFIXES:
        raise ValueError(f"Credential or runtime-state path cannot be exported: {value}")
    return path


def no_symlink_components(path: Path, stop: Path | None = None) -> None:
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError("Symlink paths are not accepted for an export")
        if component == stop:
            break


def validated_files(root: Path) -> tuple[dict, bytes, list[tuple[str, bytes]]]:
    root = root.resolve()
    manifest_file = root / MANIFEST_PATH
    no_symlink_components(manifest_file, root)
    manifest_bytes = manifest_file.read_bytes()
    manifest = json.loads(manifest_bytes)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        raise ValueError("Manifest must contain a files array")
    if not manifest["files"]:
        raise ValueError("Manifest contains no reviewed files")
    selected = []
    seen = set()
    for entry in manifest["files"]:
        if not isinstance(entry, dict):
            raise ValueError("Manifest contains an invalid file record")
        relative = relative_path(entry.get("path"))
        name = relative.as_posix()
        if name == MANIFEST_PATH:
            raise ValueError("The manifest must exclude itself from its hash list")
        if name.casefold() in seen:
            raise ValueError(f"Duplicate or case-conflicting manifest path: {name}")
        seen.add(name.casefold())
        expected_size = entry.get("bytes")
        expected_hash = entry.get("sha256")
        if type(expected_size) is not int or expected_size < 0:
            raise ValueError(f"Invalid byte count: {name}")
        if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
            raise ValueError(f"Invalid SHA-256: {name}")
        source = root.joinpath(*relative.parts)
        no_symlink_components(source, root)
        if not source.is_file() or root not in source.resolve().parents:
            raise ValueError(f"Missing or escaped source file: {name}")
        raw = source.read_bytes()
        if len(raw) != expected_size or sha256(raw) != expected_hash:
            raise ValueError(f"Source changed since review: {name}; refresh the manifest after review")
        selected.append((name, raw))
    return manifest, manifest_bytes, selected


def initialize_empty_git(target: Path) -> None:
    # Repository paths, object directories, templates and injected configuration
    # can all be redirected by GIT_* variables inherited from the calling host.
    # Initialization and its checks must use the same isolated Git environment.
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith("GIT_")}
    environment.update({"GIT_CONFIG_NOSYSTEM": "1",
                        "GIT_CONFIG_SYSTEM": os.devnull,
                        "GIT_CONFIG_GLOBAL": os.devnull})

    def git(*arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *arguments], cwd=target, env=environment,
                              check=check, capture_output=True, text=True)

    git("init", "--quiet", "--template=", "--initial-branch=main", str(target))
    git_directory = target / ".git"
    no_symlink_components(git_directory, target)
    if not git_directory.is_dir():
        raise OSError("Export initialization did not create its own .git directory")
    actual_git = Path(git("rev-parse", "--absolute-git-dir").stdout.strip()).resolve()
    actual_worktree = Path(git("rev-parse", "--show-toplevel").stdout.strip()).resolve()
    if actual_git != git_directory.resolve() or actual_worktree != target.resolve():
        raise OSError("Export Git repository or worktree is outside its destination")
    head = git("rev-parse", "--verify", "--quiet", "HEAD", check=False)
    if head.returncode != 1 or head.stdout.strip():
        raise OSError("Export Git repository unexpectedly has a commit or invalid HEAD")
    if git("symbolic-ref", "HEAD").stdout.strip() != "refs/heads/main":
        raise OSError("Export Git repository did not start on an empty main branch")
    if git("for-each-ref", "--format=%(refname)").stdout.strip():
        raise OSError("Export Git repository unexpectedly contains refs")
    if git("remote").stdout.strip():
        raise OSError("Export Git repository unexpectedly has a remote")


def export_snapshot(root: Path, destination: Path | None = None,
                    initialize_git: bool = False) -> dict:
    root = root.resolve()
    if initialize_git and destination is None:
        raise ValueError("--initialize-git requires a destination")
    target = None
    if destination is not None:
        no_symlink_components(destination.absolute())
        target = destination.resolve()
        if target == root or root in target.parents or target in root.parents:
            raise ValueError("Destination must be outside the source and its ancestor chain")
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise ValueError("Destination must be absent or an empty directory")
    manifest, manifest_bytes, selected = validated_files(root)
    if target is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".crosscheck-export-", dir=target.parent) as temporary:
            staged = Path(temporary) / "snapshot"
            staged.mkdir()
            for name, raw in [*selected, (MANIFEST_PATH, manifest_bytes)]:
                output = staged.joinpath(*PurePosixPath(name).parts)
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(raw)
                if name == ".githooks/pre-push" and os.name == "posix":
                    output.chmod(output.stat().st_mode | 0o111)
                if output.read_bytes() != raw:
                    raise OSError(f"Export byte verification failed: {name}")
            if initialize_git:
                initialize_empty_git(staged)
            no_symlink_components(target)
            if target.is_dir():
                target.rmdir()  # Succeeds only while the destination is still empty.
            staged.rename(target)
    return {
        "mode": "validated-only" if target is None else "materialized-snapshot",
        "reviewed_files": len(selected),
        "manifest_included": target is not None,
        "manifest_sha256": sha256(manifest_bytes),
        "candidate_version": manifest.get("candidate_version", manifest.get("core_version")),
        "destination": str(target) if target is not None else None,
        "private_history_copied": False,
        "empty_git_repository_initialized": initialize_git,
        "commit_created": False,
        "remote_added": False,
        "published": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", nargs="?", type=Path,
                        help="Absent or empty directory outside this source checkout")
    parser.add_argument("--initialize-git", action="store_true",
                        help="Initialize empty main history in the export; do not commit or push")
    args = parser.parse_args()
    try:
        result = export_snapshot(ROOT, args.destination, args.initialize_git)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"Public export refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
