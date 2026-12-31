"""Map native PDF text and rendered OCR / visual detections into page coordinates."""
from __future__ import annotations

from math import ceil, floor
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from redact.entity import NormalizedDoc, Word
from redact.extract.ocr import ocr, pad_for_redaction, words_to_normalized
from redact.gate import Engine, GateConfig, InputTooLarge, RoutePlan, route
from redact.detect.visual import detect_visual_pii


def _extract_native_page_words(page: pymupdf.Page, page_index: int) -> list[Word]:
    """Extract words and bounding boxes directly from PDF text layer."""
    raw_words = page.get_text("words")  # (x0, y0, x1, y1, word_text, block_no, line_no, word_no)
    words: list[Word] = []
    for w in raw_words:
        x0, y0, x1, y1, w_text = w[:5]
        clean_text = w_text.strip()
        if not clean_text:
            continue
        x = int(round(min(x0, x1)))
        y = int(round(min(y0, y1)))
        width = max(1, int(round(abs(x1 - x0))))
        height = max(1, int(round(abs(y1 - y0))))
        words.append(
            Word(
                text=clean_text,
                x=x,
                y=y,
                w=width,
                h=height,
                conf=1.0,
                page=page_index,
            )
        )
    return words


def _page_words(page: pymupdf.Page, dpi: int, needs_ocr: bool) -> list[Word]:
    """Map raster coordinates into the same unrotated PDF space as get_text."""
    if ceil(page.rect.width * dpi / 72) * ceil(page.rect.height * dpi / 72) > GateConfig().max_pixels:
        raise InputTooLarge("PDF page exceeds the rendering limit.")
    pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False, annots=False)
    rgb = np.ndarray((pixmap.height, pixmap.width, 3), dtype=np.uint8,
                     buffer=pixmap.samples_mv, strides=(pixmap.stride, 3, 1))
    image = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    # A route with no regions means the whole page, even with a native text
    # layer. Scan the whole raster also for mixed pages so no image is clipped
    # at a region boundary, or lost after rotation.
    words = ocr(image, page=page.number) if needs_ocr else []
    pad_for_redaction(words)
    words.extend(detect_visual_pii(image, page=page.number))
    scale = pymupdf.Matrix(page.rect.width / pixmap.width, page.rect.height / pixmap.height)
    matrix = scale * page.derotation_matrix
    for word in words:
        rect = pymupdf.Rect(word.x, word.y, word.x + word.w, word.y + word.h) * matrix
        word.x, word.y = floor(rect.x0), floor(rect.y0)
        word.w = max(1, ceil(rect.x1) - word.x)
        word.h = max(1, ceil(rect.y1) - word.y)
    return words


def to_normalized(
    path_or_bytes: str | Path | bytes,
    plan: RoutePlan | None = None,
) -> NormalizedDoc:
    """Extract PDF pages into NormalizedDoc using router-directed native extraction and OCR."""
    if isinstance(path_or_bytes, (str, Path)):
        p = Path(path_or_bytes)
        if not p.exists():
            raise FileNotFoundError("PDF not found")
        data = p.read_bytes()
        filename = p.name
    elif isinstance(path_or_bytes, bytes):
        data = path_or_bytes
        filename = "document.pdf"
    else:
        raise TypeError(f"Unsupported input type for PDF extraction: {type(path_or_bytes)}")

    if plan is None:
        plan = route(data, filename=filename)

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        all_words: list[Word] = []
        routes = {r.unit: r for r in plan.routes if r.locator.startswith("page:")}
        for page in doc:
            route_info = routes[page.number]
            native = _extract_native_page_words(page, page.number)
            all_words.extend(native)
            # Include small embedded scans even when the page was classified
            # native, as image-only identifiers can fit in a small area.
            needs_ocr = (route_info.engine in (Engine.OCR, Engine.BOTH)
                         or bool(route_info.stats.get("images")))
            all_words.extend(_page_words(page, plan.ocr_dpi if needs_ocr else 150, needs_ocr))
        return words_to_normalized(all_words)
