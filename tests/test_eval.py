"""Synthetic examples for evaluation semantics and confidentiality."""
import json

import pytest

from eval.run_eval import compute_metrics, run_eval


def test_metrics_exact_relaxed_and_multiset():
    expected = [{"type": "PERSON", "start": 0, "end": 5}]
    predicted = [{"type": "person", "start": 0, "end": 1}]
    assert compute_metrics(predicted, expected)["f1"] == 0
    assert compute_metrics(predicted, expected, relaxed=True)["f1"] == 1
    assert compute_metrics(predicted * 2, expected, relaxed=True)["precision"] == 0.5
    assert compute_metrics(expected * 2, expected)["precision"] == 0.5
    assert compute_metrics(predicted, [])["precision"] == 0
    assert compute_metrics(predicted, [])["f1"] == 0
    assert compute_metrics([], expected)["f1"] == 0
    assert compute_metrics([], [])["f1"] == 1


def test_custom_dataset_metrics_are_aggregated_without_values(tmp_path):
    dataset = tmp_path / "example.json"
    dataset.write_text(json.dumps([
        {"text": "sample@example.test", "entities": [{"type": "EMAIL", "start": 0, "end": 19}]},
        {"text": "other@example.test", "entities": []},
    ]))
    result = run_eval(str(dataset), detector="rules")
    score = result["rules"]["strict"]
    assert score["precision"] == 0.5 and score["recall"] == 1
    assert score["support"] == 1 and score["f1"] == 0.6667
    assert "sample" not in json.dumps(result)
    assert "example.test" not in json.dumps(result)
    assert "presidio" not in result


@pytest.mark.parametrize("rows", [[], [{"text": "Test", "entities": [{"type": "EMAIL", "start": 0, "end": 6}]}]])
def test_empty_or_invalid_datasets_rejected(tmp_path, rows):
    dataset = tmp_path / "cases.json"
    dataset.write_text(json.dumps(rows))
    with pytest.raises(ValueError):
        run_eval(str(dataset), detector="rules")


def test_public_pdf_value_scoring(tmp_path, monkeypatch):
    import pymupdf
    from eval import run_eval as runner

    folder = tmp_path / "Data" / "fixture" / "pdf-deid-dataset-main"
    labels = folder / "Mapping" / "all_phi"
    images = folder / "PDF_Original" / "Easy"
    labels.mkdir(parents=True)
    images.mkdir(parents=True)
    (labels / "pdf_deid_gts_easy.json").write_text(json.dumps({"sample.pdf": ["sample@example.test"]}))
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Email: sample@example.test")
        pdf.save(images / "sample.pdf")
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    result = run_eval("pdf-easy", detector="rules", limit=1)
    assert result["documents"] == 1
    assert result["rules"]["value_matches"]["f1"] == 1
    assert "strict" not in result["rules"]


def test_repeated_documents_and_optional_baseline_use_identical_cases(monkeypatch):
    from eval import run_eval as runner
    seen = {"full": [], "presidio": []}

    def record(key):
        def predict(text):
            seen[key].append(text)
            return runner.find_regex(text)

        return predict

    monkeypatch.setattr(runner, "_gliner", lambda: record("full"))
    monkeypatch.setattr(runner, "_presidio", lambda: record("presidio"))
    result = run_eval(detector="both", presidio=True)
    examples = [runner._example(case)[0] for case in runner.EXAMPLES]
    for key, calls in seen.items():
        assert len(calls) == result["documents"] + 1
        assert calls[0] not in examples
        assert calls[1:] == examples
        assert result[key]["model_setup_seconds"] >= 0
        assert result[key]["warmup_seconds"] >= 0
        assert result["rules"]["strict"] == result[key]["strict"]
    breakdown = result["rules"]["strict_by_type"].values()
    assert sum(m["support"] for m in breakdown) == result["rules"]["strict"]["support"]
    assert sum(m["predicted"] for m in breakdown) == result["rules"]["strict"]["predicted"]
    assert result["rules"]["policy_coverage"]["L1"]["covered_gold_chars"] > 0
