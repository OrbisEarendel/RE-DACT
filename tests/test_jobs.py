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
