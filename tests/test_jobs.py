"""Synthetic regressions for the real job runner, including format re-opening."""
import io
import json
import pytest
import openpyxl
import server
from redact.detect.regex_rules import find
from redact.gate import route, Format, UnsupportedFormat


@pytest.fixture
def submit(monkeypatch):
    from redact import pipeline
    monkeypatch.setattr(pipeline, 'detect', find)
    def run(files, **options):
        server.JOBS['demo'] = {}
        server.run_job('demo', files, options)
        return server.JOBS['demo']['files'], server.OUTPUT_FILES['demo']
    yield run
    server.discard('demo')


def test_gate():
    assert route(b"date\titem\n1\t2", "test.tsv").format == Format.CSV
    with pytest.raises(UnsupportedFormat):
        route(b"wrong format", "test.mp4")


def test_mixed_batch_and_duplicates(submit):
    files, outputs = submit([('first.pdf', b''), ('same.txt', b'one'), ('same.txt', b'two')])
    assert [f['status'] for f in files] == ['failed', 'done', 'done']
    assert list(outputs) == [1, 2]
    assert outputs[1].data == b'one' and outputs[2].data == b'two'
    assert 'same.txt' not in json.dumps(files)


@pytest.mark.parametrize("level", [3, 4])
def test_batch_reserves_later_originals_before_generating(submit, monkeypatch, level):
    from redact import datasets, pipeline
    from redact.transform import fakers
    from redact.verify import verify_report

    earlier = "first@example.com"
    later = "later@example.com"
    ignored = "keep@example.com"
    failed = "missing-model@example.com"
    safe = [f"alias-{i}@example.net" for i in range(3)]
    scanned = []
    draws = {}

    def detect(text):
        scanned.append(text)
        if text == failed:
            raise RuntimeError(f"Model failure on {failed}")
        return find(text)

    def generate(fake, kind):
        sampler = draws.setdefault(id(fake), iter([later, ignored, *safe]))
        return next(sampler)

    monkeypatch.setattr(pipeline, "detect", detect)
    monkeypatch.setattr(fakers, "generate", generate)
    monkeypatch.setenv("REDACT_HMAC_KEY", "synthetic-test-key")
    files, outputs = submit([
        ("sample.txt", earlier.encode()),
        ("malformed.json", b'{"field":'),
        ("broken.txt", failed.encode()),
        ("sample.csv", f"Email\n{earlier}\n{later}\n{ignored}\n".encode()),
    ], level=level, preview=True, rules=[{"value": ignored, "type": "IGNORE"}])

    assert [f["status"] for f in files] == ["done", "failed", "failed", "done"]
    assert list(outputs) == [0, 3]
    assert "previous_chain_hash" not in outputs[0].report
    assert outputs[3].report["previous_chain_hash"] == outputs[0].report["signed_hash"]
    assert all(verify_report(result.report) for result in outputs.values())
    assert failed not in json.dumps(files)
    assert scanned.count(earlier) == 1

    first = outputs[0].data.decode()
    repeated, other, retained = [value for value, _ in datasets.values(outputs[3].data, "csv", "utf-8")]
    assert first == safe[0]
    expected = (first, safe[1]) if level == 3 else (safe[1], safe[2])
    assert (repeated, other) == expected
    assert retained == ignored
    assert outputs[0].previews[3 if level == 3 else 2] == safe[0]


def test_numeric_workbook(submit):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(['Phone'])
    sheet.append([9876543210])
    buf = io.BytesIO()
    book.save(buf)
    files, outputs = submit([('test.xlsx',buf.getvalue())], level=4)
    result = openpyxl.load_workbook(io.BytesIO(outputs[0].data))
    assert str(result.active['A2'].value) != '9876543210'
    assert files[0]['verified'] == (outputs[0].report['residual_risk'] == 0)


def test_json_and_invalid_upload(submit):
    files, outputs = submit([('item.json', b'{"phone":9876543210}'), ('bad.json', b'{"x":'), ('bad.docx', b'text')])
    assert json.loads(outputs[0].data)['phone'] != 9876543210
    assert [f['status'] for f in files] == ['done','failed','failed']


def test_residual_warning_and_explicit_restriction(submit):
    files, outputs = submit([('test.txt', b'sample@example.com')], enabled_types=['PHONE'])
    assert not files[0]['verified']
    assert outputs[0].report['residual_risk'] == 1
    assert 'sample@example.com' not in json.dumps(outputs[0].report)


