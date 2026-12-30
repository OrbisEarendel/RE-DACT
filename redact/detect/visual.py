"""RE-DACT visual PII detector module (Faces, QR codes and barcodes).

Detects non-text visual personal identifiers using OpenCV:
  * Frontal face detection via built-in Haar Cascade.
  * QR Code detection via built-in cv2.QRCodeDetector.
  * Returns list[Word] tagged as '[PHOTO]' or '[QR]' or '[BARCODE]' so they seamlessly integrate with Word-level writers.
"""

from __future__ import annotations

from pathlib import Path
from threading import local

import cv2
import numpy as np
from PIL import Image

from redact.entity import Word


def _ensure_bgr_image(image: str | Path | bytes | Image.Image | np.ndarray) -> np.ndarray:
    if isinstance(image, (str, Path)):
        return _ensure_bgr_image(Path(image).read_bytes())
    if isinstance(image, bytes):
        arr = np.frombuffer(image, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("Failed to decode image from bytes.")
        return img
    if isinstance(image, Image.Image):
        rgb = np.array(image.convert("RGB"))
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    if isinstance(image, np.ndarray):
        if image.ndim == 2:
            return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        if image.ndim == 3 and image.shape[2] == 4:
            return cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
        return image
    raise TypeError(f"Unsupported image type: {type(image)}")


# OpenCV detectors retain mutable state. Keep them local to the worker.
_detectors = local()


def _get_face_cascade() -> cv2.CascadeClassifier:
    if not hasattr(_detectors, "face"):
        path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        _detectors.face = cv2.CascadeClassifier(path)
    return _detectors.face


def _get_qr_detector() -> cv2.QRCodeDetector:
    if not hasattr(_detectors, "qr"):
        _detectors.qr = cv2.QRCodeDetector()
    return _detectors.qr


def detect_faces(image: str | Path | bytes | Image.Image | np.ndarray, page: int = 0) -> list[Word]:
    """Detect faces/personal portraits using OpenCV built-in Haar cascade."""
    img = _ensure_bgr_image(image)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    face_cascade = _get_face_cascade()

    faces = face_cascade.detectMultiScale(
        gray,
        scaleFactor=1.1,
        minNeighbors=4,
        minSize=(25, 25),
    )

    face_words: list[Word] = []
    for (x, y, w, h) in faces:
        face_words.append(
            Word(
                text="[PHOTO]",
                x=int(x),
                y=int(y),
                w=int(w),
                h=int(h),
                conf=0.99,
                page=page,
            )
        )
    return face_words


def _code_boxes(img: np.ndarray, detector, label: str, page: int) -> list[Word]:
    # Detect geometry only. Never decode or retain the payload.
    if min(img.shape[:2]) < 21:
        return []
    found, polygons = detector.detectMulti(img)
    if not found:
        found, polygons = detector.detect(img)
    if not found:
        return []
    words = []
    for polygon in polygons:
        x, y, width, height = cv2.boundingRect(polygon)
        words.append(Word(label, x, y, width, height, 0.99, page))
    return words


def detect_qrcodes(image: str | Path | bytes | Image.Image | np.ndarray, page: int = 0) -> list[Word]:
    return _code_boxes(_ensure_bgr_image(image), _get_qr_detector(), "[QR]", page)


def detect_barcodes(image: str | Path | bytes | Image.Image | np.ndarray, page: int = 0) -> list[Word]:
    """Locate linear barcodes supported by the installed OpenCV detector."""
    if not hasattr(_detectors, "barcode"):
        _detectors.barcode = cv2.barcode_BarcodeDetector()
    return _code_boxes(_ensure_bgr_image(image), _detectors.barcode, "[BARCODE]", page)


def detect_visual_pii(image: str | Path | bytes | Image.Image | np.ndarray, page: int = 0) -> list[Word]:
    img = _ensure_bgr_image(image)
    return detect_faces(img, page) + detect_qrcodes(img, page) + detect_barcodes(img, page)
