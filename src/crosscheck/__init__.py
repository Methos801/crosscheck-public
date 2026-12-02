"""CrossCheck: resource-aware review and verification for coding agents."""

__version__ = "0.2.2.dev0"


def require_local_execution() -> None:
    """Reject explicit review work inside Actions, including self-hosted runners."""
    import os

    if os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true":
        raise RuntimeError("Crosscheck requires local execution outside GitHub Actions.")
