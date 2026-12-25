"""Presidio baseline eval."""
from __future__ import annotations
import os, sys
from typing import Any, Dict, List
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PRESIDIO_AVAILABLE = False
try:
    from presidio_analyzer import AnalyzerEngine  # type: ignore
    PRESIDIO_AVAILABLE = True
except Exception:
    AnalyzerEngine = None  # type: ignore


def run_presidio(text: str) -> List[Dict[str, Any]]:
    if not PRESIDIO_AVAILABLE:
        return []
    analyzer = AnalyzerEngine()
    results = analyzer.analyze(text=text, language="en")
    return [{"type": r.entity_type, "start": r.start, "end": r.end, "score": float(r.score)} for r in results]


def run_presidio_eval() -> Dict[str, Any] | None:
    if not PRESIDIO_AVAILABLE:
        return None
    from eval.run_eval import DUMMY_TEST_CASES, compute_metrics, fake_ground_truth
    total_p = total_r = total_f = 0.0
    n = 0
    for text, _ in DUMMY_TEST_CASES:
        gt = fake_ground_truth(text)
        pred = run_presidio(text)
        m = compute_metrics(pred, gt)
        total_p += m["precision"]; total_r += m["recall"]; total_f += m["f1"]; n += 1
    if n == 0:
        return None
    return {"precision": round(total_p/n,4), "recall": round(total_r/n,4), "f1": round(total_f/n,4), "support": n, "note": "Presidio baseline"}
