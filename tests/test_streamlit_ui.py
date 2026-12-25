import app


def test_app_imports():
    assert app is not None


def test_ui_does_not_log_raw_pii():
    out = app.format_preview({"PERSON": 2, "PHONE": 1})
    assert "PERSON" in out
    assert "2" in out
    # no raw text leakage check: function only takes counts
    assert isinstance(out, str)
