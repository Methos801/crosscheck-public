"""Secret handling: redact by variable name AND by value shape.

Name-only redaction is not enough. A key stored in a variable called
``SOMETHING_API`` (no KEY/TOKEN in the name) leaks through name-based filters.
"""
from __future__ import annotations

import re

_SECRET_NAME = re.compile(
    r"(KEY|TOKEN|SECRET|PASS|PWD|AUTH|COOKIE|CRED|BEARER|SAS|SIGNATURE|_API$|^API_)",
    re.IGNORECASE,
)
_SECRET_PREFIX = re.compile(
    r"^(sk-|sk_|pk-|rk-|ghp_|gho_|ghs_|github_pat_|xox[abposr]-|AKIA|AIza|ya29\.|"
    r"eyJ|omlx-|lmstudio-|lm-|hf_|glpat-|nvapi-|gsk_|r8_|pplx-|tvly-)",
)


def looks_secret_name(name: str) -> bool:
    return bool(_SECRET_NAME.search(name or ""))


def looks_secret_value(value: str) -> bool:
    if not value:
        return False
    v = value.strip()
    if v.lower().startswith(("http://", "https://", "file://")):
        return False
    if any(sep in v for sep in ("\\", "/", " ", ";")) and not _SECRET_PREFIX.match(v):
        return False
    if _SECRET_PREFIX.match(v):
        return True
    if len(v) >= 24:
        classes = sum(
            bool(re.search(p, v)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[-_=+]")
        )
        if classes >= 3:
            return True
    return False


def is_secret(name: str, value: str) -> bool:
    return looks_secret_name(name) or looks_secret_value(value)


def mask(value: str) -> str:
    return f"<redacted len {len(value or '')}>"


def redact_text(text: str, secrets: list[str]) -> str:
    """Replace any literal secret values that appear in text."""
    for s in secrets:
        if s and len(s) >= 8:
            text = text.replace(s, mask(s))
    return text
