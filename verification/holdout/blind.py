"""Verified local artwork previews and human-only XLSX labels."""

import random
from io import BytesIO
from collections import Counter, defaultdict
from contextlib import closing

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.datavalidation import DataValidation

from product_classifier.classifier import image_key
from product_classifier.media import split_urls
from product_classifier.quality_v21 import CandidateMediaLoader
from product_classifier.remote_artifacts import sha256

LABELS = ("PER", "FIX", "UNABLE_NO_MEDIA")
RULES = (
    "Chỉ xét phần artwork được in. Title, loại sản phẩm và size chỉ giúp đọc ngữ cảnh.",
    "PER: ảnh cá nhân (kể cả không thấy mặt), tên hoặc thông tin cá nhân hóa rõ ràng.",
    "FIX: đồ họa, typography, fan art hoặc ảnh thương mại cố định khi bằng chứng phù hợp.",
    "Tên, thú cưng, xe, nhà và minh họa có thể mơ hồ. Xem bằng chứng cụ thể; không suy diễn danh tính.",
    "Nếu dùng thumbnail, bỏ qua người mẫu và nền mockup. Không yêu cầu placeholder hoặc khả năng chỉnh sửa.",
    "Chọn UNABLE_NO_MEDIA chỉ khi không giải mã được artwork hoặc thumbnail; ghi chú tùy chọn.",
)


def fingerprints(media):
    """Hash all available assets, including thumbnails that were not used by inference."""
    result = {}
    for url, key in media.urls.items():
        entry = media.entries[key]
        if entry["status"] != "available":
            continue
        data, mime = media.fetch(url)
        images, _, _ = media.media.bytes_to_images(data, mime)
        result[url] = (entry["sha256"], tuple(image_key(image) for image, _ in images))
    media.assert_unchanged_during_run()
    return result


def leakage_report(holdout, dev_media, media, *, development_hashes=None):
    if development_hashes is None:
        previous = fingerprints(dev_media)
        previous_bytes = {byte for byte, _ in previous.values()}
        previous_pixels = {pixel for _, pixels in previous.values() for pixel in pixels}
        development_count = len(previous)
    else:
        previous_bytes, previous_pixels = development_hashes
        development_count = dev_media.coverage["unique_available"]
    current = fingerprints(media)
    users = defaultdict(set)
    products = {}
    for row in holdout["entries"]:
        source = row["source"]
        urls = dict.fromkeys(split_urls(source["designs"]) + ([source["thumbnail"].strip()]
                                                              if source["thumbnail"].strip() else []))
        product = products[row["sample_id"]] = {"references": len(urls), "verified": 0,
                                                 "development_byte_matches": 0, "development_pixel_matches": 0}
        for url in urls:
            if url not in current:
                continue
            byte, pixels = current[url]
            product["verified"] += 1
            product["development_byte_matches"] += byte in previous_bytes
            product["development_pixel_matches"] += bool(previous_pixels.intersection(pixels))
            for key in [(0, byte), *((1, pixel) for pixel in pixels)]:
                users[key].add(row["sample_id"])
    duplicates = [{"kind": ("byte", "pixel")[kind], "sha256": digest, "products": sorted(ids)}
                  for (kind, digest), ids in sorted(users.items()) if len(ids) > 1]
    duplicate_ids = {key for group in duplicates for key in group["products"]}
    for key, product in products.items():
        if product["development_byte_matches"] or product["development_pixel_matches"]:
            product["status"] = "confirmed_overlap"
        elif not product["verified"] or product["verified"] != product["references"]:
            product["status"] = "insufficient_media"
        else:
            product["status"] = "no_detected_overlap"
        product["within_holdout_duplicate"] = key in duplicate_ids
    return {"available_development_assets": development_count, "available_holdout_assets": len(current),
            "pixel_fingerprint": "V1 image_key after EXIF, white composite and resize",
            "products": products, "within_holdout_groups": duplicates,
            "counts": dict(Counter(product["status"] for product in products.values()))}


def inspect_media(holdout, dev_media, media):
    report = leakage_report(holdout, dev_media, media)
    if report["counts"].get("confirmed_overlap"):
        raise ValueError("Media overlaps development; rebuild the eligible frame before drawing again")
    if report["within_holdout_groups"]:
        raise ValueError("Media reveals a duplicate holdout group; rebuild the eligible frame before drawing again")
    return {key: report[key] for key in ("available_development_assets", "available_holdout_assets", "pixel_fingerprint")}


