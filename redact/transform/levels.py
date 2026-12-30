"""RE-DACT text transformer.

Consumes redact.entity.Entity spans and redact.detect.regex_types labels.
L1 masks direct identifiers. L2 additionally generalizes quasi-identifiers.
L3 uses consistent session pseudonyms. L4 samples independently per occurrence.
"""
from __future__ import annotations

import re
from datetime import datetime

from redact.entity import Entity
from redact.detect import regex_types as T
from redact.policy.policy import LEVEL_TABLE, canonical, select
from redact.detect.merge import merge
from .mapping import _session, reserve_originals


def _token(entity_type: str) -> str:
    return f"[{entity_type}]"


def _mask(entity_type: str, value: str) -> str:
    """Mask values, retaining only the final four digits for numeric IDs."""
    if entity_type in {T.PHONE, T.AADHAAR, T.AADHAAR_VID, T.BANK_ACCOUNT,
                       T.CARD_NUMBER, T.USN}:
        digits = re.sub(r"\D", "", value)
        if len(digits) > 4:
            return "X" * (len(digits) - 4) + digits[-4:]
    return _token(entity_type)


def _generalize(entity_type: str, value: str) -> str:
    if entity_type in {T.AGE, T.AGE_MINOR}:
        match = re.search(r"\d+", value)
        if match:
            age = int(match.group())
            if age < 18:
                return "Child"
            return f"{(age // 10) * 10}s"
        return "[AGE]"

    if entity_type in {T.DATE, T.DATE_OF_BIRTH}:
        formats = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
                   "%Y-%m-%d", "%d/%m/%y")
        for fmt in formats:
            try:
                return datetime.strptime(value.strip(), fmt).strftime("%b %Y")
            except ValueError:
                pass
        return "[DATE]"

    if entity_type == T.JOB_TITLE:
        lowered = value.casefold()
        if any(x in lowered for x in ("doctor", "surgeon", "physician")):
            return "Doctor"
        if any(x in lowered for x in ("engineer", "developer", "programmer")):
            return "Technical Professional"
        if any(x in lowered for x in ("manager", "director", "executive")):
            return "Management Professional"
        return "Professional"

    # Sensitive quasi-identifiers are generalized to a category token.
    return f"[GENERALIZED_{entity_type}]"


def apply(text: str, ents: list[Entity], level: int,
          mapping: dict | None = None) -> str:
    """Transform selected non-overlapping spans without moving pending offsets.

    Share a fresh mapping across each job, reserving all original values before
    transforming separate cells. L3 reuses aliases and L4 samples independently.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if level not in (1, 2, 3, 4):
        raise ValueError("level must be 1, 2, 3, or 4")
    for ent in ents:
        if not (isinstance(ent.start, int) and isinstance(ent.end, int)
                and 0 <= ent.start < ent.end <= len(text)):
            raise ValueError("Entity contains invalid text offsets")

    selected = merge(select(ents, level))
    if not selected:
        return text
    mapping = {} if mapping is None else mapping
    if level >= 3:
        reserve_originals(mapping, (text[e.start:e.end] for e in ents))

    # Slice only the original, so all offsets remain valid for multi-span input.
    pieces = []
    cursor = 0
    for ent in selected:
        pieces.append(text[cursor:ent.start])
        value = text[ent.start:ent.end]
        kind = canonical(ent.type)
        if kind in {"[PHOTO]", "[QR]", "[BARCODE]"}:
            replacement = "[REDACTED]"
        elif level >= 3:
            replacement = _session(mapping).replace(kind, value, level)
        elif LEVEL_TABLE[kind] == 1:
            replacement = _mask(kind, value)
        else:
            replacement = _generalize(kind, value)
        pieces.append(replacement)
        cursor = ent.end
    pieces.append(text[cursor:])
    return "".join(pieces)
