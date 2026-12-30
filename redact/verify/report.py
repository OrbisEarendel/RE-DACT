"""Content-free audit reports with optional HMAC-SHA256 authentication."""
from __future__ import annotations

import hashlib
import re
from collections import Counter

from redact.entity import Entity
from redact.policy import ALL_PII_TYPES, canonical
from redact.verify.sign import signing_key, sign_report


def input_hash(text: bytes) -> str:
    """Compute SHA-256 of the original bytes."""
    return hashlib.sha256(text).hexdigest()


def output_hash(text: bytes) -> str:
    """Compute SHA-256 of the final serialized bytes."""
    return hashlib.sha256(text).hexdigest()


def _digest(value: str | bytes | None) -> str:
    if isinstance(value, bytes):
        return hashlib.sha256(value).hexdigest()
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise ValueError("Expected document bytes or a SHA-256 hex digest")
    return value.lower()


def _counts(entities: list[Entity]) -> dict[str, int]:
    # Never copy arbitrary labels (such as column headers) into a public report.
    labels = (canonical(entity.type) for entity in entities)
    return dict(Counter(label if label in ALL_PII_TYPES else "OTHER" for label in labels))


def build_report(
    input_hash: str | bytes | None = None,
    output_hash: str | bytes | None = None,
    level: int | None = None,
    ents: list[Entity] | None = None,
    residual: int | None = None,
    previous_chain_hash: str | None = None,
    hmac_key: bytes | None = None,
    *,
    input_text: bytes | None = None,
    output_text: bytes | None = None,
    residual_ents: list[Entity] | None = None,
) -> dict:
    """Accept §5 digests or legacy byte arguments. A null count means unchecked.

    A signature authenticates the report contents, including any residuals. It
    says nothing about the accuracy of the detector or completeness of a scan.
    """
    if input_text is not None and input_hash is not None:
        raise ValueError("Specify only one input source")
    if output_text is not None and output_hash is not None:
        raise ValueError("Specify only one output source")
    if type(level) is not int or level not in (1, 2, 3, 4) or ents is None:
        raise ValueError("A valid privacy level and entity list are required")
    if residual is not None and (type(residual) is not int or residual < 0):
        raise ValueError("Residual count must be a nonnegative integer or None")

    report = {
        "input_hash": _digest(input_text if input_text is not None else input_hash),
        "output_hash": _digest(output_text if output_text is not None else output_hash),
        "level": level,
        "total_entities": len(ents),
        "entities_by_type": _counts(ents),
        "residual_risk": residual,
    }
    if residual_ents is not None:
        if residual != len(residual_ents):
            raise ValueError("Residual count and entity list disagree")
        report["residual_by_type"] = _counts(residual_ents)
    if previous_chain_hash is not None:
        report["previous_chain_hash"] = _digest(previous_chain_hash)

    key = signing_key(hmac_key)
    report["signature_status"] = "signed" if key else "unsigned"
    report["signed_hash"] = sign_report(report, key) if key else ""
    return report
