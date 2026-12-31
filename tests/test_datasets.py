"""Round trips with synthetic data only."""
from datetime import date
from io import BytesIO
import json
from zipfile import ZipFile

import openpyxl
from openpyxl.comments import Comment
from openpyxl.styles import Font
from openpyxl.worksheet import _writer
import pytest

from redact.datasets import header_type, rewrite, values
from redact.extract import to_normalized


def scrub(value, header):
    kind = header_type(header)
    if kind:
        return f"[{kind}]"
    return value.replace("9876543210", "[PHONE]")


@pytest.mark.parametrize("header, expected", [
    ("Full Name", "PERSON"), ("phoneNumber", "PHONE"), ("A/C No.", "BANK_ACCOUNT"),
    ("Date_of_Birth", "DATE_OF_BIRTH"), ("E-mail", "EMAIL"), ("Pin code", "PIN_CODE"),
    ("IP_ADDRESS", "IP_ADDRESS"), ("company name", "ORGANIZATION"), ("filename", None),
    ("name of product", None), ("telephone_book", None), ("", None),
])
def test_header_type(header, expected):
    assert header_type(header) == expected


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1252"])
def test_csv_quoting_headers_and_encoding(encoding):
    text = '"Full Name";phone;notes\r\n"Demo";9876543210;"café; ""one""\ntwo"\r\n\r\n'
    data = text.encode(encoding)
    out = rewrite(data, "csv", encoding, scrub)
    assert out == text.replace('Demo', '[PERSON]').replace('9876543210', '[PHONE]').encode(encoding)
    assert ("[PERSON]", "Full Name") in values(out, "csv", encoding)


def test_tsv_quoting_and_big_endian_bom():
    data = b'\xfe\xff' + "notes\tphone\ndemo\t0123".encode("utf-16-be")
    out = rewrite(data, "tsv", "utf-16", lambda value, header: "a\tb" if header == "phone" else value)
    assert out == b'\xfe\xff' + 'notes\tphone\ndemo\t"a\tb"'.encode("utf-16-be")


def test_headerless_csv_includes_first_row_and_ragged_rows():
    src = b"9876543210,ok\n,,9876543210\n"
    assert rewrite(src, "csv", "utf-8", scrub) == b"[PHONE],ok\n,,[PHONE]\n"


def test_changed_csv_values_are_quoted_and_escaped():
    src = b'name,email\nDemo,a@example.invalid\n'
    out = rewrite(src, "csv", "utf-8", lambda v, h: 'new,"value"' if h == "name" else v)
    assert out == b'name,email\n"new,""value""",a@example.invalid\n'


def test_json_preserves_structure_numeric_precision_and_whitespace():
    raw = b'{\r\n "nested": [{"phone":[9876543210, "demo"]}], "total": 3.123456789123456789, "f":false, "n":null\r\n}'
    out = rewrite(raw, "json", "utf-8", scrub)
    assert out == raw.replace(b'9876543210', b'"[PHONE]"').replace(b'"demo"', b'"[PHONE]"')
    assert json.loads(out)["nested"][0]["phone"] == ["[PHONE]"] * 2
    assert list(values(out, 'json', 'utf-8')).count(("[PHONE]", "phone")) == 2


def test_json_escaped_keys_and_changed_string_values():
    raw = b'{"na\\u006de":"demo","custom@example.test":"foo"}'
    out = rewrite(raw, "json", "utf-8", lambda s, h: 'new\n"value"' if h == 'name' else s)
    assert json.loads(out)["name"] == 'new\n"value"'
    assert ("custom@example.test", "") in values(out, "json", "utf-8")


@pytest.mark.parametrize("src, ext", [
    (b'{"demo":', 'json'), (b'{"a":NaN}', 'json'), (b'{"a":1,"a":2}', 'json'),
    (b'name,"demo', 'csv'), (b'\xff', 'csv'), (b'invalid', 'xlsx'), (b'unknown', 'docx'),
])
def test_invalid_input_fails_without_exposing_content(src, ext):
    with pytest.raises(ValueError) as exc:
        rewrite(src, ext, "utf-8", scrub)
    assert "demo" not in str(exc.value)


def workbook_bytes():
    book = openpyxl.Workbook()
    book.properties.creator = "synthetic-marker"
    sheet = book.active
    sheet.title = "Data"
    sheet.append(["Phone", "DOB", "Count", "Note"])
    sheet.append([9876543210, date(1990, 2, 3), 42, "sample"])
    sheet["C3"] = "=SUM(C2:C2)"
    sheet["D2"].comment = Comment("synthetic-marker", "test")
    sheet["D2"].hyperlink = "https://synthetic-marker.invalid"
    sheet["D2"].font = Font(bold=True)
    sheet.row_dimensions[2].height = 30
    sheet.column_dimensions["A"].width = 20
    sheet.freeze_panes = "A2"
    sheet.merge_cells("A4:C4")
    hidden = book.create_sheet("More")
    hidden.sheet_state = "hidden"
    hidden["A1"] = 9876543210
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


