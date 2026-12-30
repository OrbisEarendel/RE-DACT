"""Offline entity benchmark. Only aggregate metrics are printed."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from itertools import islice
from pathlib import Path
import re
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from redact.detect import detect, find_regex
from redact.entity import Entity
from redact.policy import ALL_PII_TYPES, canonical, select

# Hand-labeled synthetic documents. Tags are removed while recording offsets.
EXAMPLES = [
    "Name: <PERSON>Rahul Sharma</> | Aadhaar: <AADHAAR>2345 6789 0123</> | Phone: <PHONE>9876543210</> | Email: <EMAIL>rahul@example.com</>",
    "PAN: <PAN>ABCDE1234F</> | DOB: <DATE_OF_BIRTH>14/08/1992</> | Age: <AGE>34</>",
    "Works at <ORGANIZATION>Infosys</> in <CITY>Bengaluru</> | UPI ID: <UPI_ID>rahul@oksbi</>",
    "Patient admitted with diagnosis <HEALTH_INFO>Hypertension</> | BP 140/90",
    "Bank Account: <BANK_ACCOUNT>50100123456789</> | IFSC: <IFSC>SBIN0001234</>",
    "Contact <EMAIL>sample@example.invalid</> or <EMAIL>backup@example.invalid</>.",
    "Version 10.20.30.40. Submit the draft by Friday.",
    "A colleague is waiting for my cousin.",
]

# Explicit type translations for the English Presidio baseline.
ALIASES = {
    "EMAIL_ADDRESS": "EMAIL", "PHONE_NUMBER": "PHONE", "DATE_TIME": "DATE",
    "CREDIT_CARD": "CARD_NUMBER", "IN_AADHAAR": "AADHAAR", "IN_PAN": "PAN",
    "IN_PASSPORT": "PASSPORT", "IN_VOTER": "VOTER_ID",
    "IN_VEHICLE_REGISTRATION": "VEHICLE_REG",
}


def _label(kind):
    kind = canonical(kind)
    return ALIASES.get(kind, kind)


def _example(marked):
    spans = []
    removed = 0

    def record(match):
        nonlocal removed
        start = match.start() - removed
        spans.append(Entity(match[1], start, start + len(match[2])))
        removed += len(match[0]) - len(match[2])
        return match[2]

    text = re.sub(r"<([A-Z_]+)>(.+?)</>", record, marked)
    return text, spans


def _external(path):
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Expected an array of annotated documents")
    for row in rows:
        text = row["text"]
        if not isinstance(text, str) or not isinstance(row["entities"], list):
            raise ValueError("Invalid evaluation case")
        entities = []
        for item in row["entities"]:
            start, end = item["start"], item["end"]
            kind = _label(item["type"])
            if (kind not in ALL_PII_TYPES or type(start) is not int or type(end) is not int
                    or not 0 <= start < end <= len(text)):
                raise ValueError("Invalid ground truth annotation")
            entities.append(Entity(kind, start, end))
        yield text, entities


def _public_pdfs(split):
    """Local PDF labels are repeated strings, without types or coordinates."""
    import pymupdf
    from redact.extract.pdf import to_normalized

    folder = next((ROOT / "Data").glob("*/pdf-deid-dataset-main"), None)
    if folder is None:
        raise ValueError("Place the optional PDF benchmark dataset under the ignored Data directory")
    labels = folder / "Mapping" / "all_phi" / f"pdf_deid_gts_{split}.json"
    files = {p.name: p for p in (folder / "PDF_Original").glob("*/*.pdf")}
    for name, gold in json.loads(labels.read_text(encoding="utf-8")).items():
        with pymupdf.open(files[name]) as pdf:
            pages = [page.get_text() for page in pdf]
        text = "\n".join(pages) if all(p.strip() for p in pages) else to_normalized(files[name]).text
        yield text, gold


def _metrics(tp, predicted, support):
    precision = tp / predicted if predicted else 1.0
    recall = tp / support if support else 1.0
    f1 = 2 * tp / (predicted + support) if predicted + support else 1.0
    return dict(precision=round(precision, 4), recall=round(recall, 4), f1=round(f1, 4),
                support=support, predicted=predicted, matched=tp)


def _span(entity):
    if isinstance(entity, dict):
        return _label(entity["type"]), entity["start"], entity["end"]
    return _label(entity.type), entity.start, entity.end


def compute_metrics(predicted, ground_truth, *, relaxed=False):
    """Match each annotated occurrence at most once. Strict requires the complete span."""
    preds = [_span(item) for item in predicted]
    gold = [_span(item) for item in ground_truth]
    if relaxed:
        remaining = sorted(gold, key=lambda item: item[2])
        for kind, start, end in sorted(preds, key=lambda item: item[2]):
            for i, (label, left, right) in enumerate(remaining):
                if label == kind and start < right and end > left:
                    remaining.pop(i)
                    break
        tp = len(gold) - len(remaining)
    else:
        tp = sum((Counter(preds) & Counter(gold)).values())
    return _metrics(tp, len(preds), len(gold))


def _presidio():
    from eval.presidio_baseline import create_predictor

    baseline = create_predictor()

    def predict(text):
        return [Entity(_label(r["type"]), r["start"], r["end"]) for r in baseline(text)]

    return predict


def _gliner():
    from redact.detect.gliner_ner import get_gliner_model

    get_gliner_model()
    return detect


def _coverage(text, predictions, gold, counts):
    """Character coverage proxy for the policy only. No assumptions about final output."""
    expected = bytearray(len(text))
    for span in gold:
        expected[span.start:span.end] = b"\x01" * (span.end - span.start)
    for level in range(1, 5):
        marked = bytearray(len(text))
        for span in select(predictions, level):
            marked[span.start:span.end] = b"\x01" * (span.end - span.start)
        detected = sum(marked[i] for i, sensitive in enumerate(expected) if sensitive)
        counts[f"L{level}"].update(gold_chars=sum(expected), covered_gold_chars=detected,
                                   other_chars=len(text) - sum(expected),
                                   covered_other_chars=sum(marked) - detected)


def _values(values):
    return Counter(" ".join(v.casefold().split()) for v in values)


def _evaluate(cases, predict, pdf):
    totals = {}
    by_type = {}
    levels = {f"L{n}": Counter() for n in range(1, 5)}
    start = perf_counter()
    for text, gold in cases:
        predictions = predict(text)
        if pdf:
            actual = _values(text[p.start:p.end] for p in predictions)
            matches = (actual & _values(gold)).total()
            totals.setdefault("value_matches", Counter()).update(
                matched=matches, predicted=len(predictions), support=len(gold))
        else:
            for key in ("strict", "relaxed"):
                metrics = compute_metrics(predictions, gold, relaxed=(key == "relaxed"))
                totals.setdefault(key, Counter()).update(metrics)
            actual = Counter(map(_span, predictions))
            expected = Counter(map(_span, gold))
            for field, counter in (("matched", actual & expected),
                                   ("predicted", actual), ("support", expected)):
                for (label, _, _), count in counter.items():
                    by_type.setdefault(label, Counter())[field] += count
            _coverage(text, predictions, gold, levels)
    elapsed = perf_counter() - start
    result = {key: _metrics(m["matched"], m["predicted"], m["support"]) for key, m in totals.items()}
    result["detection_and_scoring_seconds"] = round(elapsed, 4)
    if not pdf:
        result["strict_by_type"] = {
            label: _metrics(m["matched"], m["predicted"], m["support"])
            for label, m in sorted(by_type.items())
        }
        result["policy_coverage"] = levels
    return result


def _evaluate_model(cases, create_predictor, pdf):
    start = perf_counter()
    predict = create_predictor()
    initialized = perf_counter()
    predict("Synthetic warm-up. Email: warmup@example.invalid")
    warmed = perf_counter()
    result = _evaluate(cases, predict, pdf)
    result["model_setup_seconds"] = round(initialized - start, 4)
    result["warmup_seconds"] = round(warmed - initialized, 4)
    return result


def run_eval(dataset="dummy", *, detector="full", limit=None, presidio=False):
    if detector not in ("rules", "full", "both") or (limit is not None and limit < 1):
        raise ValueError("Invalid evaluation settings")
    pdf = dataset in ("pdf-easy", "pdf-medium", "pdf-hard")
    if pdf:
        source = _public_pdfs(dataset.split("-")[1])
    elif dataset == "dummy":
        source = map(_example, EXAMPLES)
    else:
        source = _external(Path(dataset))
    start = perf_counter()
    cases = list(islice(source, limit))
    load_seconds = perf_counter() - start
    if not cases:
        raise ValueError("No cases available")
    result = {"dataset": dataset if pdf or dataset == "dummy" else "external", "documents": len(cases)}
    result["read_and_extract_seconds"] = round(load_seconds, 4)
    if detector in ("rules", "both"):
        result["rules"] = _evaluate(cases, find_regex, pdf)
    if detector in ("full", "both"):
        result["full"] = _evaluate_model(cases, _gliner, pdf)
    if presidio:
        result["presidio"] = _evaluate_model(cases, _presidio, pdf)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default="dummy", help="dummy, pdf-easy, pdf-medium, pdf-hard, or a local JSON file")
    parser.add_argument("--detector", choices=("rules", "full", "both"), default="full")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--presidio", action="store_true", help="Also run locally installed Presidio + en_core_web_lg")
    args = parser.parse_args()
    from redact.runtime import restrict_network
    restrict_network()
    try:
        report = run_eval(**vars(args))
    except Exception as exc:
        sys.exit(f"Evaluation failed ({type(exc).__name__}). Check the dataset and local model dependencies.")
    print(json.dumps(report, indent=2))
