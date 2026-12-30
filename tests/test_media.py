"""Synthetic image / PDF regression checks. No user documents or network."""
import cv2
import numpy as np
import pymupdf
import pytest

from redact.detect import visual
from redact.entity import Entity, Word
from redact.extract import pdf
from redact.gate import Engine, route
from redact.writers.pdf import redact_pdf


def _png(img):
    ok, encoded = cv2.imencode(".png", img)
    assert ok
    return encoded.tobytes()


def _qr():
    tile = cv2.QRCodeEncoder_create().encode("dummy")
    tile = cv2.resize(tile, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
    return cv2.copyMakeBorder(tile, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)


def test_visual_pair_and_blank():
    tile = _qr()
    assert not visual.detect_visual_pii(np.full_like(tile, 255))
    assert len(visual.detect_qrcodes(tile)) == 1
    hits = visual.detect_qrcodes(np.hstack([tile, tile]), page=3)
    assert len(hits) == 2
    assert all(hit.page == 3 and hit.text == "[QR]" for hit in hits)
    assert sorted(hit.x // tile.shape[1] for hit in hits) == [0, 1]


def test_synthetic_portrait():
    # A geometric sketch only. No photographic fixture.
    face = np.full((300, 300), 255, np.uint8)
    cv2.ellipse(face, (150, 150), (96, 118), 0, 0, 360, 245, -1)
    cv2.ellipse(face, (150, 150), (96, 118), 0, 0, 360, 80, 3)
    for x in [110, 190]:
        cv2.ellipse(face, (x, 120), (25, 12), 0, 0, 360, 255, -1)
        cv2.circle(face, (x, 120), 12, 20, -1)
        cv2.ellipse(face, (x, 104), (25, 9), 0, 180, 360, 40, 4)
    cv2.ellipse(face, (150, 158), (12, 12), 0, 0, 180, 50, 3)
    cv2.ellipse(face, (150, 185), (40, 18), 0, 0, 180, 30, 5)
    assert any(w.text == "[PHOTO]" for w in visual.detect_faces(face))


def test_scanned_pdf_with_native_number_uses_full_ocr(monkeypatch):
    with pymupdf.open() as doc:
        page = doc.new_page(width=180, height=120)
        page.insert_image(page.rect, stream=_png(np.full((120, 180), 220, np.uint8)))
        page.insert_text((15, 15), "1")
        data = doc.tobytes()
    plan = route(data, "sample.pdf")
    assert plan.routes[0].engine == Engine.OCR and not plan.routes[0].ocr_regions
    calls = []
    def stub_ocr(image, page, region=None):
        calls.append((page, region))
        return [Word("marker", 125, 125, 75, 50, 1, page)]
    monkeypatch.setattr(pdf, "ocr", stub_ocr)
    result = pdf.to_normalized(data, plan)
    assert calls == [(0, None)]
    assert "marker" in result.text
    word = next(w for _, _, w in result.spans if w.text == "marker")
    assert word.x <= 30 and word.y <= 30
    assert word.x + word.w >= 48 and word.y + word.h >= 42
    out = redact_pdf(data, [Entity("PERSON", *result.spans[-1][:2])], result)
    with pymupdf.open(stream=out, filetype="pdf") as check:
        assert check[0].get_pixmap().pixel(35, 35) == (0, 0, 0)


def test_pdf_strips_auxiliary_data_and_rotated_text():
    with pymupdf.open() as doc:
        page = doc.new_page(width=390, height=130)
        page.insert_text((20, 60), "Keep this synthetic description")
        page.insert_text((250, 60), "marker")
        page.add_text_annot((25, 25), "annotation")
        field = pymupdf.Widget()
        field.field_name = "fixture"
        field.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        field.rect = pymupdf.Rect(30, 80, 70, 100)
        field.field_value = "dummy"
        page.add_widget(field)
        page.set_rotation(90)
        doc.set_metadata({"author": "dummy"})
        doc.set_xml_metadata("<test>dummy</test>")
        doc.embfile_add("dummy", b"fixture")
        doc.set_toc([[1, "dummy", 1]])
        data = doc.tobytes()
    norm = pdf.to_normalized(data)
    start = norm.text.index("marker")
    out = redact_pdf(data, [Entity("PERSON", start, start + 6)], norm)
    with pymupdf.open(stream=out, filetype="pdf") as result:
        assert not result.metadata.get("author") and not result.get_xml_metadata()
        assert not result.get_toc() and not result.embfile_count()
        page = result[0]
        assert not list(page.annots()) and not list(page.widgets())
        assert "marker" not in page.get_text()
        assert "Keep" in page.get_text()


def test_image_reads_real_output_and_respects_visual_scope(monkeypatch):
    from redact import media
    raw = _png(_qr())
    scans = []
    def stub_ocr(img):
        scans.append(img.copy())
        return []
    monkeypatch.setattr(media, "ocr", stub_ocr)
    out, selected, residuals = media.process(raw, "png", 1, {"[QR]"}, True)
    assert [e.type for e in selected] == ["[QR]"] and not residuals
    assert len(scans) == 2 and not np.array_equal(*scans)
    assert out.startswith(b"\x89PNG")
    out, selected, residuals = media.process(raw, "png", 1, {"[PHOTO]"}, False)
    assert not selected
    assert [e.type for e in residuals] == ["[QR]"]


def test_image_fails_closed_if_png_encoding_fails(monkeypatch):
    from redact import media
    raw = _png(_qr())
    monkeypatch.setattr(media, "ocr", lambda img: [])
    monkeypatch.setattr(cv2, "imencode", lambda *args: (False, None))
    with pytest.raises(ValueError):
        media.process(raw, "png", 1, None, False)


def test_mp4_reopens_every_frame_and_drops_original_audio_and_metadata(monkeypatch):
    import subprocess
    from redact.writers import video
    from redact import media

    if not media.video_available():
        pytest.skip("FFmpeg with fd transport required")
    # Construct a 2-frame clip in memory with a QR code in each frame.
    frame = _qr()
    raw = subprocess.run([
        "ffmpeg", "-v", "error", "-f", "rawvideo", "-s", "260x260",
        "-pix_fmt", "gray", "-framerate", "2", "-i", "pipe:0",
        "-f", "lavfi", "-i", "anullsrc", "-shortest", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-metadata", "title=fixture", "-f", "mp4",
        "-movflags", "+frag_keyframe+empty_moov", "pipe:1",
    ], input=frame.tobytes() * 2, stdout=subprocess.PIPE, check=True).stdout
    assert b"fixture" in raw and b"soun" in raw
    # Remux to a non-fragmented clip with a declared frame count.
    with video._memory_file() as clip:
        subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-c", "copy",
                        "-f", "mp4", "fd:"], input=raw, stdout=clip, check=True)
        clip.seek(0)
        raw = clip.read()
    scans = []
    def stub_ocr(image):
        scans.append(image.shape)
        return []
    monkeypatch.setattr(media, "ocr", stub_ocr)
    out, selected, residuals = media.process(raw, "mp4", 1, None, False)
    assert len(selected) == 2 and not residuals and len(scans) == 4
    assert b"fixture" not in out and b"soun" not in out
    monkeypatch.setattr(video, "_MAX_FRAMES", 1)
    with pytest.raises(ValueError):
        media.process(raw, "mp4", 1, None, False)


