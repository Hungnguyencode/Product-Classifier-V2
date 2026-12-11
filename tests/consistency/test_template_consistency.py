"""RC.29 direction A: the template consistency check is offline, CPU only and warnings only.

Every fixture is synthetic (drawn here). The tests pin what the check may and may not do: it groups rows by artwork
pixels alone, flags a minority label inside one layout or one artwork, flags an all-FIX artwork whose copies differ
in a small per-row area, never changes a result field, and is not part of the worker."""
import ast
import csv
import io
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from product_classifier import production
from product_classifier import template_consistency as tc

SEGMENTS = {  # Seven-segment digits: draw numbers without depending on a font.
    "0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc",
    "8": "abcdefg", "9": "abcdfg",
}


def digits(draw, text, x, y, size, colour):
    w, t = size, max(2, size // 6)
    for char in text:
        on = SEGMENTS[char]
        boxes = {"a": (x, y, x + w, y + t), "b": (x + w - t, y, x + w, y + w), "c": (x + w - t, y + w, x + w, y + 2 * w),
                 "d": (x, y + 2 * w - t, x + w, y + 2 * w), "e": (x, y + w, x + t, y + 2 * w), "f": (x, y, x + t, y + w),
                 "g": (x, y + w - t // 2, x + w, y + w + t // 2)}
        for segment in on:
            draw.rectangle(boxes[segment], fill=colour)
        x += w + size // 3


def jersey(number, *, scale=1.0, shift=(0, 0), colour=(20, 30, 90)):
    """One sublimation file: two garment panels on white, the team stripe, and a per-player number."""
    size = (int(600 * scale), int(400 * scale))
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    s = scale
    ox, oy = shift
    for left in (40, 330):
        draw.rectangle((ox + left * s, oy + 40 * s, ox + (left + 230) * s, oy + 360 * s), fill=colour)
        draw.rectangle((ox + (left + 100) * s, oy + 40 * s, ox + (left + 130) * s, oy + 360 * s), fill=(230, 230, 230))
    digits(draw, number, int(ox + 380 * s), int(oy + 120 * s), int(40 * s), (240, 200, 40))
    return image


def badge(colour, text, *, figure=True):
    """Artwork on a transparent background: a figure and a name block in one fixed layout."""
    image = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 40, 240, 90), fill=colour + (255,))
    digits(draw, text, 90, 50, 18, (255, 255, 255, 255))
    if figure:
        draw.ellipse((120, 110, 180, 170), fill=(90, 60, 40, 255))
        draw.rectangle((110, 170, 190, 270), fill=colour + (255,))
    return image


def pattern(seed):
    """A full-bleed artwork: colour changes everywhere, so there is no plain background."""
    image = Image.new("RGB", (200, 320))
    image.putdata([((x * 3 + seed * 40) % 256, (y * 2 + seed * 70) % 256, ((x + y) * 5 + seed * 15) % 256)
                   for y in range(320) for x in range(200)])
    return image


COLOURS = [(220, 20, 20), (20, 160, 40), (30, 40, 200), (230, 200, 20), (170, 20, 170), (20, 170, 170),
           (30, 30, 30), (150, 150, 150), (120, 70, 20), (250, 140, 180)]  # Ten clearly different colourings.


def rows_for(labels, *, start=0, **fields):
    return [{"row_index": str(start + n), "classification": label, "confidence": "0.95", "needs_review": "False",
             "reason": "commercial_art" if label == "FIX" else "personal_text", **fields}
            for n, label in enumerate(labels)]


def warnings(report):
    return {(item["row_index"], item["warning"]) for item in report}


def test_signature_ignores_scale_position_and_transparent_margins():
    a, b = tc.signature(jersey("12")), tc.signature(jersey("12", scale=1.7, shift=(25, 10)))
    assert tc.layout_similarity(a, b) > 0.98 and tc.same_artwork(a, b) and tc.changed_area(a, b) < 0.01
    padded = Image.new("RGBA", (500, 500), (0, 0, 0, 0))
    padded.alpha_composite(badge((200, 30, 30), "7"), (120, 60))
    c, d = tc.signature(badge((200, 30, 30), "7")), tc.signature(padded)
    assert c.digest == d.digest and c.is_object
    assert not tc.signature(pattern(3)).is_object


def test_numbers_on_one_artwork_are_copies_with_a_small_changing_area():
    a, b = tc.signature(jersey("12")), tc.signature(jersey("87"))
    assert tc.same_artwork(a, b) and a.digest != b.digest
    assert tc.VARIABLE_AREA[0] <= tc.changed_area(a, b) <= tc.VARIABLE_AREA[1]
    assert not tc.same_artwork(a, tc.signature(jersey("12", colour=(150, 20, 20))))


def test_all_fix_copies_with_per_row_numbers_are_flagged_and_labels_stay():
    numbers = ["3", "8", "11", "24", "40", "57"]
    rows = rows_for(["FIX"] * len(numbers))
    signatures = {row["row_index"]: tc.signature(jersey(n)) for row, n in zip(rows, numbers)}
    before = json.dumps(rows, sort_keys=True)
    report, summary = tc.check(rows, signatures)
    assert warnings(report) == {(row["row_index"], tc.VARIABLE) for row in rows}
    assert {item["level"] for item in report} == {"artwork"} and report[0]["artwork_variants"] == len(numbers)
    assert json.dumps(rows, sort_keys=True) == before  # Labels, confidence and needs_review are untouched.
    assert summary[0]["flagged"] == len(numbers)


def test_identical_copies_and_two_variants_are_not_a_per_row_area():
    rows = rows_for(["FIX"] * 6)
    same = {row["row_index"]: tc.signature(jersey("10")) for row in rows}
    assert tc.check(rows, same)[0] == []  # One file repeated (sizes, reorders): nothing changes per row.
    two = {row["row_index"]: tc.signature(jersey("10" if n % 2 else "22")) for n, row in enumerate(rows)}
    assert tc.check(rows, two)[0] == []  # Two variants among six rows: not one value per row.


def test_a_per_copy_flags_mixed_labels_and_suppresses_the_fix_area_warning():
    numbers = ["3", "8", "11", "24", "40"]
    rows = rows_for(["FIX", "FIX", "PER", "FIX", "FIX"])
    signatures = {row["row_index"]: tc.signature(jersey(n)) for row, n in zip(rows, numbers)}
    report, _ = tc.check(rows, signatures)
    assert warnings(report) == {("2", tc.MIXED)}
    tie = rows_for(["PER", "FIX"])
    report, _ = tc.check(tie, {row["row_index"]: tc.signature(jersey(n)) for row, n in zip(tie, ["5", "6"])})
    assert warnings(report) == {("0", tc.MIXED), ("1", tc.MIXED)}  # A tie flags every copy.


def test_one_layout_with_a_small_minority_flags_only_the_minority():
    colours = COLOURS
    labels = ["FIX"] * 9 + ["PER"]
    rows = rows_for(labels)
    signatures = {row["row_index"]: tc.signature(badge(c, str(n))) for n, (row, c) in enumerate(zip(rows, colours))}
    assert not any(tc.same_artwork(a, b) for a in signatures.values() for b in signatures.values() if a is not b)
    report, _ = tc.check(rows, signatures)
    assert warnings(report) == {("9", tc.MIXED)} and report[0]["level"] == "layout"
    assert report[0]["layout_per"] == 1 and report[0]["layout_fix"] == 9


def test_a_layout_split_near_the_overall_rate_is_not_a_template():
    colours = COLOURS
    rows = rows_for(["PER", "FIX", "FIX", "PER", "FIX", "FIX", "PER", "FIX", "FIX", "FIX"])
    signatures = {row["row_index"]: tc.signature(badge(c, str(n))) for n, (row, c) in enumerate(zip(rows, colours))}
    assert tc.check(rows, signatures)[0] == []  # 3 PER in 10 > 20 %: a mix, not one template.
    small = rows_for(["FIX", "FIX", "FIX", "PER"])
    assert tc.check(small, {row["row_index"]: signatures[str(n)] for n, row in enumerate(small)})[0] == []


def test_full_bleed_artwork_is_compared_copy_by_copy_only():
    rows = rows_for(["FIX"] * 9 + ["PER"])
    signatures = {row["row_index"]: tc.signature(pattern(n)) for n, row in enumerate(rows)}
    assert tc.check(rows, signatures)[0] == []


def test_failed_rows_and_rows_without_image_are_skipped():
    rows = rows_for(["FIX", "FIX", "FIX", "FIX"]) + [{"row_index": "4", "classification": "", "status": "failed"}]
    signatures = {row["row_index"]: tc.signature(jersey(n)) for row, n in zip(rows, ["1", "2", "3", "4", "5"])}
    del signatures["3"]
    report, summary = tc.check(rows, signatures)
    assert sum(entry["rows"] for entry in summary) == 3  # The failed row and the row without image are left out.
    assert warnings(report) == {(key, tc.VARIABLE) for key in ("0", "1", "2")}


def test_grouping_ignores_title_provider_product_type_size_and_url():
    numbers = ["3", "8", "11", "24", "40", "57"]
    images = [jersey(n) for n in numbers]
    plain = rows_for(["FIX"] * 6)
    varied = [dict(row, title=f"T{n}", provider=["prov-a", "prov-b"][n % 2], product_type=["Jersey", "Key Fob"][n % 2],
                   size=str(n), designs=f"https://example.invalid/{n}.png") for n, row in enumerate(plain)]
    first = tc.check(plain, {row["row_index"]: tc.signature(img) for row, img in zip(plain, images)})[0]
    second = tc.check(varied, {row["row_index"]: tc.signature(img) for row, img in zip(varied, images)})[0]
    strip = lambda report: [{k: v for k, v in item.items() if k != "image"} for item in report]
    assert strip(first) == strip(second)
    source = Path(tc.__file__).read_text(encoding="utf-8")
    check_source = source[source.index("def check("):source.index("# ---- Command line")]
    for field in ("title", "provider", "product_type", "size", "designs", "thumbnail"):
        assert f'"{field}"' not in check_source


def write_results(path, rows, *, delimiter=";"):
    columns = ["provider", "title", "product_type", "size", "thumbnail", "designs", "row_index", "status",
               "classification", "needs_review", "confidence", "reason", "source_used", "errors"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, delimiter=delimiter)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def test_command_line_writes_a_sanitized_report_and_never_edits_the_results(tmp_path):
    numbers = ["3", "8", "11", "24", "40"]
    rows = [dict(row, provider="p", title="t", product_type="x", size="", thumbnail="", status="completed",
                 designs=f"https://media.example/{row['row_index']}.png", reason="=HYPERLINK(1)")
            for row in rows_for(["FIX"] * 5)]
    results, images, out = tmp_path / "Combined.csv", tmp_path / "images", tmp_path / "out"
    write_results(results, rows)
    images.mkdir()
    for row, n in zip(rows, numbers):
        jersey(n).save(images / f"{row['row_index']}.png")
    original = results.read_bytes()
    assert tc.main(["--results", str(results), "--images", str(images), "--out", str(out), "--sheets"]) == 0
    assert results.read_bytes() == original
    summary = json.loads((out / "template_summary.json").read_text(encoding="utf-8"))
    assert summary["labels_changed"] == 0 and summary["warnings"][tc.VARIABLE] == 5 and summary["with_image"] == 5
    report = list(csv.DictReader(io.StringIO((out / "template_warnings.csv").read_text(encoding="utf-8-sig")),
                                 delimiter=";"))
    assert {row["reason"] for row in report} == {"'=HYPERLINK(1)"}  # Formula injection neutralized.
    assert len(list((out / "sheets").glob("*.png"))) == 1


def test_results_file_must_have_row_index_and_classification_once(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("provider;title;product_type;size;thumbnail;designs\np;t;x;;;\n", encoding="utf-8")
    with pytest.raises(ValueError, match="row_index and classification"):
        tc.read_results(bad)
    twice = tmp_path / "twice.csv"
    write_results(twice, rows_for(["FIX"]) + rows_for(["PER"]), delimiter=",")
    with pytest.raises(ValueError, match="repeats"):
        tc.read_results(twice)


def test_missing_images_are_fetched_once_per_url_through_the_given_fetcher(tmp_path):
    buffer = io.BytesIO()
    jersey("9").save(buffer, format="PNG")
    calls = []

    def fetcher(url):
        calls.append(url)
        if url.endswith("broken"):
            raise OSError("unreachable")
        return buffer.getvalue(), "image/png"

    rows = rows_for(["FIX", "FIX", "PER"])
    rows[0]["designs"] = rows[1]["designs"] = "https://media.example/a.png|https://media.example/b.png"
    rows[2]["designs"] = "https://media.example/broken"
    signatures, missing, paths = tc.load_signatures(rows, tmp_path, fetcher=fetcher, log=lambda message: None)
    assert calls == ["https://media.example/a.png", "https://media.example/broken"]
    assert set(signatures) == {"0", "1"} and missing == 1 and paths["0"] == paths["1"]
    assert not any(path.name.startswith("..") for path in tmp_path.iterdir())


def test_an_unreadable_local_image_leaves_the_row_out(tmp_path):
    (tmp_path / "0.png").write_bytes(b"not an image")
    jersey("4").save(tmp_path / "1.png")
    signatures, missing, _ = tc.load_signatures(rows_for(["FIX", "FIX"]), tmp_path, log=lambda message: None)
    assert set(signatures) == {"1"} and missing == 1


def test_row_index_never_becomes_a_path(tmp_path):
    (tmp_path / "secret.png").write_bytes(b"not an image")
    row = {"row_index": "../secret", "designs": ""}
    assert tc._local_image(tmp_path, row, "") is None


def test_the_check_is_not_part_of_the_worker():
    assert "template_consistency" not in production.WORKER_MODULES
    source = Path(production.__file__).parent
    for name in production.WORKER_MODULES:
        tree = ast.parse((source / f"{name}.py").read_text(encoding="utf-8"))
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                    for alias in node.names} | {node.module or "" for node in ast.walk(tree)
                                                if isinstance(node, ast.ImportFrom)}
        assert not any("template_consistency" in item for item in imported), name
    assert production.worker_compatibility_sha256() == (
        "712edee498d64c7a80fbd99412f1aef39e1742c36b8c4765909ef5fac3ea243b")  # Production v22, unchanged.
