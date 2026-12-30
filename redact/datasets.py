"""In-memory dataset adapters. Extraction and verification walk the same cells.

Recognized first-row column labels supply context but never suppress a scan of
the rest of the first row. JSON keys and worksheet titles are immutable schema.
They are included in the verification pass so sensitive schema can block export.
A changed number or date becomes literal text. Unchanged cells keep their types.
"""
from __future__ import annotations

import csv
import json
import re
from collections.abc import Callable
from io import StringIO

from redact.detect.regex_types import ALL_TYPES
from redact.entity import NormalizedDoc

Visit = Callable[[str, str, str], str]
_HEADERS = {kind.lower().replace("_", ""): kind for kind in ALL_TYPES}
_ALIASES = {
    "PERSON": "name fullname firstname middlename lastname surname patientname studentname candidatename fathername mothername guardianname customername employeename",
    "STUDENT_ID": "rollno rollnumber studentrollno studentrollnumber enrollmentno enrolmentno registrationno hallticketno",
    "MEDICAL_RECORD_ID": "mrn uhid patientid patientno patientnumber medicalrecordnumber",
    "PHONE": "mobile mobilenumber mobileno telephone phonenumber phoneno contactnumber cellphone",
    "EMAIL": "emailaddress emailid",
    "AADHAAR": "aadhar aadhaarnumber aadharnumber aadhaarno aadharno",
    "PAN": "pancard pannumber panno",
    "DATE_OF_BIRTH": "dob birthdate birthday",
    "JOB_TITLE": "profession designation occupation jobrole",
    "ADDRESS": "streetaddress postaladdress homeaddress addressline1 addressline2",
    "CITY": "town district",
    "ORGANIZATION": "org organisation company companyname employer",
    "BANK_ACCOUNT": "accountnumber accountno bankaccountnumber bankaccountno acno",
    "IFSC": "ifsccode",
    "CARD_NUMBER": "cardno creditcard creditcardnumber debitcardnumber",
    "HEALTH_INFO": "diagnosis disease medicalcondition",
    "FINANCIAL_INFO": "salary income balance",
    "PIN_CODE": "postalcode zipcode",
    "PASSPORT": "passportnumber passportno",
}
for _kind, _labels in _ALIASES.items():
    _HEADERS.update(dict.fromkeys(_labels.split(), _kind))


def header_type(header: str) -> str | None:
    """Map only exact field names after normalizing case and common separators."""
    return _HEADERS.get(re.sub(r"[\s_.\-/]", "", header.casefold()))


def _delimiter(text: str) -> str:
    # Prefer recognized labels. A comma in a quoted address must not change
    # the dialect of a semicolon-separated file.
    first = next((line for line in StringIO(text, newline="") if line.strip()), "")
    for sep in ",;\t|":
        if sep in first:
            try:
                row = next(csv.reader([first], delimiter=sep, strict=True))
            except csv.Error:
                continue
            if len(row) > 1 and any(header_type(v) for v in row):
                return sep
    try:
        return csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _delimited(text: str, ext: str, visit: Visit) -> str:
    sep = "\t" if ext == "tsv" else _delimiter(text)
    stream = StringIO(text, newline="")
    out = StringIO(newline="")
    headers = None
    offset = 0
    for row_index, row in enumerate(csv.reader(stream, delimiter=sep, strict=True), 1):
        # The reader may consume several physical lines for a single record.
        end = stream.tell()
        fields = []
        for col, value in enumerate(row):
            quoted = text.startswith('"', offset)
            old = '"' + value.replace('"', '""') + '"' if quoted else value
            if not text.startswith(old, offset):
                raise ValueError("Unsupported quoting")
            offset += len(old)
            if col < len(row) - 1:
                offset += 1
            header = headers.get(col, "") if headers else ""
            if value.strip() and not (headers is None and header_type(value)):
                value = visit(value, header, f"row:{row_index}:column:{col + 1}")
            if quoted or any(ch in value for ch in (sep, '"', '\r', '\n')) or (not value and len(row) == 1):
                value = '"' + value.replace('"', '""') + '"'
            fields.append(value)
        if headers is None and row:
            headers = {i: h for i, h in enumerate(row) if header_type(h)}
        out.write(sep.join(fields))
        out.write(text[offset:end])
        offset = end
    return out.getvalue()