def previews(holdout, media, directory):
    directory.mkdir(parents=True, exist_ok=False)
    loader = CandidateMediaLoader(media.media.config)
    loader.fetch_bytes = media.fetch
    rows = {}
    for entry in holdout["entries"]:
        sample = entry["sample_id"]
        fetched = loader.load_row(entry["job_row_index"], entry["source"])
        links = []
        for index, art in enumerate(fetched["artworks"], start=1):
            name = f"{sample}-{index}.png"
            art["image"].save(directory / name)
            links.append({"file": name, "source": art["source"], "sha256": sha256((directory / name).read_bytes())})
        rows[sample] = links
    media.assert_unchanged_during_run()
    return rows


def save_book(path, records, *, adjudication=False, media_directory=None):
    if path.exists():
        raise FileExistsError("Choose a fresh labeling workbook")
    book = Workbook()
    instructions = book.active
    instructions.title = "Huong dan"
    for line in RULES:
        instructions.append([line])
    instructions.column_dimensions["A"].width = 115
    sheet = book.create_sheet("Nhan")
    width = max((len(record["links"]) for record in records), default=0)
    sheet.append(["Holdout_ID", "title", "product_type", "size", "label", "notes"]
                 + (["label_A", "label_B"] if adjudication else []) + [f"image_{i+1}" for i in range(width)])
    for record in records:
        row = [record[key] for key in ("id", "title", "product_type", "size")] + [None, None]
        if adjudication:
            row += [record["label_A"], record["label_B"]]
        sheet.append(row)
        for cell in sheet[sheet.max_row][:4]:
            cell.data_type = "s"
        for index, item in enumerate(record["links"], start=len(row) + 1):
            cell = sheet.cell(sheet.max_row, index, item["source"])
            cell.hyperlink = f"{media_directory}/{item['file']}"
            cell.style = "Hyperlink"
    if records:
        dropdown = DataValidation(type="list", formula1='"' + ",".join(LABELS) + '"', allow_blank=False,
                                  showErrorMessage=True, errorStyle="stop")
        sheet.add_data_validation(dropdown)
        dropdown.add(f"E2:E{sheet.max_row}")
    sheet.freeze_panes = "B2"
    sheet.column_dimensions["B"].width = 40
    sheet.column_dimensions["E"].width = 24
    book.save(path)
    book.close()


def records_for(cohort, preview_rows):
    return [dict(id=row["sample_id"], links=preview_rows[row["sample_id"]],
                 **{key: row["source"][key] for key in ("title", "product_type", "size")})
            for row in cohort["entries"]]


def blind_books(cohort, preview_rows, directory, seed, *, embed_previews=False):
    records = records_for(cohort, preview_rows)
    first = None
    for offset, arm in enumerate(("A", "B"), start=1):
        shuffled = records[:]
        random.Random(f"h01-blind-{seed}-{offset}").shuffle(shuffled)
        if shuffled == first and len(shuffled) > 1:
            shuffled = shuffled[1:] + shuffled[:1]
        first = shuffled
        path = directory / f"label-{arm}.xlsx"
        save_book(path, shuffled, media_directory="images")
        if embed_previews:
            add_preview_sheet(path, shuffled, directory / "images")


def add_preview_sheet(path, records, images):
    from openpyxl.drawing.image import Image as CellImage
    from PIL import Image

    with closing(load_workbook(path)) as book:
        sheet = book.create_sheet("Xem nhanh")
        sheet.append(["Holdout_ID", "Nguon", "Anh xem nhanh"])
        sheet.column_dimensions["C"].width = 30
        for record in records:
            for ref in record["links"]:
                sheet.append([record["id"], ref["source"]])
                with Image.open(images / ref["file"]) as picture:
                    picture.thumbnail((180, 130))
                    buffer = BytesIO()
                    picture.save(buffer, format="PNG")
                buffer.seek(0)
                sheet.add_image(CellImage(buffer), f"C{sheet.max_row}")
                sheet.row_dimensions[sheet.max_row].height = 104
        sheet.freeze_panes = "C2"
        book.save(path)


