"""Embedded image redaction uses only synthetic inputs."""
import io
from zipfile import ZipFile

import cv2
import numpy as np
import openpyxl
from openpyxl.drawing.image import Image
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
from openpyxl.worksheet import _writer
from PIL import Image as PILImage
import pytest

from redact import media, pipeline
from redact.extract.ocr import ocr


EMAIL = "sample@example.com"


def _image_bytes(array, fmt="PNG"):
    buf = io.BytesIO()
    PILImage.fromarray(array).save(buf, format=fmt)
    return buf.getvalue()


def _fixture(fmt="PNG", *, transparent=False):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet["A1"], sheet["A2"], sheet["A3"] = 10, 20, "=SUM(A1:A2)"
    canvas = np.full((180, 820, 3), 255, np.uint8)
    cv2.putText(canvas, EMAIL, (35, 100), cv2.FONT_HERSHEY_SIMPLEX, 1.4,
                (0, 0, 0), 3, cv2.LINE_AA)
    if transparent:
        canvas = np.dstack((canvas, np.full(canvas.shape[:2], 100, np.uint8)))
    first = Image(io.BytesIO(_image_bytes(canvas, fmt)))
    first.anchor = TwoCellAnchor(editAs="oneCell", _from=AnchorMarker(col=2, row=3, colOff=300),
                                 to=AnchorMarker(col=7, row=8, rowOff=400))
    sheet.add_image(first)
    # Exercise small figures, including ones below the router's old icon threshold.
    unrelated = np.full((25, 31, 3), (15, 125, 220), np.uint8)
    hidden = book.create_sheet("Secondary")
    hidden.sheet_state = "hidden"
    hidden.add_image(Image(io.BytesIO(_image_bytes(unrelated))), "E9")
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue(), unrelated


def test_embedded_image_job_reopens_workbook_and_removes_text(monkeypatch):
    raw, unrelated = _fixture("JPEG")
    original = openpyxl.load_workbook(io.BytesIO(raw))
    assert EMAIL in "".join(w.text for w in ocr(original.active._images[0].ref.getvalue()))
    monkeypatch.setattr(_writer, "create_temporary_file", lambda: pytest.fail("worksheet temporary file"))
    result = pipeline.process(raw, "fixture.xlsx")
    out = openpyxl.load_workbook(io.BytesIO(result.data))
    assert out.active["A3"].value == "=SUM(A1:A2)"
    assert out["Secondary"].sheet_state == "hidden"
    assert [len(s._images) for s in out] == [1, 1]
    anchor = out.active._images[0].anchor
    assert (anchor._from, anchor.to, anchor.editAs) == (
        original.active._images[0].anchor._from, original.active._images[0].anchor.to, "oneCell")
    other = out["Secondary"]._images[0]
    assert other.anchor._from == original["Secondary"]._images[0].anchor._from
    assert other.anchor.ext == original["Secondary"]._images[0].anchor.ext
    assert np.array_equal(np.asarray(PILImage.open(other.ref)), unrelated)
    assert EMAIL not in "".join(w.text for w in ocr(out.active._images[0].ref.getvalue()))
    assert result.report["entities_by_type"]["EMAIL"] >= 1
    assert result.report["residual_by_type"].get("EMAIL", 0) == 0
    with ZipFile(io.BytesIO(result.data)) as zip_out:
        pictures = [name for name in zip_out.namelist() if name.startswith("xl/media/")]
        assert len(pictures) == 2 and all(name.endswith(".png") for name in pictures)
        assert original.active._images[0].ref.getvalue() not in [zip_out.read(name) for name in pictures]


def test_embedded_unsupported_image_fails_before_inference(monkeypatch):
    raw, _ = _fixture("GIF")
    monkeypatch.setattr(media, "process", lambda *a, **kw: pytest.fail("unsupported image reached media"))
    with pytest.raises(ValueError, match="Invalid or unsupported dataset"):
        pipeline.process(raw, "fixture.xlsx")


def test_embedded_image_verification_failure_releases_no_workbook(monkeypatch):
    raw, _ = _fixture()
    monkeypatch.setattr(pipeline, "detect", lambda text: [])
    monkeypatch.setattr(media, "process", lambda data, *a: (data, [], []))
    scanned = []
    def failure(data):
        scanned.append(data)
        raise RuntimeError("synthetic marker")
    monkeypatch.setattr(media, "scan_image", failure)
    with pytest.raises(ValueError, match="Invalid or unsupported dataset"):
        pipeline.process(raw, "fixture.xlsx")
    assert len(scanned) == 1


def test_embedded_in_scope_residual_releases_no_workbook(monkeypatch):
    from redact.entity import Entity

    raw, _ = _fixture()
    monkeypatch.setattr(pipeline, "detect", lambda text: [])
    monkeypatch.setattr(media, "process", lambda data, *a: (data, [], []))
    monkeypatch.setattr(media, "scan_image", lambda data: [Entity("EMAIL", 0, 3)])
    with pytest.raises(ValueError, match="Invalid or unsupported dataset"):
        pipeline.process(raw, "fixture.xlsx")
    result = pipeline.process(raw, "fixture.xlsx", enabled_types={"PHONE"})
    assert result.report["residual_by_type"] == {"EMAIL": 2}



def test_transparent_picture_is_rejected(monkeypatch):
    raw, _ = _fixture(transparent=True)
    monkeypatch.setattr(pipeline, "detect", lambda text: [])
    monkeypatch.setattr(media, "process", lambda *a, **kw: pytest.fail("unverified transparency"))
    with pytest.raises(ValueError, match="Invalid or unsupported dataset"):
        pipeline.process(raw, "fixture.xlsx")
