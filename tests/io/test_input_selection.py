import csv
import json

import pytest
from openpyxl import Workbook, load_workbook

from product_classifier.input_selection import inspect_table, select_products
from product_classifier.io import InputValidationError
from product_classifier.production import ProductionBackend, ProductionConfig
from tests.parity.test_production_backend import HOST, OfflineKaggle


def make_file(tmp_path, filename, text):
    path = tmp_path / filename
    path.write_text(text, encoding="utf-8", newline="")
    return path


def test_workbook_sheet_range_and_original_blanks(tmp_path):
    book = Workbook()
    book.active.title = "Instructions"
    book.active.append(["Read me"])
    sheet = book.create_sheet("Products")
    sheet.append(["Supplier", "Label", "Product Type", "Size", "Design URL"])
    sheet.append(["p", "first", "t", "m", "https://example.test/a"])
    sheet.append([None])
    sheet.append(["p", "third", "t", "s", ""])
    path = tmp_path / "test.xlsx"
    book.save(path)
    table, _, _ = inspect_table(path.read_bytes(), path.name, sheet="Products")
    assert (table["worksheets"], table["last_data_row"], table["nonblank_rows"]) == (["Instructions", "Products"], 3, 2)
    selected = select_products(path, {"sheet": "Products", "mapping": {"title": "Label"}, "start_row": 2})
    assert selected.selection["source_data_rows"] == [3]
    assert selected.rows == [{"provider": "p", "title": "third", "product_type": "t", "size": "s",
                              "thumbnail": "", "designs": ""}]
    assert select_products(path, {"sheet": "Products", "mapping": {"title": "Label"}}).selection["source_data_rows"] == [1, 3]
    with pytest.raises(InputValidationError, match="worksheet"):
        select_products(path, {"sheet": "unknown"})


@pytest.mark.parametrize("selection", [
    {"start_row": 0}, {"end_row": 3}, {"start_row": True}, {"start_row": 2, "end_row": 1},
    {"mapping": {"title": "Unknown"}}, {"mapping": {"title": "provider"}}, {"mapping": {"thumbnail": None}},
    {"mapping": {"other": "title"}}, {"sheet": "XLSX only"},
])
def test_invalid_ranges_and_mappings(tmp_path, selection):
    path = make_file(tmp_path, "input.csv", "provider;title;product_type;size;Thumbnail\np;t;type;m;\np;u;type;l;\n")
    with pytest.raises(InputValidationError):
        select_products(path, selection)


@pytest.mark.parametrize("text", [
    "provider;Provider;title;product_type;size;Design\np;q;t;type;m;d\n",
    "provider;title;product_type;size;Design\np;t;type;m;d;extra\n",
    "provider;title;product_type;size\np;t;type;m\n",
])
def test_invalid_headers_and_records(tmp_path, text):
    with pytest.raises(InputValidationError):
        select_products(make_file(tmp_path, "input.csv", text), {})


def test_thumbnail_only_and_csv_record_numbers(tmp_path):
    path = make_file(tmp_path, "input.csv",
                     'provider,title,product_type,size,Thumbnail\np,"line\ncontinued",type,m,url\n\np,t,type,s,url\n')
    loaded = select_products(path, {})
    assert loaded.selection["source_data_rows"] == [1, 3]
    assert loaded.rows[0]["title"] == "line\ncontinued" and loaded.rows[0]["designs"] == ""


def test_frozen_selection_survives_checkpoint_and_exports(tmp_path, monkeypatch):
    path = make_file(tmp_path, "input.csv", "provider;title;product_type;size;Design\n"
                     f"p;skip;type;m;https://{HOST}/good\n"
                     f"p;personal synthetic;type;m;https://{HOST}/good\n\n"
                     f"p;failed;type;m;https://{HOST}/missing\n")
    loaded = select_products(path, {"start_row": 2, "end_row": 4})
    admin = ProductionConfig("fixture-owner", "run", True, "data", (HOST,))
    cli = OfflineKaggle(tmp_path, monkeypatch)
    cli.scope = "COMPLETE"
    backend = ProductionBackend(tmp_path / "job", admin, cli=cli)
    state = backend.prepare_file(path, selection={"start_row": 2, "end_row": 4})
    legacy = ProductionBackend(tmp_path / "legacy", admin)
    assert legacy.prepare_rows(loaded.rows)["input_sha256"] != state["input_sha256"]
    assert "selection" not in json.loads((legacy.root / "input.json").read_bytes())
    backend.submit(max_rows=1)
    backend.poll()
    assert backend.fetch_results()["state"] == "PARTIAL"
    original = backend.results()
    resumed = ProductionBackend(backend.root, admin, cli=cli)
    frozen = (resumed.root / "input.json").read_bytes()
    changed = json.loads(frozen)
    changed["selection"]["start_row"] = 1
    (resumed.root / "input.json").write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(RuntimeError, match="Frozen production input has changed"):
        resumed.resume()
    (resumed.root / "input.json").write_bytes(frozen)
    resumed.resume()
    resumed.poll()
    assert resumed.fetch_results()["state"] == "COMPLETED"
    assert resumed.results()[:1] == original
    exports = resumed.export(tmp_path / "exports")
    assert len(exports.files) == 5
    by_file = {"personalized_csv": [2], "fixed_csv": [], "failed_csv": [4], "combined_csv": [2, 4]}
    for key, expected in by_file.items():
        with exports.files[key].open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, delimiter=";")
            records = list(reader)
            assert reader.fieldnames[-2:] == ["source_sheet", "source_data_row"]
            assert [int(row["source_data_row"]) for row in records] == expected
    with exports.files["combined_xlsx"].open("rb") as stream:
        book = load_workbook(stream)
        assert [row[-1] for row in list(book.active.values)[1:]] == [2, 4]
        book.close()
