"""Optional offline Presidio baseline with a preinstalled English spaCy model."""
from __future__ import annotations

from importlib.util import find_spec
import os

PRESIDIO_AVAILABLE = (
    find_spec("presidio_analyzer") is not None and find_spec("en_core_web_lg") is not None
)


def create_predictor():
    if not PRESIDIO_AVAILABLE:
        raise RuntimeError("Install Presidio Analyzer and en_core_web_lg in the evaluation environment")
    os.environ.setdefault("TLDEXTRACT_PUBLIC_SUFFIX_LIST_URLS", "")

    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import SpacyNlpEngine

    engine = SpacyNlpEngine(models=[{"lang_code": "en", "model_name": "en_core_web_lg"}])
    analyzer = AnalyzerEngine(nlp_engine=engine, supported_languages=["en"])

    def predict(text):
        return [
            {"type": result.entity_type, "start": result.start, "end": result.end,
             "score": float(result.score)}
            for result in analyzer.analyze(text=text, language="en")
        ]

    return predict


def run_presidio(text):
    return create_predictor()(text) if PRESIDIO_AVAILABLE else []


def run_presidio_eval():
    if not PRESIDIO_AVAILABLE:
        return None
    from eval.run_eval import run_eval

    return run_eval(detector="rules", presidio=True)["presidio"]["strict"]
