"""Check an outgoing Crosscheck commit and its destination without publishing."""
import argparse
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys


REPOSITORY = "Methos801/crosscheck-public"


def check_paths(paths):
    for name in paths:
        path = PurePosixPath(name.casefold())
        if path.parts[:2] == (".github", "workflows") and path.suffix in {".yml", ".yaml"}:
            raise ValueError(f"GitHub Actions workflow in outgoing tree: {name}")


def git(root, *args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", str(root), *args])


def check_revision(root, revision):
    commit = git(root, "rev-parse", "--verify", "--end-of-options",
                 revision + "^{commit}").decode("ascii").strip()
    paths = git(root, "ls-tree", "--full-tree", "-r", "-z", "--name-only", commit)
    check_paths(paths.decode("utf-8", errors="surrogateescape").split("\0"))
    return commit


def check_destination(root):
    urls = git(root, "remote", "get-url", "--push", "--all", "origin").decode().splitlines()
    allowed = {prefix + REPOSITORY.casefold() for prefix in
               ("https://github.com/", "git@github.com:", "ssh://git@github.com/")}
    if len(urls) != 1 or urls[0].casefold().removesuffix(".git") not in allowed:
        raise ValueError(f"origin must have one push destination for github.com/{REPOSITORY}")
    settings = subprocess.check_output(
        ["gh", "api", "--hostname", "github.com", "--method", "GET",
         f"repos/{REPOSITORY}/actions/permissions"], timeout=30)
    if json.loads(settings).get("enabled") is not False:
        raise ValueError(f"GitHub Actions must be disabled on {REPOSITORY}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", help="outgoing commit or merge candidate")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        commit = check_revision(root, args.revision)
        check_destination(root)
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError) as exc:
        print(f"Publication paused: {exc}", file=sys.stderr)
        return 1
    print(f"Checked {commit} for {REPOSITORY}. Actions disabled.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
