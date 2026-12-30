"""Session rule tests use synthetic literals."""
import pytest

from redact.entity import Entity
from redact.feedback import adjust, validate_rules


def test_custom_rules_are_literal_and_ephemeral():
    text = "Demo.* Demo2 Demo.* demo.*"
    rules = [{"value": "Demo.*", "type": "PERSON"}]
    assert adjust(text, [], rules) == [
        Entity("PERSON", 0, 6, source="custom"),
        Entity("PERSON", 13, 19, source="custom"),
    ]
    assert adjust(text, [], []) == []


def test_exact_match_reclassification():
    original = [Entity("organization", 0, 4, 0.75, "gliner")]
    result = adjust("Demo", original, [{"value": "Demo", "type": "CITY"}])
    assert result == [Entity("CITY", 0, 4, source="custom")]
    assert original[0].type == "organization"


def test_allowlist_requires_entire_hit():
    text = "Demo Example"
    hits = [Entity("PERSON", 0, len(text))]
    assert adjust(text, hits, [{"value": "Demo", "type": "IGNORE"}]) == hits
    assert adjust(text, hits, [{"value": text, "type": "IGNORE"}]) == []


def test_contained_correction_never_shrinks_wider_redaction():
    with pytest.raises(ValueError):
        adjust("Demo Example", [Entity("PERSON", 0, 12)], [{"value": "Demo", "type": "CITY"}])


def test_multiword_correction_replaces_fragmented_hits():
    result = adjust("Demo Example", [Entity("PERSON", 0, 4), Entity("PERSON", 5, 12)],
                    [{"value": "Demo Example", "type": "ORGANIZATION"}])
    assert result == [Entity("ORGANIZATION", 0, 12, source="custom")]


@pytest.mark.parametrize("rules", [
    None, [1], [{}], [{"value": "", "type": "PERSON"}],
    [{"value": "demo", "type": "TYPE"}], [{"value": "demo", "type": "[PHOTO]"}],
    [{"value": "demo", "type": []}], [{"value": "demo", "type": "IGNORE"}] * 101,
    [{"value": "demo", "type": "IGNORE"}, {"value": "demo", "type": "PERSON"}],
])
def test_invalid_rule_rejected_without_content(rules):
    with pytest.raises(ValueError) as exc:
        validate_rules(rules)
    assert "demo" not in str(exc.value)