def verify_blind_books(cohort, preview_rows, directory):
    expected = {row["id"]: row for row in records_for(cohort, preview_rows)}
    orders, summaries = [], {}
    from zipfile import ZipFile

    for arm in ("A", "B"):
        name = f"label-{arm}.xlsx"
        path = directory / name
        with ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise ValueError("Invalid workbook ZIP")
        with closing(load_workbook(path, data_only=False, keep_links=False)) as book:
            if book.sheetnames != ["Huong dan", "Nhan", "Xem nhanh"]:
                raise ValueError("Unexpected blind workbook sheets")
            sheet = book["Nhan"]
            width = max((len(record["links"]) for record in expected.values()), default=0)
            headers = ["Holdout_ID", "title", "product_type", "size", "label", "notes"]
            headers += [f"image_{i+1}" for i in range(width)]
            if [c.value for c in sheet[1]] != headers:
                raise ValueError("Unexpected labeling columns")
            validators = sheet.data_validations.dataValidation
            if (len(validators) != 1 or validators[0].type != "list" or validators[0].allow_blank
                    or validators[0].formula1 != '"' + ",".join(LABELS) + '"'
                    or str(validators[0].sqref) != f"E2:E{sheet.max_row}"):
                raise ValueError("Invalid label dropdown")
            order, display = [], []
            for cells in list(sheet.rows)[1:]:
                key = cells[0].value
                order.append(key)
                record = expected.get(key)
                if record is None or [c.value or "" for c in cells[1:4]] != [
                    record[field] for field in ("title", "product_type", "size")
                ] or any(c.data_type == "f" for c in cells) or any(c.value is not None for c in cells[4:6]):
                    raise ValueError("Invalid or pre-labeled workbook row")
                for index, cell in enumerate(cells[6:]):
                    if index < len(record["links"]):
                        ref = record["links"][index]
                        if (cell.value != ref["source"] or cell.hyperlink is None
                                or cell.hyperlink.target != f"images/{ref['file']}"
                                or sha256((directory / "images" / ref["file"]).read_bytes()) != ref["sha256"]):
                            raise ValueError("Workbook artwork link differs from the frozen preview")
                        display.append((key, ref["source"], None))
                    elif cell.value is not None or cell.hyperlink is not None:
                        raise ValueError("Unexpected extra artwork link")
            view = book["Xem nhanh"]
            if (len(order) != len(expected) or set(order) != expected.keys()
                    or list(view.values) != [("Holdout_ID", "Nguon", "Anh xem nhanh"), *display]
                    or len(view._images) != len(display)):
                raise ValueError("Incomplete identifiers or embedded previews")
            orders.append(order)
            summaries[name] = {"products": len(order), "embedded_previews": len(display),
                               "bytes": path.stat().st_size, "sha256": sha256(path.read_bytes())}
    if len(expected) > 1 and orders[0] == orders[1]:
        raise ValueError("Blind workbooks must use different row orders")
    return summaries


def read_labels(path, preview_rows, *, require_notes=False):
    found = {}
    with closing(load_workbook(path, read_only=True, data_only=False, keep_links=False)) as book:
        rows = iter(book["Nhan"].values)
        if tuple(next(rows)[:6]) != ("Holdout_ID", "title", "product_type", "size", "label", "notes"):
            raise ValueError("Unexpected labeling workbook schema")
        for row in rows:
            if all(value is None for value in row):
                continue
            key, _, _, _, label, notes = row[:6]
            if key not in preview_rows or key in found or label not in LABELS:
                raise ValueError("Missing/invalid label or unknown/duplicate ID")
            if (label == "UNABLE_NO_MEDIA") != (not preview_rows[key]):
                raise ValueError("Label conflicts with verified decodable media availability")
            if (notes is not None and not isinstance(notes, str)) or (require_notes and not (notes or "").strip()):
                raise ValueError("Invalid notes or missing adjudication rationale")
            found[key] = {"label": label, "notes": notes}
    if found.keys() != preview_rows.keys():
        raise ValueError("Labeling workbook does not cover its expected IDs")
    return found


def agree(first, second):
    n = len(first)
    if not n or first.keys() != second.keys():
        raise ValueError("Annotators must label the same nonempty cohort")
    pairs = Counter((first[key]["label"], second[key]["label"]) for key in first)
    observed = sum(pairs[label, label] for label in LABELS) / n
    expected = sum(sum(pairs[label, b] for b in LABELS) * sum(pairs[a, label] for a in LABELS)
                   for label in LABELS) / n**2
    return {"rows": n, "observed_agreement": observed, "cohens_kappa": (observed - expected) / (1 - expected)
            if expected < 1 else None,
            "confusion": {a: {b: pairs[a, b] for b in LABELS} for a in LABELS}}