def _unique_keys(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Duplicate JSON key")
    return obj


def _invalid_number(_):
    raise ValueError("Non-finite JSON number")


# The standard parser validates the document first. Match only string and
# number tokens so every unchanged byte, including whitespace, survives.
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?')


def _json(text: str, visit: Visit, writing: bool) -> str:
    root = json.loads(text, parse_int=str, parse_float=str,
                      parse_constant=_invalid_number, object_pairs_hook=_unique_keys)
    tokens = _TOKEN.finditer(text)
    out = StringIO()
    offset = 0

    def walk(item, header: str = ""):
        nonlocal offset
        if isinstance(item, dict):
            for key, child in item.items():
                token = next(tokens)
                if not writing and key.strip() and not header_type(key):
                    visit(key, "", f"json:key:{token.start()}")
                walk(child, key)
        elif isinstance(item, list):
            for child in item:
                walk(child, header)
        elif isinstance(item, str):
            token = next(tokens)
            if item.strip():
                new = visit(item, header, f"json:value:{token.start()}")
                if new != item:
                    out.write(text[offset:token.start()])
                    out.write(json.dumps(new, ensure_ascii=True))
                    offset = token.end()
        # Nulls and booleans remain JSON literals.

    walk(root)
    out.write(text[offset:])
    return out.getvalue()


def _process(data: bytes, ext: str, encoding: str, visit: Visit, writing: bool, *, visit_image=None) -> bytes:
    try:
        if ext == "xlsx":
            from redact.workbook import process_workbook
            return process_workbook(data, visit, writing, visit_image=visit_image)
        if ext not in ("csv", "tsv", "json"):
            raise ValueError("Unsupported format")
        codec = encoding or "utf-8"
        text = data.decode(codec)
        if ext == "json":
            result = _json(text, visit, writing)
        else:
            result = _delimited(text, ext, visit)
        # Python's generic UTF codecs default to native endianness on write.
        if codec in ("utf-16", "utf-32"):
            width = 2 if codec == "utf-16" else 4
            order = "le" if data.startswith(b"\xff\xfe") else "be"
            return data[:width] + result.encode(f"{codec}-{order}")
        return result.encode(codec)
    except Exception:
        # Parser messages can contain input fragments and worksheet names.
        raise ValueError("Invalid or unsupported dataset, or transformation failed") from None


def rewrite(data: bytes, ext: str, encoding: str, transform: Callable[[str, str], str],
            *, visit_image=None) -> bytes:
    """Apply transform(value, header) to data cells. Do not modify schema keys."""
    return _process(data, ext, encoding, lambda value, header, ref: transform(value, header), True,
                    visit_image=visit_image)


def values(data: bytes, ext: str, encoding: str, *, visit_image=None) -> list[tuple[str, str]]:
    """Reparse final bytes for verification with the same header context."""
    fields = []

    def capture(value, header, ref):
        fields.append((value, header))
        return value

    _process(data, ext, encoding, capture, False, visit_image=visit_image)
    return fields


def to_normalized(data: bytes, ext: str, encoding: str) -> NormalizedDoc:
    """Join dataset fields with non-identifying row, cell or token references."""
    spans = []
    out = StringIO()

    def collect(value, header, ref):
        if spans:
            out.write("\n")
        start = out.tell()
        out.write(value)
        spans.append((start, out.tell(), ref))
        return value

    _process(data, ext, encoding, collect, False)
    return NormalizedDoc(out.getvalue(), spans)