def test_xlsx_numeric_date_and_structure_round_trip_in_memory(monkeypatch):
    raw = workbook_bytes()
    monkeypatch.setattr(_writer, "create_temporary_file", lambda: pytest.fail("temporary worksheet"))
    out = rewrite(raw, "xlsx", "", scrub)
    book = openpyxl.load_workbook(BytesIO(out))
    assert book.sheetnames == ["Data", "More"]
    sheet = book.active
    assert sheet["A2"].value == "[PHONE]"
    assert sheet["B2"].value == "[DATE_OF_BIRTH]"
    assert sheet["C2"].value == 42
    assert sheet["C3"].value == "=SUM(C2:C2)"
    assert sheet["D2"].font.bold
    assert sheet["D2"].comment is None and sheet["D2"].hyperlink is None
    assert sheet.freeze_panes == "A2"
    assert "A4:C4" in sheet.merged_cells
    assert sheet.row_dimensions[2].height == 30 and sheet.column_dimensions["A"].width == 20
    assert book["More"].sheet_state == "hidden"
    assert book["More"]["A1"].value == "[PHONE]"
    assert ("[PHONE]", "Phone") in values(out, "xlsx", "")
    with ZipFile(BytesIO(out)) as archive:
        for entry in archive.namelist():
            assert b"synthetic-marker" not in archive.read(entry)
            assert b"9876543210" not in archive.read(entry)


def test_xlsx_changed_values_are_literal_strings():
    out = rewrite(workbook_bytes(), "xlsx", "", lambda v, h: "=B2" if h == "Phone" else v)
    cell = openpyxl.load_workbook(BytesIO(out)).active["A2"]
    assert cell.data_type == "s" and cell.value == "=B2"


def test_xlsx_rejects_formula_literals_and_media():
    book = openpyxl.Workbook()
    book.active["A1"] = '="synthetic-marker"'
    buf = BytesIO()
    book.save(buf)
    with pytest.raises(ValueError):
        rewrite(buf.getvalue(), "xlsx", "", scrub)
    buf = BytesIO(workbook_bytes())
    with ZipFile(buf, "a") as archive:
        archive.writestr("xl/media/image1.png", b"dummy")
    with pytest.raises(ValueError):
        rewrite(buf.getvalue(), "xlsx", "", scrub)


def test_xlsx_extract_includes_numeric_cells_and_locations():
    doc = to_normalized(workbook_bytes(), "demo.xlsx")
    matches = [ref for start, end, ref in doc.spans if doc.text[start:end] == "9876543210"]
    assert len(matches) == 2 and len(set(matches)) == 2


@pytest.mark.parametrize("ext, raw", [
    ("csv", b"name,city\nDemo,CityOne\nDemo,CityTwo\n"),
    ("tsv", b"name\tcity\nDemo\tCityOne\nDemo\tCityTwo\n"),
    ("json", b'[{"name":"Demo","city":"CityOne"},{"name":"Demo","city":"CityTwo"}]'),
])
def test_pipeline_l3_reuses_names_across_records(monkeypatch, ext, raw):
    from redact import pipeline
    from redact.detect.regex_rules import find
    monkeypatch.setattr(pipeline, "detect", find)
    out = pipeline.process(raw, "fixture." + ext, level=3)
    fields = values(out.data, ext, "utf-8")
    names = [v for v, h in fields if h == "name"]
    assert len(names) == 2 and names[0] == names[1] and "Demo" not in names
    assert len({v for v, h in fields if h == "city"}) == 2
    assert out.report["total_entities"] == 4


def test_table_verification_rescans_each_file_and_counts_repeated_hits(monkeypatch):
    from redact import pipeline
    from redact.detect.regex_rules import find

    scanned = []

    def detect(value):
        scanned.append(value)
        return find(value)

    monkeypatch.setattr(pipeline, "detect", detect)
    value = "sample@example.invalid"
    raw = f"{value}\n{value}\n{value}\n".encode()
    rules = [{"value": value, "type": "IGNORE"}]
    mapping = {}

    for name in ("first.csv", "second.csv"):
        result = pipeline.process(raw, name, rules=rules, mapping=mapping)
        assert result.data == raw
        assert result.report["residual_by_type"] == {"EMAIL": 3}
        assert result.report["residual_risk"] == 3

    assert scanned == [value] * 4  # One source scan and one output scan per file.


def test_table_verification_applies_header_fallback_per_cell(monkeypatch):
    from redact import pipeline

    scanned = []

    def detect(value):
        scanned.append(value)
        return []

    monkeypatch.setattr(pipeline, "detect", detect)
    raw = b"Name,City,Notes\nDemo,Demo,Demo\nDemo,Demo,Demo\n"
    result = pipeline.process(raw, "sample.csv", enabled_types=set())

    assert result.data == raw
    assert result.report["residual_by_type"] == {"PERSON": 2, "CITY": 2}
    assert result.report["residual_risk"] == 4
    assert scanned.count("Demo") == 4  # Three source headers and one output scan.


def test_workbook_serialization_failure_never_uses_tempfile(monkeypatch):
    raw = workbook_bytes()
    monkeypatch.setattr(_writer, "create_temporary_file", lambda: pytest.fail("temporary worksheet"))

    def fail(_self):
        raise RuntimeError("synthetic-marker")
    monkeypatch.setattr(_writer.WorksheetWriter, "write_top", fail)
    with pytest.raises(ValueError) as exc:
        rewrite(raw, "xlsx", "", scrub)
    assert "synthetic-marker" not in str(exc.value)


def test_workbook_date_is_a_calendar_day():
    assert ("1990-02-03", "DOB") in values(workbook_bytes(), "xlsx", "")
