"""Inspect and select product records while keeping their source positions."""

import csv
import hashlib
import io
import re
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .io import REQUIRED_COLUMNS, InputValidationError, LoadedInput

ALIASES = {
    "provider": ("supplier", "vendor"),
    "title": ("product name", "product title"),
    "product_type": ("type", "product category"),
    "size": ("product size",),
    "thumbnail": ("thumbnail url", "preview url"),
    "designs": ("design", "design url", "design urls", "artwork"),
}


def _normalize(header):
    return re.sub(r"[\s_-]+", " ", header.casefold()).strip()


def _table(raw, filename, sheet):
    suffix = Path(filename).suffix.lower()
    try:
        if suffix == ".xlsx":
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            try:
                sheets = book.sheetnames
                sheet = book.active.title if sheet is None and book.active is not None else sheet
                if sheet not in sheets or not hasattr(book[sheet], "iter_rows"):
                    raise InputValidationError("Unknown or unsupported Excel worksheet.")
                indexed = enumerate(book[sheet].iter_rows(values_only=True))
                _, header = next(indexed, (0, ()))
                return "xlsx", sheets, sheet, header, _records(indexed, len(header))
            finally:
                book.close()
        if suffix != ".csv" or sheet is not None:
            raise InputValidationError("Expected CSV without a sheet, or XLSX.")
        text = raw.decode("utf-8-sig")
        delimiter = csv.Sniffer().sniff(text.splitlines()[0], delimiters=";,").delimiter
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        header = next(reader, [])
        records = _records(enumerate(reader, 1), len(header), exact=True)
        return ("csv_semicolon" if delimiter == ";" else "csv_comma"), [], None, header, records
    except (BadZipFile, InvalidFileException, ParseError, IndexError, KeyError, UnicodeError, csv.Error) as exc:
        raise InputValidationError("Cannot read the selected CSV/XLSX table.") from exc


def _records(indexed, width, *, exact=False):
    records = []
    for number, values in indexed:
        if not values or all(value in (None, "") for value in values):
            continue
        if (exact and len(values) != width) or any(value not in (None, "") for value in values[width:]):
            raise InputValidationError(f"Malformed data row {number}.")
        records.append((number, tuple("" if value is None else str(value) for value in values[:width])))
    return records


def _mapping(headers, overrides):
    names = {_normalize(header): header for header in headers if header}
    result = {}
    for key, aliases in ALIASES.items():
        recognized = [names[name] for name in aliases if name in names]
        result[key] = names.get(_normalize(key), recognized[0] if len(recognized) == 1 else None)
    if overrides is not None:
        if not isinstance(overrides, dict) or not overrides.keys() <= result.keys():
            raise InputValidationError("Unknown canonical mapping field.")
        if any(value is not None and (type(value) is not str or not value or value not in headers)
               for value in overrides.values()):
            raise InputValidationError("Mapping values must be exact header names or null.")
        result.update(overrides)
    return result


def inspect_table(raw, filename, *, sheet=None):
    if sheet is not None and (type(sheet) is not str or not sheet):
        raise InputValidationError("Invalid worksheet name.")
    fmt, sheets, sheet, raw_header, records = _table(raw, filename, sheet)
    headers = ["" if value is None else str(value).strip() for value in raw_header]
    normalized = [_normalize(header) for header in headers if header]
    if not normalized or len(set(normalized)) != len(normalized):
        raise InputValidationError("Missing header row or duplicate column headers.")
    if any(any(values[i] for i, header in enumerate(headers[:len(values)]) if not header) for _, values in records):
        raise InputValidationError("Data found in an unnamed column.")
    return {"format": fmt, "worksheets": sheets, "sheet": sheet, "headers": [h for h in headers if h],
            "mapping": _mapping(headers, None), "last_data_row": records[-1][0] if records else 0,
            "nonblank_rows": len(records)}, headers, records


def select_products(path, selection):
    if not isinstance(selection, dict) or not selection.keys() <= {"sheet", "mapping", "start_row", "end_row"}:
        raise InputValidationError("Invalid input selection.")
    raw = path.read_bytes()
    table, headers, records = inspect_table(raw, path.name, sheet=selection.get("sheet"))
    mapping = _mapping(headers, selection.get("mapping"))
    mapped = [h for h in mapping.values() if h is not None]
    if (any(mapping[key] is None for key in ("provider", "title", "product_type", "size"))
            or not (mapping["designs"] or mapping["thumbnail"]) or len(set(mapped)) != len(mapped)):
        raise InputValidationError("Map each required field to a distinct column, including Design or Thumbnail.")
    start = selection.get("start_row", 1)
    end = selection.get("end_row", table["last_data_row"])
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= table["last_data_row"]:
        raise InputValidationError("Data row range must be one-based, inclusive and within the source table.")
    indexes = {key: headers.index(name) for key, name in mapping.items() if name is not None}
    rows, numbers = [], []
    for number, values in records:
        if start <= number <= end:
            rows.append({key: values[indexes[key]] if key in indexes and indexes[key] < len(values) else ""
                         for key in REQUIRED_COLUMNS})
            numbers.append(number)
    if not rows:
        raise InputValidationError("The selected range contains no data records.")
    source_hash = hashlib.sha256(raw).hexdigest()
    scope = {"version": 1, "source_sha256": source_hash, "sheet": table["sheet"], "mapping": mapping,
             "start_row": start, "end_row": end, "source_data_rows": numbers}
    return LoadedInput(path, source_hash, table["format"], rows, scope)


def validate_selection(selection, total):
    """Validate versioned source metadata before it becomes a C05 input fingerprint."""
    keys = {"version", "source_sha256", "sheet", "mapping", "start_row", "end_row", "source_data_rows"}
    if (not isinstance(selection, dict) or selection.keys() != keys
            or type(selection["version"]) is not int or selection["version"] != 1
            or type(selection["source_sha256"]) is not str or not re.fullmatch(r"[0-9a-f]{64}", selection["source_sha256"])
            or (selection["sheet"] is not None and (type(selection["sheet"]) is not str or not selection["sheet"]))
            or type(selection["start_row"]) is not int or type(selection["end_row"]) is not int
            or not 1 <= selection["start_row"] <= selection["end_row"]):
        raise InputValidationError("Invalid frozen input selection.")
    numbers = selection["source_data_rows"]
    if (not isinstance(numbers, list) or len(numbers) != total
            or any(type(n) is not int or not selection["start_row"] <= n <= selection["end_row"] for n in numbers)
            or sorted(set(numbers)) != numbers):
        raise InputValidationError("Invalid frozen source row coordinates.")
    mapping = selection["mapping"]
    if not isinstance(mapping, dict) or mapping.keys() != set(REQUIRED_COLUMNS):
        raise InputValidationError("Invalid frozen column mapping.")
    names = [value for value in mapping.values() if value is not None]
    if (any(type(name) is not str or not name for name in names) or len(set(names)) != len(names)
            or any(mapping[key] is None for key in ("provider", "title", "product_type", "size"))
            or not (mapping["designs"] or mapping["thumbnail"])):
        raise InputValidationError("Invalid frozen column mapping.")
