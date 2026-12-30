"""Session-only literal corrections.

The caller owns the rules. Never persist, log, or cache document text here.
An IGNORE correction matches the entire detected span, case sensitively.
"""
from __future__ import annotations

from redact.detect.regex_types import ALL_TYPES
from redact.entity import Entity


def validate_rules(rules: list[dict]) -> None:
    """Reject malformed or ambiguous rules without echoing supplied values."""
    if not isinstance(rules, list) or len(rules) > 100:
        raise ValueError("Invalid session rules")
    seen = {}
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"value", "type"}:
            raise ValueError("Expected a literal value and an entity type")
        value, label = rule["value"], rule["type"]
        if not isinstance(value, str) or not value.strip() or len(value) > 512:
            raise ValueError("Expected a nonempty literal of at most 512 characters")
        if label != "IGNORE" and label not in ALL_TYPES:
            raise ValueError("Unsupported correction type")
        if seen.setdefault(value, label) != label:
            raise ValueError("Conflicting session rules")


def adjust(text: str, ents: list[Entity], rules: list[dict]) -> list[Entity]:
    """Add or reclassify literal spans. Never silently shorten a detected span."""
    validate_rules(rules)
    labels = {rule["value"]: rule["type"] for rule in rules}
    hits = [e for e in ents if labels.get(text[e.start:e.end]) != "IGNORE"]
    custom = []
    for literal, label in labels.items():
        if label == "IGNORE":
            continue
        start = text.find(literal)
        while start >= 0:
            end = start + len(literal)
            custom.append(Entity(label, start, end, source="custom"))
            start = text.find(literal, end)

    # Existing detector results are disjoint. A correction can cover several
    # of them, but only if no part of the original would be left behind.
    ordered = sorted(hits + custom, key=lambda e: (e.start, -e.end, e.source != "custom"))
    accepted = []
    for item in ordered:
        if accepted and accepted[-1].end > item.start:
            parent = accepted[-1]
            if parent.source == "custom" and item.source != "custom" and item.end <= parent.end:
                continue
            raise ValueError("Correction must cover entire detected values without conflicts")
        accepted.append(item)
    return accepted
