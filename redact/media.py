"""In-memory image and PDF processing with a second pass over the output bytes.

Level and category controls select coverage. For these formats selected pixels
are always removed, optionally with labels, never replaced by synthetic text.
"""

from __future__ import annotations

import cv2
import numpy as np

from redact.detect import detect
from redact.detect.visual import _ensure_bgr_image, detect_visual_pii
from redact.entity import Entity, NormalizedDoc, Word
from redact.extract.ocr import ocr, pad_for_redaction, words_to_normalized
from redact.extract.pdf import to_normalized as pdf_document
from redact.policy.policy import select
from redact.writers.image import redact_image
from redact.writers.pdf import redact_pdf
from redact.writers.video import process_video, video_available

_VISUAL = {"[PHOTO]", "[QR]", "[BARCODE]"}


def _entities(doc: NormalizedDoc, threshold: float = 0.4) -> list[Entity]:
    # Preserve offsets but never send visual marker strings to the text model.
    visual = [Entity(ref.text, start, end, ref.conf, "visual")
              for start, end, ref in doc.spans
              if isinstance(ref, Word) and ref.text in _VISUAL]
    text = doc.text
    for marker in _VISUAL:
        text = text.replace(marker, " " * len(marker))
    return detect(text, threshold=threshold) + visual


def _image_document(image: np.ndarray, visual: bool = True) -> NormalizedDoc:
    words = ocr(image)
    pad_for_redaction(words)
    if visual:
        words.extend(detect_visual_pii(image))
    return words_to_normalized(words)


def scan_image(data: bytes) -> list[Entity]:
    """Re-extract text and visual detections from serialized image bytes."""
    return _entities(_image_document(_ensure_bgr_image(data)))


def _render(image: np.ndarray, doc: NormalizedDoc, selected: list[Entity], style: str) -> np.ndarray:
    # Visual spans are themselves selected Entities. Supplying the whole word
    # list to the low-level writer would also mask unchecked categories.
    return redact_image(image, [], selected, doc, style=style)


def _png(image: np.ndarray) -> bytes:
    success, encoded = cv2.imencode(".png", image)
    if not success or encoded is None or not encoded.size:
        raise ValueError("Image encoding failed")
    return encoded.tobytes()


def process(
    data: bytes, ext: str, level: int, enabled_types: set[str] | None, annotate: bool
) -> tuple[bytes, list[Entity], list[Entity]]:
    """Return output, operations performed and all residual hits, even out of scope."""
    if ext == "mp4":
        return process_video(data, level, enabled_types, annotate)
    if ext not in {"pdf", "png", "jpg", "jpeg", "bmp", "webp"}:
        raise ValueError("Unsupported media format")

    is_pdf = ext == "pdf"
    output = data
    doc = pdf_document(data) if is_pdf else _image_document(_ensure_bgr_image(data))
    hits = _entities(doc)
    operations = []
    # Retry once with opaque boxes when re-extraction finds additional hits
    # within the requested scope. Never hide other detections from the report.
    for attempt in range(2):
        selected = select(hits, level, enabled_types)
        if attempt and not selected:
            break
        operations.extend(selected)
        if is_pdf:
            output = redact_pdf(output, selected, doc, annotate=annotate and not attempt,
                                enabled_types=enabled_types)
            doc = pdf_document(output)
        else:
            style = "label" if annotate and not attempt else "box"
            output = _png(_render(_ensure_bgr_image(output), doc, selected, style))
            doc = _image_document(_ensure_bgr_image(output))
        hits = _entities(doc)
    return output, operations, hits
