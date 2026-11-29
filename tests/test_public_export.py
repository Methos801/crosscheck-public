"""Public export boundaries: private state, changed bytes and path escape."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prepare_public_export.py"
SPEC = importlib.util.spec_from_file_location("prepare_public_export", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
exporter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(exporter)


def make_source(tmp_path: Path, relative: str = "README.md") -> Path:
    root = tmp_path / "source"
    root.mkdir()
    raw = b"Synthetic public example.\n"
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    manifest = root / exporter.MANIFEST_PATH
    manifest.parent.mkdir(exist_ok=True)
    manifest.write_text(json.dumps({"candidate_version": "0.2.2.dev0", "files": [{
        "path": relative, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()
    }]}))
    return root


def test_snapshot_omits_unlisted_private_state_and_history(tmp_path: Path) -> None:
    root = make_source(tmp_path)
    for relative in [".env", ".git/config", ".crosscheck/ledger.json", "untracked.txt"]:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Synthetic private fixture, never an actual credential.")
    destination = tmp_path / "export"
    result = exporter.export_snapshot(root, destination)
    actual = {p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file()}
    assert actual == {"README.md", exporter.MANIFEST_PATH}
    assert (destination / "README.md").read_bytes() == (root / "README.md").read_bytes()
    assert result["private_history_copied"] is False
    assert result["published"] is False
    assert not (destination / ".git").exists()


@pytest.mark.parametrize("relative", ["../outside.txt", "C:/outside.txt", ".git/config",
                                    ".crosscheck/ledger.json", ".env.local", "keys/server.pem"])
def test_protected_or_escaping_manifest_path_is_rejected_before_output(tmp_path: Path,
                                                                     relative: str) -> None:
    root = make_source(tmp_path)
    manifest_file = root / exporter.MANIFEST_PATH
    manifest = json.loads(manifest_file.read_text())
    manifest["files"][0]["path"] = relative
    manifest_file.write_text(json.dumps(manifest))
    destination = tmp_path / "export"
    with pytest.raises(ValueError):
        exporter.export_snapshot(root, destination)
    assert not destination.exists()


def test_modified_reviewed_file_does_not_leave_a_partial_export(tmp_path: Path) -> None:
    root = make_source(tmp_path)
    (root / "README.md").write_text("Changed after review.\n")
    destination = tmp_path / "export"
    with pytest.raises(ValueError, match="Source changed since review"):
        exporter.export_snapshot(root, destination)
    assert not destination.exists()


def test_unsafe_destination_cannot_overwrite_source_or_existing_files(tmp_path: Path) -> None:
    root = make_source(tmp_path)
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    sentinel = occupied / "keep.txt"
    sentinel.write_text("Existing unrelated work.")
    for destination in (root, root / "nested", tmp_path, occupied):
        with pytest.raises(ValueError):
            exporter.export_snapshot(root, destination)
    assert sentinel.read_text() == "Existing unrelated work."
    assert (root / "README.md").read_bytes() == b"Synthetic public example.\n"


def test_symlink_source_cannot_export_an_outside_file(tmp_path: Path) -> None:
    root = make_source(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_bytes((root / "README.md").read_bytes())
    (root / "README.md").unlink()
    try:
        (root / "README.md").symlink_to(outside)
    except OSError:
        pytest.skip("This platform does not permit symlink creation in the test environment")
    destination = tmp_path / "export"
    with pytest.raises(ValueError, match="Symlink"):
        exporter.export_snapshot(root, destination)
    assert not destination.exists()


def test_optional_git_initialization_starts_without_commits_or_remotes(tmp_path: Path) -> None:
    root = make_source(tmp_path)
    destination = tmp_path / "export"
    result = exporter.export_snapshot(root, destination, initialize_git=True)
    assert result["empty_git_repository_initialized"] is True
    head = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=destination,
                          capture_output=True, text=True)
    assert head.returncode != 0
    remotes = subprocess.run(["git", "remote"], cwd=destination, check=True,
                             capture_output=True, text=True)
    assert remotes.stdout.strip() == ""
    branch = subprocess.run(["git", "symbolic-ref", "--short", "HEAD"], cwd=destination,
                            check=True, capture_output=True, text=True)
    assert branch.stdout.strip() == "main"


def test_git_initialization_ignores_hostile_inherited_paths_and_configuration(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = make_source(tmp_path)
    destination = tmp_path / "export"
    outside = tmp_path / "unrelated"
    outside.mkdir()
    worktree = outside / "worktree"
    worktree.mkdir()
    (worktree / "keep.txt").write_bytes(b"Unrelated synthetic work; do not change.\n")
    global_config = outside / "global.gitconfig"
    global_config.write_text('[remote "inherited-global"]\n'
                             '    url = https://example.invalid/private-global.git\n')
    system_config = outside / "system.gitconfig"
    system_config.write_text('[remote "inherited-system"]\n'
                             '    url = https://example.invalid/private-system.git\n')
    hostile = {
        "GIT_DIR": str(outside / "redirected.git"),
        "GIT_WORK_TREE": str(worktree),
        "GIT_OBJECT_DIRECTORY": str(outside / "redirected-objects"),
        "GIT_CONFIG_GLOBAL": str(global_config),
        "GIT_CONFIG_SYSTEM": str(system_config),
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "remote.injected.url",
        "GIT_CONFIG_VALUE_0": "https://example.invalid/private-injected.git",
        "GIT_CONFIG_PARAMETERS": "'remote.parameter.url=https://example.invalid/private-parameter.git'",
    }
    for key, value in hostile.items():
        monkeypatch.setenv(key, value)

    def outside_contents() -> dict[str, bytes | None]:
        return {path.relative_to(outside).as_posix(): path.read_bytes() if path.is_file() else None
                for path in outside.rglob("*")}

    before = outside_contents()
    result = exporter.export_snapshot(root, destination, initialize_git=True)
    assert result["empty_git_repository_initialized"] is True
    assert outside_contents() == before
    assert (destination / ".git").is_dir()
    assert (destination / ".git" / "HEAD").read_text().strip() == "ref: refs/heads/main"
    assert "remote" not in (destination / ".git" / "config").read_text()
    # Inspect the actual result independently of the hostile calling environment.
    clean_environment = {key: value for key, value in os.environ.items()
                         if not key.upper().startswith("GIT_")}
    clean_environment.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    actual = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=destination,
                            env=clean_environment, check=True, capture_output=True, text=True)
    assert Path(actual.stdout.strip()).resolve() == (destination / ".git").resolve()
    refs = subprocess.run(["git", "for-each-ref"], cwd=destination, env=clean_environment,
                          check=True, capture_output=True, text=True)
    assert refs.stdout.strip() == ""
    remotes = subprocess.run(["git", "remote"], cwd=destination, env=clean_environment,
                             check=True, capture_output=True, text=True)
    assert remotes.stdout.strip() == ""
