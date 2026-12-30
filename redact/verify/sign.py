"""RE-DACT verify sign module.

HMAC-SHA256 signing for tamper-evident reports.
Conforms to AGENTS.md section 10:
  * Signed report: HMAC-SHA256 over the report JSON using REDACT_HMAC_KEY.
  * Optionally chain each report's hash to the previous one (tamper-evident log).
"""

from __future__ import annotations

import hmac
import hashlib
import json
import os
import re
from typing import Any, Dict


def signing_key(key: bytes | None) -> bytes:
    """Read the configured key only when one was not passed explicitly."""
    return os.environ.get("REDACT_HMAC_KEY", "").encode() if key is None else key


def verify_report(report: dict, key: bytes | None = None) -> bool:
    """Authenticate all fields except the signature itself."""
    key = signing_key(key)
    if not key or not isinstance(report, dict) or report.get("signature_status") != "signed":
        return False
    body = report.copy()
    signature = body.pop("signed_hash", None)
    if not isinstance(signature, str) or not re.fullmatch("[0-9a-f]{64}", signature):
        return False
    return hmac.compare_digest(signature, sign_report(body, key))


def sign_report(report_dict: dict, key: bytes) -> str:
    """Compute HMAC-SHA256 over a canonical report dict.

    The report dict is serialized with sorted keys and compact separators
    so the signature is deterministic and reproducible.

    Args:
        report_dict: Report dictionary to sign.
        key: HMAC key bytes (from REDACT_HMAC_KEY env var).

    Returns:
        str: Hex HMAC-SHA256 signature.
    """
    if not key:
        raise ValueError("Report signing requires a key")
    canonical = json.dumps(report_dict, sort_keys=True, separators=(",", ":"))
    return hmac.new(key, canonical.encode(), hashlib.sha256).hexdigest()


def chain_hash(previous: str, current: str) -> str:
    """Chain the current report hash to the previous one.

    Creates a tamper-evident link by hashing the concatenation of the
    previous hash and the current report's signed hash.

    Args:
        previous: Previous report's signed_hash.
        current: Current report's signed_hash.

    Returns:
        str: Chained hash value.
    """
    combined = previous + current
    return hashlib.sha256(combined.encode()).hexdigest()