def test_preserve_encoding(submit):
    raw = b'\xfe\xff' + 'sample@example.com\r\n'.encode('utf-16-be')
    _, outputs = submit([('test.txt', raw)])
    assert outputs[0].data == b'\xfe\xff' + '[EMAIL]\r\n'.encode('utf-16-be')


def test_reject_invalid_level(submit):
    with pytest.raises(ValueError):
        submit([('demo.txt',b'sample')], level=7)


def test_expiry_and_no_outputs_on_error(submit, monkeypatch):
    files, outputs = submit([("test.pdf", b"bad")])
    assert not outputs and not files[0]["verified"]
    monkeypatch.setattr(server.time, "monotonic", lambda: float("inf"))
    server.expire()
    assert "demo" not in server.OUTPUT_FILES and "demo" not in server.JOBS


def test_invalid_rules(submit):
    with pytest.raises(ValueError):
        submit([("sample.txt", b"demo")], rules=[{"type": "UNKNOWN", "value": "demo"}])


@pytest.mark.parametrize("kind, enabled", [("CITY", ["EMAIL", "CITY"]), ("PERSON", ["EMAIL"])])
def test_inactive_correction_cannot_override_detected_identifier(submit, monkeypatch, kind, enabled):
    from redact import pipeline

    raw = b"sample@example.com"
    rules = [{"type": kind, "value": raw.decode()}]
    monkeypatch.setattr(pipeline, "detect", lambda text: pytest.fail("inactive correction reached inference"))
    with pytest.raises(ValueError, match="correction category enabled at the selected level"):
        submit([("sample.txt", raw)], level=1, enabled_types=enabled, rules=rules)
    with pytest.raises(ValueError, match="correction category enabled at the selected level"):
        pipeline.process(raw, "sample.txt", level=1, enabled_types=set(enabled), rules=rules)


def test_active_and_ignore_corrections_keep_their_intended_scope(submit, monkeypatch):
    from redact.transform import fakers

    address = "sample@example.com"
    raw = f"{address} / {address} / keep@example.com".encode()
    rules = [{"type": "CITY", "value": address}, {"type": "IGNORE", "value": "keep@example.com"}]
    monkeypatch.setattr(fakers, "generate", lambda fake, kind: "Synthetic Metro")
    files, outputs = submit([("sample.txt", raw)], level=3, preview=True,
                            enabled_types=["EMAIL", "CITY"], rules=rules)
    result = outputs[0]
    assert files[0]["status"] == "done"
    assert result.data == b"Synthetic Metro / Synthetic Metro / keep@example.com"
    assert result.previews[:2] == ["[EMAIL] / [EMAIL] / keep@example.com"] * 2
    assert result.report["entities_by_type"] == {"CITY": 2}
    assert result.report["residual_by_type"]["EMAIL"] == 1


def test_cli_roundtrip(tmp_path, monkeypatch):
    from app.cli import main
    from redact import pipeline
    monkeypatch.setattr(pipeline, "detect", find)
    source = tmp_path / "input.txt"
    source.write_bytes(b"sample@example.com")
    assert main([str(source), "--level", "1", "--out-dir", str(tmp_path)]) == 0
    assert (tmp_path / "document.txt").read_bytes() == b"[EMAIL]"
    assert json.loads((tmp_path / "report.json").read_text())["residual_risk"] == 0
    assert main([str(source), "--level", "1", "--out-dir", str(tmp_path)]) != 0


def test_cli_real_detector_removes_wrapped_address_and_account(tmp_path):
    from app.cli import main

    source = tmp_path / "synthetic-notice.txt"
    source.write_text(
        "Address: 77 Juniper Lane,\n  Cedar Falls\n"
        "Account No: 4012888888881881\nStatus: draft pending\n",
        encoding="utf-8",
    )
    out = tmp_path / "export"
    status = main([str(source), "--level", "3", "--types", "ADDRESS", "BANK_ACCOUNT", "--out-dir", str(out)])
    assert status in (0, 2)
    output = (out / "document.txt").read_text(encoding="utf-8")
    assert all(value not in output for value in ("77 Juniper Lane", "Cedar Falls", "4012888888881881"))
    assert output.startswith("Address: ") and "\nAccount No: " in output
    assert output.endswith("\nStatus: draft pending\n")
    report = json.loads((out / "report.json").read_text())
    assert report["entities_by_type"] == {"ADDRESS": 1, "BANK_ACCOUNT": 1}
