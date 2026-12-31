"""Embedded image redaction uses only synthetic inputs."""
import io
from importlib import import_module
from types import SimpleNamespace
from xml.etree import ElementTree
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
from redact.detect.regex_rules import find as find_regex
from redact.extract.ocr import ocr


EMAIL = "sample@example.com"
_XDR = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
_DRAW = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _image_bytes(array, fmt="PNG"):
    buf = io.BytesIO()
    PILImage.fromarray(array).save(buf, format=fmt)
    return buf.getvalue()


def _fixture(fmt="PNG", *, transparent=False, same_sheet=False):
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
    (sheet if same_sheet else hidden).add_image(Image(io.BytesIO(_image_bytes(unrelated))), "E9")
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue(), unrelated


def _edit_first_picture(data, edit):
    buf = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as source, ZipFile(buf, "w") as output:
        for name in source.namelist():
            content = source.read(name)
            if name == "xl/drawings/drawing1.xml":
                drawing = ElementTree.fromstring(content)
                edit(drawing.find(f".//{_XDR}pic"))
                content = ElementTree.tostring(drawing)
            output.writestr(name, content)
    return buf.getvalue()


@pytest.mark.parametrize("parent, tag, attrs", [
    (f"{_XDR}blipFill", "srcRect", {"l": "12000"}),
    (f"{_XDR}blipFill/{_DRAW}stretch", "fillRect", {"b": "10000"}),
    (f"{_XDR}blipFill/{_DRAW}blip", "alphaModFix", {"amt": "50000"}),
    (f"{_XDR}spPr", "xfrm", {"rot": "5400000"}),
    (f"{_XDR}spPr", "xfrm", {"flipH": "1"}),
    (f"{_XDR}spPr", "prstGeom", {"prst": "ellipse"}),
    (f"{_XDR}spPr", "effectLst", {}),
    (f"{_XDR}nvPicPr/{_XDR}cNvPr", None, {"hidden": "1"}),
])
def test_picture_appearance_changes_are_rejected_before_inference(monkeypatch, parent, tag, attrs):
    def edit(pic):
        node = pic.find(parent)
        if tag is None:
            node.attrib.update(attrs)
            return
        existing = node.find(_DRAW + tag)
        if existing is not None:
            node.remove(existing)
        added = ElementTree.Element(_DRAW + tag, attrs)
        node.insert(0, added)
        if tag == "effectLst":
            shadow = ElementTree.SubElement(added, _DRAW + "outerShdw", blurRad="40000", dist="25000")
            ElementTree.SubElement(shadow, _DRAW + "srgbClr", val="000000")

    raw, _ = _fixture()
    raw = _edit_first_picture(raw, edit)
    monkeypatch.setattr(pipeline, "detect", lambda *args: pytest.fail("unsupported appearance reached detector"))
    monkeypatch.setattr(media, "process", lambda *args: pytest.fail("unsupported appearance reached OCR"))
    with pytest.raises(ValueError, match="Invalid or unsupported dataset"):
        pipeline.process(raw, "fixture.xlsx")


def test_noop_picture_defaults_and_numeric_geometry_survive_rebuild(monkeypatch):
    def edit(pic):
        fill = pic.find(_XDR + "blipFill")
        fill.insert(1, ElementTree.Element(_DRAW + "srcRect", {"l": "0", "r": "0"}))
        fill.find(f"{_DRAW}stretch/{_DRAW}fillRect").set("t", "0")
        dpi_extensions = ElementTree.SubElement(fill.find(_DRAW + "blip"), _DRAW + "extLst")
        dpi = ElementTree.SubElement(dpi_extensions, _DRAW + "ext", uri="{28A0092B-C50C-407E-A947-70E740481C1C}")
        ElementTree.SubElement(dpi, "{http://schemas.microsoft.com/office/drawing/2010/main}useLocalDpi", val="0")
        props = pic.find(_XDR + "spPr")
        transform = ElementTree.Element(_DRAW + "xfrm", {"rot": "0", "flipH": "false", "flipV": "0"})
        ElementTree.SubElement(transform, _DRAW + "off", {"x": "200000", "y": "300000"})
        ElementTree.SubElement(transform, _DRAW + "ext", {"cx": "1500000", "cy": "800000"})
        props.insert(0, transform)
        ElementTree.SubElement(props.find(_DRAW + "prstGeom"), _DRAW + "avLst")
        ElementTree.SubElement(ElementTree.SubElement(props, _DRAW + "ln"), _DRAW + "noFill")
        metadata = pic.find(f"{_XDR}nvPicPr/{_XDR}cNvPr")
        metadata.set("hidden", "false")
        metadata.set("name", "Synthetic source description")
        locks = pic.find(f"{_XDR}nvPicPr/{_XDR}cNvPicPr")
        ElementTree.SubElement(locks, _DRAW + "picLocks", noChangeAspect="1")

    raw, unrelated = _fixture(same_sheet=True)
    raw = _edit_first_picture(raw, edit)
    monkeypatch.setattr(pipeline, "detect", lambda text: [])
    monkeypatch.setattr(media, "process", lambda data, *args: (data, [], []))
    monkeypatch.setattr(media, "scan_image", lambda data: [])
    result = pipeline.process(raw, "fixture.xlsx")
    sheet = openpyxl.load_workbook(io.BytesIO(result.data)).active
    assert len(sheet._images) == 2
    first = next(image for image in sheet._images if isinstance(image.anchor, TwoCellAnchor))
    second = next(image for image in sheet._images if image is not first)
    assert sheet["A3"].value == "=SUM(A1:A2)"
    transform = first.anchor.pic.spPr.xfrm
    assert (transform.off.x, transform.off.y, transform.ext.cx, transform.ext.cy) == (200000, 300000, 1500000, 800000)
    assert first.anchor.pic.nvPicPr.cNvPr.name != "Synthetic source description"
    assert {image.anchor.pic.nvPicPr.cNvPr.id for image in sheet._images} == {1, 2}
    assert np.array_equal(np.asarray(PILImage.open(second.ref)), unrelated)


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
    monkeypatch.setattr(media, "detect", lambda text, threshold: find_regex(text))
    blank = {"rec_texts": [], "rec_boxes": []}
    recognized = {"rec_texts": [EMAIL], "rec_boxes": [[25, 65, 550, 115]]}
    incomplete = {"rec_texts": [EMAIL], "text_word": [[EMAIL]], "text_word_boxes": [[]]}
    predictions = iter([recognized, blank, blank, blank, incomplete, blank])
    scanned = []

    def predict(image, *, return_word_box):
        scanned.append(image.shape)
        return [SimpleNamespace(json={"res": next(predictions)})]

    monkeypatch.setattr(import_module("redact.extract.ocr"), "get_ocr_engine",
                        lambda: SimpleNamespace(predict=predict))
    with pytest.raises(ValueError, match="Invalid or unsupported dataset"):
        pipeline.process(raw, "fixture.xlsx")
    assert scanned == [(180, 820, 3)] * 2 + [(25, 31, 3)] * 2 + [(180, 820, 3)]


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
