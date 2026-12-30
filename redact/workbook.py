"""XLSX subset for RE-DACT, using only in-memory streams.

Rebuild rather than copying arbitrary OOXML parts. Keep cell positions, values,
basic styles, merges, dimensions, hidden sheets and local reference formulas.
Discard comments, hyperlinks, cached formula results and document metadata.
Reject files containing payloads for which no verification path exists.
"""
from __future__ import annotations

from collections import Counter
from copy import copy
from datetime import date, datetime, time
from hashlib import sha256
from io import BytesIO
import re
from warnings import catch_warnings
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.drawing.spreadsheet_drawing import SpreadsheetDrawing
from openpyxl.formula.tokenizer import Token, Tokenizer
from openpyxl.worksheet._writer import WorksheetWriter
from openpyxl.writer.excel import ExcelWriter

from redact.datasets import Visit, header_type
from redact.gate import GateConfig
from redact.workbook_images import clean_png, picture_bytes, picture_manifest, rebuild_picture


class _MemoryWriter(ExcelWriter):
    """openpyxl's normal Workbook.save uses a temporary file per sheet."""

    def write_worksheet(self, ws):
        ws._drawing = SpreadsheetDrawing()
        ws._drawing.images = ws._images
        ws._drawing.charts = ws._charts
        with BytesIO() as buf:
            writer = WorksheetWriter(ws, out=buf)
            try:
                writer.write()
            finally:
                writer.close()
            self._archive.writestr(ws.path[1:], buf.getvalue())
            ws._rels = writer._rels
            self.manifest.append(ws)


_REFERENCE = re.compile(r"\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}", re.I)
_FUNCTIONS = {"SUM(", "AVERAGE(", "MIN(", "MAX(", "COUNT(", "COUNTA(", "ABS(", "ROUND("}


def _check_formula(formula: str):
    # No literal strings, arbitrary names, external refs, or cached results.
    for token in Tokenizer(formula).items:
        if token.type == Token.FUNC:
            if token.subtype == Token.CLOSE or token.value.upper() in _FUNCTIONS:
                continue
        elif token.type == Token.OPERAND:
            if token.subtype == Token.RANGE:
                refs = token.value.split(":")
                if len(refs) <= 2 and all(_REFERENCE.fullmatch(r) for r in refs):
                    continue
            if token.subtype == Token.NUMBER and re.fullmatch("[0-9]{1,2}", token.value):
                continue
        elif token.type in (Token.PAREN, Token.WSPACE, Token.SEP, Token.OP_PRE, Token.OP_IN, Token.OP_POST):
            continue
        raise ValueError("Unsupported spreadsheet formula")


def _copy_layout(sheet, target):
    target.sheet_state = sheet.sheet_state
    target.freeze_panes = sheet.freeze_panes
    for idx, row in sheet.row_dimensions.items():
        target.row_dimensions[idx].height = row.height
        target.row_dimensions[idx].hidden = row.hidden
    for name, column in sheet.column_dimensions.items():
        dim = target.column_dimensions[name]
        dim.width = column.width
        dim.min, dim.max = column.min, column.max
        dim.hidden = column.hidden
    for region in sheet.merged_cells.ranges:
        target.merge_cells(str(region))


def _display(value) -> str:
    if isinstance(value, datetime) and value.time() == time.min:
        return value.date().isoformat()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _sheet(sheet, idx, visit, target):
    # Iterating the public rows property materializes every empty cell in a
    # sparse sheet. Walk only populated coordinates, including hidden rows.
    cells = sorted(sheet._cells.items())
    first = next((row for (row, _), c in cells if c.value is not None), None)
    headers = {}
    if target is None:
        visit(sheet.title, "", f"sheet:{idx}:title")
    for (row, column), cell in cells:
        if isinstance(cell, MergedCell):
            continue
        value = cell.value
        if cell.data_type == "f":
            _check_formula(value)
        elif value is not None and not isinstance(value, bool):
            text = _display(value)
            if row == first and header_type(text):
                headers[column] = text
            elif text.strip():
                updated = visit(text, headers.get(column, ""), f"sheet:{idx}:{cell.coordinate}")
                if updated != text:
                    if not isinstance(updated, str) or len(updated) > 32767:
                        raise ValueError("Invalid spreadsheet replacement")
                    value = updated
        if target is None:
            continue
        out = target.cell(row, column)
        out.value = value
        if isinstance(value, str) and cell.data_type != "f":
            out.data_type = "s"  # Even strings starting with '=' are data.
        if cell.has_style:
            out.font = copy(cell.font)
            out.fill = copy(cell.fill)
            out.border = copy(cell.border)
            out.alignment = copy(cell.alignment)
            if not isinstance(value, str) and '"' not in cell.number_format:
                out.number_format = cell.number_format


def process_workbook(data: bytes, visit: Visit, writing: bool, *, visit_image=None) -> bytes:
    config = GateConfig.from_env()
    with ZipFile(BytesIO(data)) as archive:
        if sum(info.file_size for info in archive.infolist()) > config.max_uncompressed_bytes:
            raise ValueError("Workbook exceeds size limit")
        forbidden = ("xl/charts/", "xl/pivot", "xl/embeddings/",
                     "xl/richdata/", "xl/cellimages",
                     "xl/vba", "xl/externallinks/", "xl/activex/")
        names = set(archive.namelist())
        if len(names) != len(archive.infolist()) or any(name.lower().startswith(forbidden) for name in names):
            raise ValueError("Unsupported spreadsheet content")
        expected = picture_manifest(archive, names, config)
        if expected and visit_image is None:
            raise ValueError("Workbook pictures require the image redaction pipeline")
    # Loader warnings can include workbook-supplied part names. The inventory
    # comparison below detects any pictures it could not load.
    with catch_warnings(record=True):
        source = load_workbook(BytesIO(data), keep_links=False)
    actual = Counter(sha256(picture_bytes(image)).digest()
                     for sheet in source.worksheets for image in sheet._images)
    if actual != expected:
        raise ValueError("Could not safely read all workbook pictures")
    if len(source.worksheets) > config.max_units:
        raise ValueError("Too many sheets")
    if writing:
        book = Workbook()
        book.remove(book.active)
        book.epoch = source.epoch
    for index, sheet in enumerate(source.worksheets, 1):
        target = book.create_sheet(sheet.title) if writing else None
        _sheet(sheet, index, visit, target)
        for picture_id, image in enumerate(sheet._images, 1):
            if writing:
                replacement = visit_image(clean_png(picture_bytes(image)))
                target.add_image(rebuild_picture(image, replacement, picture_id))
            else:
                visit_image(picture_bytes(image))
        if writing:
            _copy_layout(sheet, target)
    if not writing:
        return data
    book.active = source.index(source.active)
    with BytesIO() as buf:
        with ZipFile(buf, "w", ZIP_DEFLATED) as archive:
            _MemoryWriter(book, archive).write_data()
        return buf.getvalue()
