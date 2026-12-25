import pytest
from eval.run_eval import run_eval
from eval.presidio_baseline import PRESIDIO_AVAILABLE, run_presidio_eval


def test_presidio_runs_on_dummy_data():
    if not PRESIDIO_AVAILABLE:
        pytest.skip("Presidio not installed")
    from eval.run_eval import DUMMY_TEST_CASES
    text = DUMMY_TEST_CASES[0][0]
    from eval.presidio_baseline import run_presidio
    res = run_presidio(text)
    assert isinstance(res, list)


def test_side_by_side_metrics():
    ev = run_eval()
    pb = ev["public_dataset"]["presidio_baseline"]
    if PRESIDIO_AVAILABLE:
        assert pb is not None
        assert all(k in pb for k in ("precision", "recall", "f1"))
    else:
        assert pb is None


def test_no_raw_pii_in_eval_output():
    from eval.run_eval import DUMMY_TEST_CASES
    ev = run_eval()
    out = str(ev)
    for text, _ in DUMMY_TEST_CASES:
        assert text not in out
