"""Local-only development, publication and installed entry point regressions."""
import asyncio
import json
from pathlib import Path
import runpy
import subprocess

import pytest

from crosscheck import cli, discovery, server

ROOT = Path(__file__).resolve().parents[1]
publication = runpy.run_path(str(ROOT / "scripts" / "check_publication.py"))


def test_development_tree_has_no_actions_workflows():
    publication["check_paths"](
        path.relative_to(ROOT).as_posix() for path in (ROOT / ".github").rglob("*") if path.is_file()
    )


def test_exact_outgoing_revision(repo):
    def commit_file(name):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("inert local fixture\n", encoding="utf-8")
        subprocess.run(["git", "add", "--", name], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=repo, check=True)
        return path

    commit_file(".github/ISSUE_TEMPLATE/bug.yml")
    good = publication["check_revision"](repo, "HEAD")
    fixture = commit_file(".github/workflows/example.yaml")
    fixture.unlink()
    with pytest.raises(ValueError, match="workflow"):
        publication["check_revision"](repo, "HEAD")
    assert publication["check_revision"](repo, "HEAD^") == good
    # A local replacement object is not transferred by a normal branch push.
    subprocess.run(["git", "replace", "HEAD", good], cwd=repo, check=True)
    with pytest.raises(ValueError, match="workflow"):
        publication["check_revision"](repo, "HEAD")


@pytest.mark.parametrize("settings", [b'{"enabled":true}', b"{}", b"invalid", None, b'{"enabled":false}'])
def test_publication_requires_disabled_actions(repo, monkeypatch, settings):
    name = publication["REPOSITORY"]
    subprocess.run(["git", "remote", "add", "origin", f"https://github.com/{name}.git"], cwd=repo, check=True)
    real = subprocess.check_output
    calls = []

    def local_only(command, **kwargs):
        if command[0] == "git":
            return real(command, **kwargs)
        calls.append(command)
        if settings is None:
            raise subprocess.CalledProcessError(1, command)
        return settings

    monkeypatch.setattr(subprocess, "check_output", local_only)
    if settings == b'{"enabled":false}':
        publication["check_destination"](repo)
    else:
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            publication["check_destination"](repo)
    assert calls == [["gh", "api", "--hostname", "github.com", "--method", "GET",
                      f"repos/{name}/actions/permissions"]]


def test_guard_checks_the_push_destination(repo):
    name = publication["REPOSITORY"]
    subprocess.run(["git", "remote", "add", "origin", f"https://github.com/{name}"], cwd=repo, check=True)
    subprocess.run(["git", "remote", "set-url", "--push", "origin", "https://example.invalid/other"],
                   cwd=repo, check=True)
    with pytest.raises(ValueError, match="push destination"):
        publication["check_destination"](repo)


def test_actions_refused_before_review_or_receipt(repo, monkeypatch, capsys):
    workflow = repo / ".github/workflows/consumer.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_bytes(b"consumer-owned fixture\n")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    def unexpected(*args, **kwargs):
        pytest.fail("runner reached discovery, a subprocess or worker dispatch")

    monkeypatch.setattr(discovery, "scan", unexpected)
    monkeypatch.setattr(subprocess, "Popen", unexpected)
    monkeypatch.setattr(server.anyio.to_thread, "run_sync", unexpected)
    for args in (["review", "--root", str(repo)], ["calibrate"],
                 ["verify", "--root", str(repo), "--outcome", "pass", "--command", "fake",
                  "--scenario", "fake", "--results", "fake", "--not-exercised", "example"]):
        assert cli.main(args) != 0
        assert "requires local execution" in json.loads(capsys.readouterr().err)["error"]
    with pytest.raises(RuntimeError, match="requires local execution"):
        asyncio.run(server.crosscheck_review_start(root=str(repo)))
    assert not (repo / ".crosscheck").exists()
    assert workflow.read_bytes() == b"consumer-owned fixture\n"


def test_public_snapshot_rejects_workflow_selection():
    export = runpy.run_path(str(ROOT / "scripts" / "prepare_public_export.py"))
    with pytest.raises(ValueError, match="workflows cannot be exported"):
        export["relative_path"](".github/workflows/restored.yml")
    assert export["relative_path"](".github/ISSUE_TEMPLATE/bug.yml").name == "bug.yml"


def test_standalone_qualification_refuses_actions(tmp_path, monkeypatch, capsys):
    from crosscheck import qualify
    target = tmp_path / "trial.sqlite3"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(SystemExit) as error:
        qualify.main(["--endpoint", "unused", "--model", "unused", "--role", "t0",
                      "--out", str(target), "--deployment", "fixture"])
    assert error.value.code != 0
    assert "requires local execution" in capsys.readouterr().err
    assert not target.exists()
