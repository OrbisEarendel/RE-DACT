import json

import pytest

from eval import presidio_baseline as baseline


def test_optional_baseline_without_dependencies(monkeypatch):
    monkeypatch.setattr(baseline, "PRESIDIO_AVAILABLE", False)
    assert baseline.run_presidio("synthetic sample") == []
    assert baseline.run_presidio_eval() is None
    with pytest.raises(RuntimeError, match="Install Presidio"):
        baseline.create_predictor()


def test_side_by_side_metrics_and_content_free_output(monkeypatch):
    def predictor(text):
        if "sample@example.invalid" in text:
            start = text.index("sample@example.invalid")
            return [{"type": "EMAIL_ADDRESS", "start": start, "end": start + 22, "score": 1.0}]
        return []

    monkeypatch.setattr(baseline, "PRESIDIO_AVAILABLE", True)
    monkeypatch.setattr(baseline, "create_predictor", lambda: predictor)
    metrics = baseline.run_presidio_eval()
    assert metrics["matched"] == 1
    assert all(key in metrics for key in ("precision", "recall", "f1"))
    assert "sample@example.invalid" not in json.dumps(metrics)
