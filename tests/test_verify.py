"""Use only generated inputs. Never rely on machine-specific signing keys."""
import hashlib
import hmac
import importlib
import json
import secrets

import pytest

from redact.entity import Entity
from redact.verify import audit_log, build_report, has_residual_risk, verify_report


def test_standard_hmac_over_complete_report():
    key = secrets.token_bytes(32)
    digest = hashlib.sha256(b"fixture").hexdigest()
    report = build_report(
        input_hash=digest, output_hash=b"output", level=2,
        ents=[Entity("person", 0, 3), Entity("PERSON", 9, 10)],
        residual=1, residual_ents=[Entity("email", 5, 8)], hmac_key=key,
        previous_chain_hash=digest,
    )
    assert report["input_hash"] == digest
    assert report["output_hash"] == hashlib.sha256(b"output").hexdigest()
    assert report["entities_by_type"] == {"PERSON": 2}
    assert report["residual_by_type"] == {"EMAIL": 1}
    assert report["signature_status"] == "signed"
    assert verify_report(report, key)
    body = report.copy()
    signature = body.pop("signed_hash")
    payload = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    assert signature == hmac.digest(key, payload, "sha256").hex()
    assert not verify_report(report, secrets.token_bytes(32))
    for field in ("residual_risk", "output_hash", "level", "previous_chain_hash"):
        assert not verify_report({**report, field: None}, key)
    for value in (None, 123, "", "non-ascii🔥"):
        assert not verify_report({**report, "signed_hash": value}, key)


def test_environment_signing_and_legacy_byte_arguments(monkeypatch):
    monkeypatch.setenv("REDACT_HMAC_KEY", secrets.token_hex(32))
    first = audit_log(b"fixture", b"output", 2, [], 0)
    second = build_report(input_text=b"fixture", output_text=b"output", level=2, ents=[], residual=0)
    assert first == second
    assert verify_report(first)
    assert first["residual_risk"] == 0
    monkeypatch.delenv("REDACT_HMAC_KEY")
    assert not verify_report(first)
    info = audit_log(b"fixture", b"output", 2, [])
    assert info["signature_status"] == "unsigned"
    assert info["signed_hash"] == ""
    assert info["residual_risk"] is None
    assert not verify_report(info)


def test_report_avoids_arbitrary_values():
    marker = "fixture-only-unknown-type"
    report = build_report(b"a", b"b", 1, [Entity(marker, 0, 1)], 0)
    assert marker not in json.dumps(report)
    with pytest.raises(ValueError):
        build_report(marker, b"b", 1, [], 0)
    with pytest.raises(ValueError):
        build_report(b"a", b"b", 1, [], 0, previous_chain_hash=marker)
    with pytest.raises(ValueError):
        build_report(b"a", b"b", 1, [], 1, residual_ents=[])
    with pytest.raises(ValueError):
        build_report(b"a", b"b", 1, [], -1)


def test_single_residual_is_risk_and_detector_failure_propagates(monkeypatch):
    module = importlib.import_module("redact.verify.rescan")
    monkeypatch.setattr(module, "detect", lambda text, threshold: [])
    assert not has_residual_risk("sample")
    monkeypatch.setattr(module, "detect", lambda text, threshold: [Entity("EMAIL", 0, 1)])
    assert has_residual_risk("sample")

    def unavailable(text, threshold):
        raise RuntimeError("detector unavailable")

    monkeypatch.setattr(module, "detect", unavailable)
    with pytest.raises(RuntimeError):
        has_residual_risk("sample")