def test_linear_barcode_geometry():
    # Synthetic striped EAN-like symbol surrounded by white space.
    bars = "0" * 10 + "101" + "0001101" * 6 + "01010" + "1110010" * 6 + "101" + "0" * 10
    img = np.full((140, len(bars) * 2), 255, np.uint8)
    img[30:-30] = np.repeat([0 if bit == "1" else 255 for bit in bars], 2)
    assert any(hit.text == "[BARCODE]" for hit in visual.detect_barcodes(img))
    assert not visual.detect_barcodes(np.full_like(img, 255))


def test_retry_selected_residual_and_check_last_output(monkeypatch):
    from redact import media

    seen = []
    def fixture_ocr(image):
        seen.append(image.copy())
        if len(seen) == 1:
            return [Word("marker", 10, 5, 60, 12, 0.93)]
        if len(seen) == 2:
            return [Word("marker", 10, 30, 60, 12, 0.93)]
        return []
    monkeypatch.setattr(media, "ocr", fixture_ocr)
    monkeypatch.setattr(media, "detect", lambda text, **kw: [Entity("PERSON", 0, 6)] if text else [])
    raw = _png(np.full((60, 100, 3), 255, np.uint8))
    output, selected, remaining = media.process(raw, "png", 1, None, False)
    result = cv2.imdecode(np.frombuffer(output, np.uint8), cv2.IMREAD_COLOR)
    assert np.array_equal(seen[-1], result)
    assert not result[10, 20].any() and not result[38, 20].any()
    assert len(selected) == 2 and not remaining


def test_separate_media_label_export(monkeypatch):
    from redact import media

    monkeypatch.setattr(media, "ocr", lambda image: [])
    raw = _png(_qr())
    annotated, _, _ = media.process(raw, "png", 1, None, True)
    masked, _, _ = media.process(raw, "png", 1, None, False)
    assert annotated != masked
    assert not visual.detect_qrcodes(annotated)


def test_real_models_process_image_and_pdf():
    from redact.pipeline import process

    canvas = np.full((200, 820, 3), 255, np.uint8)
    cv2.putText(canvas, "sample@example.com", (35, 100), cv2.FONT_HERSHEY_SIMPLEX,
                1.4, (0, 0, 0), 3, cv2.LINE_AA)
    image = process(_png(canvas), "fixture.png")
    assert image.report["entities_by_type"].get("EMAIL", 0) >= 1
    assert image.report["residual_risk"] is not None
    assert image.data.startswith(b"\x89PNG\r\n\x1a\n")

    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 50), "Contact: sample@example.com")
        pdf = process(doc.tobytes(), "fixture.pdf")
    with pymupdf.open(stream=pdf.data, filetype="pdf") as out:
        assert "sample@example.com" not in out[0].get_text()
    assert pdf.report["entities_by_type"].get("EMAIL", 0) >= 1
    assert pdf.report["residual_risk"] is not None
