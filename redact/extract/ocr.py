"""RE-DACT PaddleOCR extraction module.

Conforms to AGENTS.md section 5:
    def ocr(image) -> list[Word]: ...   # PaddleOCR inside, nothing else leaks out
    def to_normalized(path_or_bytes) -> NormalizedDoc: ...

Rules (AGENTS.md section 2 & 9):
  * Offline: no outbound network calls, models loaded from local cache.
  * In-memory only: no temporary files holding original data.
  * No raw PII in logs or error messages.
  * Returns word-level boxes (Word dataclass).
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np
from PIL import Image

from redact.entity import NormalizedDoc, Word

# Enforce offline mode for PaddleX / PaddleOCR
os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"

_OCR_ENGINE = None
_INVALID_PREDICTION = "Incomplete or invalid OCR prediction"


def get_ocr_engine(lang: str = "en"):
    """Lazy singleton for PaddleOCR engine to avoid re-initializing weights on every call."""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from redact.runtime import ocr_paths
        det, rec = ocr_paths()
        from paddleocr import PaddleOCR

        _OCR_ENGINE = PaddleOCR(
            text_detection_model_dir=str(det),
            text_recognition_model_dir=str(rec),
            cpu_threads=2,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
    return _OCR_ENGINE


def _to_numpy_image(image: str | Path | bytes | Image.Image | np.ndarray) -> np.ndarray:
    """Convert any supported image input into an in-memory BGR numpy array without writing to disk."""
    if isinstance(image, (str, Path)):
        img_path = str(image)
        if not os.path.exists(img_path):
            raise FileNotFoundError("Image file does not exist")
        img = cv2.imread(img_path)
        if img is None:
            raise ValueError("Failed to read image")
        return img

    if isinstance(image, bytes):
        arr = np.frombuffer(image, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("Failed to decode image from in-memory bytes.")
        return img

    if isinstance(image, Image.Image):
        rgb = np.array(image.convert("RGB"))
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    if isinstance(image, np.ndarray):
        if image.ndim == 2:  # Grayscale
            return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        if image.ndim == 3 and image.shape[2] == 4:  # RGBA
            return cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
        return image

    raise TypeError(f"Unsupported image input type: {type(image)}")


def _box_to_xywh(box: Sequence[Any]) -> tuple[int, int, int, int]:
    """Convert 4-point polygon [[x1,y1],[x2,y2],[x3,y3],[x4,y4]] or 4-value [x1,y1,x2,y2] to (x, y, w, h)."""
    try:
        points = np.asarray(box)
    except ValueError:
        raise ValueError(_INVALID_PREDICTION) from None
    if (points.shape not in {(4,), (4, 2)} or points.dtype.kind not in "iuf"
            or not np.isfinite(points).all()):
        raise ValueError(_INVALID_PREDICTION)
    points = points.reshape(-1, 2)
    left, top = points.min(axis=0)
    right, bottom = points.max(axis=0)
    if right <= left or bottom <= top:
        raise ValueError(_INVALID_PREDICTION)
    x, y = int(np.floor(left)), int(np.floor(top))
    return x, y, int(np.ceil(right)) - x, int(np.ceil(bottom)) - y


def _image_box(box: Sequence[Any], width: int, height: int) -> tuple[int, int, int, int]:
    x, y, w, h = _box_to_xywh(box)
    left, top = max(x, 0), max(y, 0)
    right, bottom = min(x + w, width), min(y + h, height)
    if right <= left or bottom <= top:
        raise ValueError(_INVALID_PREDICTION)
    return left, top, right, bottom


def _split_line_into_words(
    line_text: str,
    box: Sequence[Any],
    conf: float,
    page: int,
) -> list[Word]:
    """Fallback word-level splitter: horizontally partitions line box proportionally by character span."""
    line_text = line_text.strip()
    if not line_text:
        return []

    x, y, w, h = _box_to_xywh(box)
    raw_words = line_text.split()
    if len(raw_words) <= 1:
        return [Word(text=line_text, x=x, y=y, w=w, h=h, conf=conf, page=page)]

    words: list[Word] = []
    total_len = len(line_text)
    curr_idx = 0

    for word in raw_words:
        w_start = line_text.index(word, curr_idx)
        w_end = w_start + len(word)
        curr_idx = w_end

        left = w * w_start // total_len
        right = (w * w_end + total_len - 1) // total_len
        words.append(Word(text=word, x=x + left, y=y, w=right - left, h=h, conf=conf, page=page))

    return words


def _prediction(results) -> dict:
    # An ndarray input produces exactly one result, including for a blank image.
    if not isinstance(results, (list, tuple)) or len(results) != 1:
        raise ValueError(_INVALID_PREDICTION)
    data = getattr(results[0], "json", None)
    data = data() if callable(data) else data
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            raise ValueError(_INVALID_PREDICTION) from None
    res = data.get("res", data) if isinstance(data, dict) else None
    if (not isinstance(res, dict) or "rec_texts" not in res
            or not {"rec_boxes", "rec_polys", "text_word_boxes"}.intersection(res)):
        raise ValueError(_INVALID_PREDICTION)
    return res


def _native_words(text, tokens, boxes, conf, page, width, height) -> list[Word]:
    if len(tokens) != len(boxes) or "".join(text.split()) != "".join("".join(tokens).split()):
        return []

    words = []
    for token, box in zip(tokens, boxes):
        if token.strip():
            try:
                left, top, right, bottom = _image_box(box, width, height)
            except ValueError:
                return []
            words.append(Word(token.strip(), left, top, right - left, bottom - top, conf, page))
    return words


def ocr(
    image: str | Path | bytes | Image.Image | np.ndarray,
    page: int = 0,
    region: tuple[float, float, float, float] | None = None,
) -> list[Word]:
    """Run PaddleOCR on an image and return word-level bounding boxes.

    Signature contract: def ocr(image) -> list[Word]

    Args:
        image: Path, raw bytes, PIL Image, or numpy array.
        page: Page index (defaults to 0).
        region: Optional crop bounding box (x1, y1, x2, y2) to OCR a specific sub-region.

    Returns:
        list[Word]: Word objects containing text, bounding box (x, y, w, h), confidence and page.

    Raises:
        ValueError: OCR returned an incomplete prediction or recognized text without usable geometry.
    """
    img_np = _to_numpy_image(image)

    offset_x = 0
    offset_y = 0
    if region is not None:
        rx1, ry1, rx2, ry2 = map(int, region)
        h_img, w_img = img_np.shape[:2]
        rx1 = max(0, min(rx1, w_img))
        rx2 = max(0, min(rx2, w_img))
        ry1 = max(0, min(ry1, h_img))
        ry2 = max(0, min(ry2, h_img))
        if rx2 > rx1 and ry2 > ry1:
            img_np = img_np[ry1:ry2, rx1:rx2]
            offset_x = rx1
            offset_y = ry1

    engine = get_ocr_engine()
    res = _prediction(engine.predict(img_np, return_word_box=True))
    rec_texts = res["rec_texts"]
    rec_scores = res.get("rec_scores", [])
    rec_boxes = res.get("rec_boxes", [])
    rec_polys = res.get("rec_polys", [])
    text_word = res.get("text_word", [])
    text_word_boxes = res.get("text_word_boxes", [])
    fields = (rec_scores, rec_boxes, rec_polys, text_word, text_word_boxes)
    if (not isinstance(rec_texts, list) or not all(isinstance(t, str) for t in rec_texts)
            or any(not isinstance(field, list) or len(field) not in {0, len(rec_texts)}
                   for field in fields)):
        raise ValueError(_INVALID_PREDICTION)

    height, width = img_np.shape[:2]
    words: list[Word] = []
    for idx, text in enumerate(rec_texts):
        tokens = text_word[idx] if text_word else []
        boxes = text_word_boxes[idx] if text_word_boxes else []
        if (not isinstance(tokens, list) or not all(isinstance(t, str) for t in tokens)
                or not isinstance(boxes, list)):
            raise ValueError(_INVALID_PREDICTION)
        if not text.strip():
            if any(token.strip() for token in tokens):
                raise ValueError(_INVALID_PREDICTION)
            continue
        conf = rec_scores[idx] if rec_scores else 1.0
        if not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
            raise ValueError(_INVALID_PREDICTION)

        line_words = _native_words(text, tokens, boxes, conf, page, width, height)
        if not line_words:
            for geometry in (rec_boxes, rec_polys):
                if not geometry:
                    continue
                try:
                    line_box = _image_box(geometry[idx], width, height)
                except ValueError:
                    continue
                line_words = _split_line_into_words(text, line_box, conf, page)
                break
        if not line_words:
            raise ValueError(_INVALID_PREDICTION)
        for word in line_words:
            word.x += offset_x
            word.y += offset_y
        words.extend(line_words)
    return words


def pad_for_redaction(words: list[Word]) -> None:
    """Expand approximate OCR rectangles before rendering opaque masks.

    Character-based boxes can leave parts of wide glyphs visible on either
    side, particularly punctuation within phone numbers and email addresses.
    Keep this margin separate from native PDF geometry and source extraction.
    Both writers clip the resulting masks to the page/image.
    """
    for word in words:
        horizontal = max(2, round(word.h * .45))
        vertical = max(1, round(word.h * .10))
        word.x -= horizontal
        word.y -= vertical
        word.w += 2 * horizontal
        word.h += 2 * vertical


def words_to_normalized(words: list[Word]) -> NormalizedDoc:
    """Connect OCR words to NormalizedDoc position map (AGENTS.md section 5).

    Joins words into one full document string, tracking the (start, end)
    character offset of each Word in `spans`.
    Words on consecutive lines (or different pages) are separated by newlines;
    words within the same line are separated by spaces.
    """
    if not words:
        return NormalizedDoc(text="", spans=[])

    doc_text_parts: list[str] = []
    spans: list[tuple[int, int, Any]] = []
    curr_offset = 0

    prev_word: Word | None = None

    for word in words:
        if prev_word is not None:
            # Check if this word belongs to a new line or a new page
            is_new_page = word.page != prev_word.page
            line_height = max(prev_word.h, word.h, 10)
            is_new_line = is_new_page or (abs(word.y - prev_word.y) > line_height * 0.6) or (word.x < prev_word.x)

            sep = "\n" if is_new_line else " "
            doc_text_parts.append(sep)
            curr_offset += len(sep)

        start = curr_offset
        w_text = word.text
        end = start + len(w_text)

        doc_text_parts.append(w_text)
        curr_offset = end

        spans.append((start, end, word))
        prev_word = word

    full_text = "".join(doc_text_parts)
    return NormalizedDoc(text=full_text, spans=spans)


def to_normalized(path_or_bytes: str | Path | bytes | Image.Image | np.ndarray) -> NormalizedDoc:
    """Direct conversion of an image to NormalizedDoc via PaddleOCR."""
    words = ocr(path_or_bytes)
    return words_to_normalized(words)
