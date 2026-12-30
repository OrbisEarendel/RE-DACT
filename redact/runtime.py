"""Runtime settings. The standalone setup script alone downloads models."""
import os
from pathlib import Path


def load_config(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.partition("=")
        name = name.strip()
        if sep and name in {
            "REDACT_HMAC_KEY", "REDACT_ALLOWED_EXT", "REDACT_MAX_FILE_MB",
            "REDACT_OFFLINE", "REDACT_LOG_LEVEL", "REDACT_JOB_TTL",
        }:
            os.environ.setdefault(name, value.strip().strip("'\u0022"))


load_config(Path(__file__).resolve().parents[1] / ".env")
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"


def _available(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def ocr_paths():
    base = Path(os.environ.get("PADDLE_PDX_CACHE_HOME", Path.home() / ".paddlex"))
    paths = tuple(base / "official_models" / f"PP-OCRv6_medium_{kind}" for kind in ("det", "rec"))
    for directory in paths:
        for filename in ("inference.yml", "inference.json", "inference.pdiparams"):
            if not _available(directory / filename):
                raise RuntimeError("OCR weights unavailable. Run scripts/download_models.py during setup.")
    return paths


def readiness():
    try:
        ocr_paths()
        ocr = True
    except RuntimeError:
        ocr = False
    from huggingface_hub import try_to_load_from_cache
    paths = [try_to_load_from_cache(repo, file) for repo, file in [
        ("urchade/gliner_multi_pii-v1", "pytorch_model.bin"),
        ("urchade/gliner_multi_pii-v1", "gliner_config.json"),
        ("microsoft/mdeberta-v3-base", "config.json"),
        ("microsoft/mdeberta-v3-base", "spm.model"),
        ("microsoft/mdeberta-v3-base", "tokenizer_config.json"),
    ]]
    ner = all(isinstance(path, str) and _available(Path(path)) for path in paths)
    return {"ocr": ocr, "ner": ner}


def restrict_network():
    """Block Python outbound sockets inside dedicated processing processes."""
    import sys

    def guard(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            raise RuntimeError("Network access is disabled during processing")

    sys.addaudithook(guard)
