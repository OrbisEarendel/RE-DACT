"""Backward compatibility shim for policy.policy.
Canonical location is redact.policy.policy (AGENTS.md §5).
"""

from redact.policy.policy import *  # noqa: F401, F403
from redact.policy.policy import (
    ALL_PII_TYPES,
    CHILD_TYPES,
    IGNORE_TYPES,
    LEVEL_TABLE,
    canonical,
    describe,
    select,
)
