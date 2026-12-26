"""Backward compatibility shim for root policy package.
Canonical location is redact.policy (AGENTS.md §5).
"""

from redact.policy.policy import (
    ALL_PII_TYPES,
    CHILD_TYPES,
    IGNORE_TYPES,
    LEVEL_TABLE,
    canonical,
    describe,
    select,
)

__all__ = [
    "ALL_PII_TYPES",
    "CHILD_TYPES",
    "IGNORE_TYPES",
    "LEVEL_TABLE",
    "canonical",
    "describe",
    "select",
]
