"""Check explicit arithmetic claims on source-grounded file findings."""
from __future__ import annotations

import operator
import re


_COMPARISONS = {
    "<": operator.lt, "<=": operator.le, ">": operator.gt,
    ">=": operator.ge, "==": operator.eq, "!=": operator.ne,
}
_ASSERTION = re.compile(
    r"(?:^|\(\s*|\x60)(-?[0-9]{1,6})\s*(<=|>=|==|!=|<|>)\s*(-?[0-9]{1,6})"
    r"`?\s+is\s+(true|false)\b", re.IGNORECASE,
)
_SOURCE_OPERATOR = re.compile(r"[=!<>]+")
_ELIGIBLE_HAZARDS = {"bounds-scale", "contracts"}


def annotate(items: list[dict], files: dict[str, list[str]]) -> None:
    """Attach a reproducible contradiction while preserving the original finding.

    A wrong subclaim can coexist with a real bug. Leave the severity, evidence,
    verdict and gate decision to the existing review and adjudication path.
    """
    if len(files) != 1:
        return
    filename, lines = next(iter(files.items()))
    for finding in items:
        line = finding.get("line")
        if (finding.get("hazard") not in _ELIGIBLE_HAZARDS
                or finding.get("file") != filename or not finding.get("evidence_ok")
                or type(line) is not int or not 1 <= line <= len(lines)):
            continue
        # The claimed operation must occur near the pinned evidence, in the
        # same file. This is an arithmetic check, not a source-language parser.
        nearby = "\n".join(lines[max(0, line - 9):line + 8])
        operators = set(_SOURCE_OPERATOR.findall(nearby))
        for left, relation, right, stated in _ASSERTION.findall(finding["problem"]):
            if relation not in operators:
                continue
            reported = stated.lower() == "true"
            actual = _COMPARISONS[relation](int(left), int(right))
            if actual != reported:
                finding["verification"] = {
                    "status": "contradicted",
                    "method": "literal-comparison",
                    "expression": f"{left} {relation} {right}",
                    "reported": reported,
                    "actual": actual,
                }
                break
