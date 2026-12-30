from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from redact.entity import Entity
from redact.detect import regex_types as T
from redact.transform.levels import apply
from redact.detect.checksum import gstin_valid, verhoeff_valid, luhn_valid


def test_l1_masks_person():
    text = "Name: Alan Lobo"
    assert apply(text, [Entity(T.PERSON, 6, 15)], 1) == "Name: [PERSON]"


def test_l1_masks_phone_retaining_last_four():
    text = "Phone: 9876543210"
    assert apply(text, [Entity(T.PHONE, 7, 17)], 1) == "Phone: XXXXXX3210"


def test_l2_generalizes_age():
    text = "Age: 34"
    assert apply(text, [Entity(T.AGE, 5, 7)], 2) == "Age: 30s"


def test_l2_generalizes_date():
    text = "DOB: 14/08/1992"
    assert apply(text, [Entity(T.DATE_OF_BIRTH, 5, 15)], 2) == "DOB: Aug 1992"


def test_l2_also_masks_direct_identifiers():
    text = "Alan Lobo is 34"
    ents = [Entity(T.PERSON, 0, 9), Entity(T.AGE, 13, 15)]
    assert apply(text, ents, 2) == "[PERSON] is 30s"


def test_l1_does_not_generalize_age():
    text = "Age: 34"
    assert apply(text, [Entity(T.AGE, 5, 7)], 1) == text


def test_invalid_level_rejected():
    with pytest.raises(ValueError):
        apply("text", [], 0)
    with pytest.raises(ValueError):
        apply("text", [], 5)


def test_l3_replaces_address_and_org():
    text = "Works at Infosys in Bengaluru"
    ents = [Entity(T.ORGANIZATION, 9, 16), Entity(T.CITY, 20, 29)]
    res = apply(text, ents, 3)
    assert re.fullmatch(r"Works at .+ in .+", res)
    assert all(part not in res for part in ("Infosys", "Bengaluru", "["))


def test_l4_synthetic():
    text = "Ramesh lives in Bengaluru"
    ents = [Entity(T.PERSON, 0, 6), Entity(T.CITY, 16, 25)]
    res = apply(text, ents, 4)
    assert re.fullmatch(r".+ lives in .+", res)
    assert all(part not in res for part in ("Ramesh", "Bengaluru", "["))


def test_invalid_offsets_rejected():
    with pytest.raises(ValueError):
        apply("text", [Entity(T.PERSON, 0, 99)], 1)


def test_overlaps_choose_higher_score():
    text = "Alan Lobo"
    ents = [Entity(T.PERSON, 0, 9, score=0.9),
            Entity(T.PERSON, 0, 4, score=0.5)]
    assert apply(text, ents, 1) == "[PERSON]"


def test_session_consistency_and_level_four_unlinking():
    session = {}
    text = "alias-A / alias-B / alias-A"
    spans = [Entity(T.PERSON, x, x + 7) for x in (0, 10, 20)]
    a, b, c = apply(text, spans, 3, session).split(" / ")
    assert a == c and a != b
    assert apply(text, spans, 3, session) == " / ".join((a, b, c))
    assert apply("ALIAS-A", [Entity("person", 0, 7)], 3, session) == a
    assert len(set(apply(text, spans, 4, session).split(" / "))) == 3
    assert "alias-A" not in repr(session)
    assert apply(text, spans, 3, {}) != " / ".join((a, b, c))


def test_reserved_originals_and_generated_values(monkeypatch):
    from redact.transform import is_generated, reserve_originals, fakers
    session = {}
    reserve_originals(session, ["old value", "alternate"])
    replacements = iter(["OLD VALUE", "Alternate", "unique-A", "unique-A", "unique-B"])
    monkeypatch.setattr(fakers, "generate", lambda *args: next(replacements))
    result = apply("one | two", [Entity(T.PERSON, 0, 3), Entity(T.PERSON, 6, 9)], 3, session)
    assert result == "unique-A | unique-B"
    assert is_generated(session, "unique-A")
    assert not is_generated(session, "alternate")
    assert not is_generated({}, "unique-A")


def test_exhausted_pool_masks_instead_of_leaking(monkeypatch):
    from redact.transform import fakers
    monkeypatch.setattr(fakers, "generate", lambda *args: "secret")
    assert apply("secret", [Entity(T.PERSON, 0, 6)], 4) == "[REDACTED]"


@pytest.mark.parametrize("kind", T.ALL_TYPES)
@pytest.mark.parametrize("level", [3, 4])
def test_synthesis_all_types(kind, level):
    fake = apply("sample", [Entity(kind, 0, 6)], level)
    assert fake and "sample" != fake and not fake.startswith("[")
    if kind in {T.AADHAAR, T.AADHAAR_VID}:
        assert len(fake) == (12 if kind == T.AADHAAR else 16)
        assert fake[0] in "23456789" and verhoeff_valid(fake)
    elif kind in {T.CARD_NUMBER, T.IMEI}:
        assert len(fake) == (16 if kind == T.CARD_NUMBER else 15)
        assert luhn_valid(fake)
    elif kind == T.GSTIN:
        assert gstin_valid(fake)
    elif kind == T.PAN:
        assert re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", fake)
    elif kind == T.EMAIL:
        assert fake.endswith("@example.invalid")
    elif kind == T.PHONE:
        assert re.fullmatch(r"[6-9]\d{9}", fake)


def test_normalize_numeric_pseudonyms():
    session = {}
    left = apply("98765 43210", [Entity(T.PHONE, 0, 11)], 3, session)
    right = apply("9876543210", [Entity(T.PHONE, 0, 10)], 3, session)
    assert left == right and left != "9876543210"


@pytest.mark.parametrize("label", ["[PHOTO]", "[QR]", "[BARCODE]"])
def test_visual_label_uses_fixed_mask(label):
    assert apply(label, [Entity(label, 0, len(label))], 4) == "[REDACTED]"


@pytest.mark.parametrize("kind, pattern", [
    (T.SOCIAL_HANDLE, r"@[A-Za-z0-9_]+"),
    (T.UPI_ID, r"[a-z0-9]+@upi"),
    (T.PASSPORT, r"[A-Z][1-9]\d{5}[1-9]"),
    (T.VOTER_ID, r"[A-Z]{3}\d{7}"),
    (T.IFSC, r"[A-Z]{4}0\d{6}"),
    (T.PIN_CODE, r"[1-9]\d{5}"),
])
def test_additional_format_checks(kind, pattern):
    assert re.fullmatch(pattern, apply("sample", [Entity(kind, 0, 6)], 4))
