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
            if isinstance(ref, Word) and ref.text in ("[PHOTO]", "[QR]", "[BARCODE]"):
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
                page.add_redact_annot(
                    rect, fill=fill_color, cross_out=False,
                    text=label if annotate else None, fontsize=6, text_color=(1, 1, 1),
                )
            if not page.apply_redactions():
                raise ValueError("PDF redaction failed")
        return doc.tobytes(garbage=4, deflate=True, clean=True)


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
    from redact.extract.pdf import to_normalized
    from redact.detect import detect
    from redact.policy.policy import select

    if isinstance(pdf, (str, Path)):
        data = Path(pdf).read_bytes()
    else:
        data = pdf

    # 1. Extract to NormalizedDoc
    norm_doc = to_normalized(data)

    # 2. Detect all PII entities
    raw_ents = detect(norm_doc.text, threshold=threshold)

    # 3. Filter entities through policy
    selected_ents = select(raw_ents, level=level, enabled_types=enabled_types)

    # 4. Apply true redaction
    redacted_bytes = redact_pdf(data, selected_ents, norm_doc, enabled_types=enabled_types)

    return redacted_bytes, {
        "total_detected": len(raw_ents),
        "total_redacted": len(selected_ents),
        "before_preview": f"{len(raw_ents)} text detections",
        "after_preview": f"{len(selected_ents)} items expunged from PDF",
    }
