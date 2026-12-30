"""RE-DACT PDF Redaction Writer.

Conforms to AGENTS.md sections 4 & 5:
    PDF: PyMuPDF - True redaction (content physically removed, not covered).
    Repo layout: redact/writers/pdf.py

Rules:
  * In-memory only: does not write temporary files with raw PII to disk.
  * True redaction: uses PyMuPDF's page.apply_redactions() to expunge text & graphics.
  * Preserves original vector formatting, fonts, and layout outside redacted bounds.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import pymupdf

from redact.entity import Entity, NormalizedDoc, Word
from redact.transform import apply, reserve_originals

_VISUAL = {"[PHOTO]", "[QR]", "[BARCODE]"}


class OversizedPDFRedaction(ValueError):
    """A detected region would cover almost the entire page."""


def _find_words_for_entities(
    ents: Sequence[Entity],
    doc: NormalizedDoc,
) -> list[tuple[Word, str]]:
    """Match detected Entity char ranges against NormalizedDoc.spans to find corresponding Word boxes."""
    matched: list[tuple[Word, str]] = []
    for ent in ents:
        for span_start, span_end, ref in doc.spans:
            if not isinstance(ref, Word):
                continue
            if max(span_start, ent.start) < min(span_end, ent.end):
                matched.append((ref, ent.type.upper()))
    return matched


def redact_pdf(
    pdf: str | Path | bytes,
    ents: list[Entity],
    norm_doc: NormalizedDoc,
    fill_color: tuple[float, float, float] = (0, 0, 0),
    *,
    annotate: bool = False,
    enabled_types: set[str] | None = None,
) -> bytes:
    """Apply true redactions to a PDF document using PyMuPDF.

    Args:
        pdf: PDF path, bytes, or file-like object.
        ents: List of Entity objects to redact.
        norm_doc: The NormalizedDoc produced from the PDF containing Word spans.
        fill_color: RGB tuple (0.0 to 1.0) for the redaction box (default solid black).

    Returns:
        Redacted PDF binary bytes with sensitive content expunged.
    """
    if isinstance(pdf, (str, Path)):
        p = Path(pdf)
        if not p.exists():
            raise FileNotFoundError("PDF not found")
        data = p.read_bytes()
    elif isinstance(pdf, bytes):
        data = pdf
    else:
        raise TypeError(f"Unsupported PDF input type: {type(pdf)}")

    # Copy only pages, leaving behind the catalog, attachments, bookmarks,
    # links, annotations and form fields. Never update the source incrementally.
    with pymupdf.open(stream=data, filetype="pdf") as source, pymupdf.open() as doc:
        doc.insert_pdf(source, links=False, annots=False, widgets=False)
        doc.scrub(hidden_text=False)
        matches = _find_words_for_entities(ents, norm_doc)
        for _, _, ref in norm_doc.spans:
            if isinstance(ref, Word) and ref.text in _VISUAL:
                if enabled_types is None or ref.text in enabled_types:
                    matches.append((ref, ref.text.strip("[]")))

        targets: dict[int, dict[tuple[int, ...], str]] = {}
        for word, label in matches:
            if not 0 <= word.page < len(doc):
                raise ValueError("Invalid PDF page reference")
            targets.setdefault(word.page, {})[(word.x, word.y, word.w, word.h)] = label

        for page_index, boxes in targets.items():
            page = doc[page_index]
            bounds = page.rect * page.derotation_matrix
            for (x, y, width, height), label in boxes.items():
                rect = pymupdf.Rect(x - .5, y - .5, x + width + .5, y + height + .5) & bounds
                if rect.is_empty or not rect.is_valid:
                    raise ValueError("Invalid PDF redaction area")
                if rect.get_area() >= bounds.get_area() * .8:
                    raise OversizedPDFRedaction("PDF detection is too large to redact safely")
                page.add_redact_annot(
                    rect, fill=fill_color, cross_out=False,
                    text=label if annotate else None, fontsize=6, text_color=(1, 1, 1),
                )
            if not page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                                         graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED):
                raise ValueError("PDF redaction failed")
        return doc.tobytes(garbage=4, deflate=True, clean=True)


def insert_pdf_synthetic(pdf: bytes, scans: list[tuple[NormalizedDoc, list[Entity], list[Entity]]]) -> bytes:
    """Place synthetic text in single-line boxes after all original-content removal passes."""
    mapping = {}
    reserve_originals(mapping, (source.text[e.start:e.end] for source, hits, _ in scans for e in hits))
    font = pymupdf.Font("helv")
    placed: dict[int, list[pymupdf.Rect]] = {}
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        for source, _, selected in scans:
            for entity in selected:
                words = [word for word, _ in _find_words_for_entities([entity], source)]
                if not words or any(w.text in _VISUAL or w.page != words[0].page for w in words):
                    continue
                page = doc[words[0].page]
                bounds = page.rect * page.derotation_matrix
                boxes = sorted((pymupdf.Rect(w.x, w.y, w.x + w.w, w.y + w.h) for w in words),
                               key=lambda box: box.x0)
                height = min(box.height for box in boxes)
                if (max(box.y0 for box in boxes) >= min(box.y1 for box in boxes)
                        or any(right.x0 - left.x1 > height for left, right in zip(boxes, boxes[1:]))):
                    continue
                area = boxes[0] | boxes[-1]
                area &= bounds
                if area.is_empty or any(area.intersects(other) for other in placed.get(page.number, [])):
                    continue
                value = source.text[entity.start:entity.end]
                replacement = apply(value, [Entity(entity.type, 0, len(value))], 4, mapping)
                if (replacement in (value, "[REDACTED]") or not replacement.isprintable()
                        or any(not font.has_glyph(ord(char), fallback=False) for char in replacement)):
                    continue
                size = min(14, area.height / (font.ascender - font.descender),
                           area.width / font.text_length(replacement, fontsize=1))
                if size < 6:
                    continue
                page.insert_text((area.x0, area.y0 + font.ascender * size), replacement, fontsize=size)
                placed.setdefault(page.number, []).append(area)
        return doc.tobytes(garbage=4, deflate=True, clean=True) if placed else pdf


def redact_pdf_pipeline(
    pdf: str | Path | bytes,
    level: int = 1,
    enabled_types: set[str] | None = None,
    threshold: float = 0.4,
) -> tuple[bytes, dict]:
    """End-to-end PDF redaction: extraction -> detection -> policy filtering -> true redaction.

    Returns:
        tuple[bytes, dict]: (redacted_pdf_bytes, summary_dict)
    """
    from redact.media import process_pdf

    if isinstance(pdf, (str, Path)):
        data = Path(pdf).read_bytes()
    else:
        data = pdf

    redacted_bytes, selected, residuals, detected = process_pdf(data, level, enabled_types, False, threshold)

    return redacted_bytes, {
        "total_detected": detected,
        "total_redacted": len(selected),
        "before_preview": f"{detected} detections",
        "after_preview": f"{len(residuals)} residual detections",
    }
