"""Template consistency check (RC.29, direction A): offline, CPU only, warnings only.

Rows are grouped by the pixels of their printable artwork alone. Title, provider, product_type, size, row_index
and URL never take part in grouping or in a warning. Two warnings exist:

* ``TEMPLATE_MIXED_LABELS``: rows that share one artwork (copies that differ only in a small area), or one layout of
  artwork on a plain background where a small minority carries the other label, hold both PER and FIX. The minority rows are flagged (every row on a
  tie among copies), so a person can decide the whole group at once. A layout whose labels are split near the overall
  PER rate is a mix of unrelated designs, not a template, and is not flagged.
* ``TEMPLATE_VARIABLE_AREA_FIX``: one artwork is repeated across rows with a small area that changes from row to row
  (typically a name or a number chosen per buyer), and every copy is FIX. CLASSIFICATION_POLICY lists "same template,
  name/subject replaced" as leaning PER, so a person should check it.

Nothing here changes a label, a confidence or needs_review, and nothing is sent to the worker: the module is not part
of the worker fingerprint (``production.WORKER_MODULES``). The result is a separate report for a person to review.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SIDE = 64  # Canonical artwork side in pixels.
BACKGROUND_DELTA = 24 / 255  # A pixel this far from the border colour is artwork.
OBJECT_COVERAGE = (0.03, 0.90)  # Artwork on a plain background; outside this range the design is full-bleed.
LAYOUT_THRESHOLD = 0.88  # Cosine similarity of two layouts that count as one layout.
ARTWORK_THRESHOLD = 0.05  # Mean absolute colour difference (16x16) of two copies of one artwork.
INK_THRESHOLD = 0.2  # The same, 8x8 and over the area either artwork covers.
VARIANT_DELTA = 0.15  # A canonical pixel that changes by more than this differs between two copies.
VARIABLE_AREA = (0.005, 0.25)  # Share of the artwork that changes between copies with a per-row area.
VARIANT_SHARE = 0.6  # Share of distinct copies in one artwork group needed for a per-row area.
MIN_GROUP = 3  # Copies of one artwork needed for a per-row variable area.
MIN_LAYOUT = 5  # Rows of one layout needed before its labels count as mixed.
LAYOUT_MINORITY = 0.2  # Largest minority share of a layout whose labels count as mixed.

MIXED = "TEMPLATE_MIXED_LABELS"
VARIABLE = "TEMPLATE_VARIABLE_AREA_FIX"
NOTES = {
    MIXED: "Cùng artwork/bố cục nhưng có cả PER và FIX; dòng này mang nhãn thiểu số trong nhóm. Chỉ cảnh báo, không đổi nhãn.",
    VARIABLE: ("Cùng một artwork lặp lại, chỉ khác một vùng nhỏ giữa các dòng (thường là tên/số theo người mua), "
               "mà tất cả đều FIX. Chỉ cảnh báo, không đổi nhãn."),
}
REPORT_COLUMNS = (
    "row_index", "warning", "level", "layout_group", "layout_rows", "layout_per", "layout_fix", "artwork_group",
    "artwork_rows", "artwork_variants", "classification", "confidence", "needs_review", "reason", "image", "note",
)


@dataclass(frozen=True)
class Signature:
    pixels: np.ndarray  # SIDE x SIDE x 3 in [0, 1], cropped to the artwork and centred on its background colour.
    shape: np.ndarray  # 8x8 share of artwork pixels, the layout of an artwork on a plain background.
    tone: np.ndarray  # 16x16 centred grey levels of the artwork stretched to a square, the layout of a full-bleed one.
    colour: np.ndarray  # 16x16x3 mean colour, used to tell copies of one artwork from other artwork.
    ink: np.ndarray  # 16x16 share of artwork pixels: where the colours are compared.
    coverage: float  # Share of the artwork's bounding box that differs from the background.
    digest: str  # Hash of the quantized canonical pixels: equal for exact copies.

    @property
    def is_object(self):
        return OBJECT_COVERAGE[0] <= self.coverage <= OBJECT_COVERAGE[1]


def _pool(array, side):
    step = array.shape[0] // side
    return array.reshape(side, step, side, step, *array.shape[2:]).mean(axis=(1, 3))


def signature(image) -> Signature:
    """Describe the printable artwork of one decoded image (PIL), independent of its size and position."""
    from PIL import Image

    rgba = image.convert("RGBA")
    rgba.thumbnail((1024, 1024))
    canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    canvas.alpha_composite(rgba)
    rgb = canvas.convert("RGB")
    full = np.asarray(rgb, dtype=np.float32) / 255
    border = np.concatenate([full[0], full[-1], full[:, 0], full[:, -1]])
    background = np.median(border, axis=0)
    artwork = np.abs(full - background).max(axis=2) > BACKGROUND_DELTA
    ys, xs = np.nonzero(artwork)
    box = (0, 0, rgb.width, rgb.height) if len(ys) == 0 else (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    coverage = float(artwork[box[1]:box[3], box[0]:box[2]].mean())
    crop = rgb.crop(box)
    side = max(crop.size)
    square = Image.new("RGB", (side, side), tuple(int(round(v * 255)) for v in background))
    square.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2))
    pixels = np.asarray(square.resize((SIDE, SIDE), Image.Resampling.BILINEAR), dtype=np.float32) / 255
    mask = (np.abs(pixels - background).max(axis=2) > BACKGROUND_DELTA).astype(np.float32)
    stretched = np.asarray(crop.resize((SIDE, SIDE), Image.Resampling.BILINEAR), dtype=np.float32) / 255
    tone = _pool(stretched.mean(axis=2), 16).ravel()
    quantized = np.round(_pool(pixels, 32) * 15).astype(np.uint8)
    return Signature(pixels, _pool(mask, 8).ravel(), tone - tone.mean(), _pool(pixels, 16), _pool(mask, 16),
                     coverage, hashlib.sha256(quantized.tobytes()).hexdigest())


def _cosine(a, b):
    norm = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(a @ b) / norm if norm else 0.0


def layout_similarity(a: Signature, b: Signature) -> float:
    """1.0 for one layout. An artwork on a plain background never matches a full-bleed artwork."""
    if a.is_object != b.is_object:
        return 0.0
    return _cosine(a.shape, b.shape) if a.is_object else _cosine(a.tone, b.tone)


def artwork_difference(a: Signature, b: Signature) -> float:
    """Mean colour difference (8x8) over the area either artwork covers, so a plain background never makes two
    different artworks look alike."""
    where = np.maximum(_pool(a.ink, 8), _pool(b.ink, 8))
    total = float(where.sum())
    if not total:
        return 0.0
    return float((np.abs(_pool(a.colour, 8) - _pool(b.colour, 8)).mean(axis=2) * where).sum()) / total


def same_artwork(a: Signature, b: Signature) -> bool:
    """Copies of one artwork: close overall (16x16) and close where there is artwork (8x8)."""
    return (float(np.abs(a.colour - b.colour).mean()) <= ARTWORK_THRESHOLD
            and artwork_difference(a, b) <= INK_THRESHOLD)


def changed_area(a: Signature, b: Signature) -> float:
    return float((np.abs(a.pixels - b.pixels).max(axis=2) > VARIANT_DELTA).mean())


def _leader_groups(keys, similar):
    """Deterministic leader clustering: each key joins the first earlier leader it matches, otherwise leads."""
    leaders, groups = [], {}
    for key in keys:
        for leader in leaders:
            if similar(leader, key):
                groups[leader].append(key)
                break
        else:
            leaders.append(key)
            groups[key] = [key]
    return [groups[leader] for leader in leaders]


def check(rows, signatures, *, layout_threshold=LAYOUT_THRESHOLD):
    """Return (report rows, group summaries). ``rows`` hold row_index, classification and the result fields;
    ``signatures`` maps a row_index to its Signature. Rows without a business label or a signature are skipped."""
    labelled = [row for row in rows if row.get("classification") in ("PER", "FIX") and row["row_index"] in signatures]
    by_index = {row["row_index"]: row for row in labelled}
    order = [row["row_index"] for row in labelled]
    layouts = _leader_groups(order, lambda a, b: layout_similarity(signatures[a], signatures[b]) >= layout_threshold)
    report, summary = [], []
    for layout_id, members in enumerate(layouts, 1):
        labels = [by_index[key]["classification"] for key in members]
        per, fix = labels.count("PER"), labels.count("FIX")
        artworks = _leader_groups(members, lambda a, b: same_artwork(signatures[a], signatures[b]))
        flagged = {}
        # Full-bleed layouts (patterns, photos) share little beyond their outline, so only artwork on a plain
        # background is compared at layout level; full-bleed rows are still compared copy by copy below.
        if (signatures[members[0]].is_object and len(members) >= MIN_LAYOUT and per and fix
                and min(per, fix) / len(members) <= LAYOUT_MINORITY):
            minority = "PER" if per < fix else "FIX"
            for key in members:
                if by_index[key]["classification"] == minority:
                    flagged[key] = [(MIXED, "layout")]
        artwork_of = {}
        for artwork_id, copies in enumerate(artworks, 1):
            variants = len({signatures[key].digest for key in copies})
            for key in copies:
                artwork_of[key] = (f"{layout_id}.{artwork_id}", len(copies), variants)
            labels_here = [by_index[key]["classification"] for key in copies]
            copy_per, copy_fix = labels_here.count("PER"), labels_here.count("FIX")
            if copy_per and copy_fix:
                minority = "PER" if copy_per < copy_fix else "FIX" if copy_fix < copy_per else None
                for key in copies:
                    if (minority is None or by_index[key]["classification"] == minority) and key not in flagged:
                        flagged[key] = [(MIXED, "artwork")]
                continue
            if copy_per or len(copies) < MIN_GROUP or variants < MIN_GROUP or variants / len(copies) < VARIANT_SHARE:
                continue
            leader = signatures[copies[0]]
            areas = sorted(changed_area(leader, signatures[key]) for key in copies[1:])
            median = areas[len(areas) // 2]
            if VARIABLE_AREA[0] <= median <= VARIABLE_AREA[1]:
                for key in copies:
                    flagged.setdefault(key, []).append((VARIABLE, "artwork"))
        summary.append({"layout_group": layout_id, "rows": len(members), "per": per, "fix": fix,
                        "artwork_groups": len(artworks), "flagged": len(flagged), "members": members,
                        "artworks": {f"{layout_id}.{number}": copies for number, copies in enumerate(artworks, 1)}})
        for key in members:
            for warning, level in flagged.get(key, ()):
                row = by_index[key]
                artwork_group, artwork_rows, artwork_variants = artwork_of[key]
                report.append({
                    "row_index": key, "warning": warning, "level": level, "layout_group": layout_id, "layout_rows": len(members),
                    "layout_per": per, "layout_fix": fix, "artwork_group": artwork_group,
                    "artwork_rows": artwork_rows, "artwork_variants": artwork_variants,
                    "classification": row["classification"], "confidence": row.get("confidence", ""),
                    "needs_review": row.get("needs_review", ""), "reason": row.get("reason", ""),
                    "image": row.get("image", ""), "note": NOTES[warning],
                })
    return report, summary


# ---- Command line: results CSV + local images (or images fetched from approved hosts) -> report files. ----

def artwork_url(row):
    """The first design URL, else the first thumbnail URL: the same source order the classifier uses."""
    from .media import split_urls

    urls = split_urls(row.get("designs")) or split_urls(row.get("thumbnail"))
    return urls[0] if urls else ""


def read_results(path):
    """Rows of an exported Combined.csv (``;`` or ``,``, UTF-8 with or without BOM); the file is only read."""
    import io

    from .io import _detect_csv_delimiter

    text = Path(path).read_bytes().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=_detect_csv_delimiter(text))
    if not {"row_index", "classification"} <= set(reader.fieldnames or ()):
        raise ValueError("The results file needs row_index and classification columns (an exported Combined.csv).")
    rows = [dict(row) for row in reader]
    if len({row["row_index"] for row in rows}) != len(rows):
        raise ValueError("row_index repeats in the results file.")
    return rows


def _image_name(url):
    return "url-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:32] + ".png"


def _local_image(folder, row, url):
    index = str(row["row_index"]).strip()
    by_index = (f"{index}{ext}" for ext in (".png", ".jpg", ".jpeg", ".webp")) if index.isdigit() else ()
    for name in (*by_index, *((_image_name(url),) if url else ())):
        path = folder / name
        if path.is_file():
            return path
    return None


def load_signatures(rows, folder, *, fetcher=None, log=print):
    """(signatures, missing count, image paths), keyed by row_index. An image comes from ``folder``
    (``<row_index>.png`` or a cached URL file); when it is missing and ``fetcher`` is given, it is fetched once per
    URL, decoded and cached in ``folder``."""
    from PIL import Image

    from .config import V1Config
    from .media import MediaLoader, image_formats

    folder = Path(folder)
    decoder = MediaLoader(V1Config())
    cache, signatures, paths, missing = {}, {}, {}, 0
    for row in rows:
        url = artwork_url(row)
        row["image"] = url
        path = _local_image(folder, row, url)
        if path is None and fetcher is not None and url:
            if url not in cache:
                try:
                    data, content_type = fetcher(url)
                    image = decoder.bytes_to_images(data, content_type)[0][0][0]
                    path = folder / _image_name(url)
                    image.save(path)
                except Exception as exc:  # A media failure only leaves this row out of the check.
                    log(f"row {row['row_index']}: image unavailable ({type(exc).__name__})")
                    path = None
                cache[url] = path
            path = cache[url]
        if path is None:
            missing += 1
            continue
        try:
            with Image.open(path, formats=image_formats()) as image:
                signatures[row["row_index"]] = signature(image)
        except Exception as exc:  # An unreadable local file is left out like a missing one.
            log(f"row {row['row_index']}: image unreadable ({type(exc).__name__})")
            missing += 1
            continue
        paths[row["row_index"]] = path
    return signatures, missing, paths


def write_sheets(folder, report, rows, summary, paths, *, limit=40, tile=180):
    """One contact sheet per warned group: rows of the group with their labels, flagged rows first, framed in red."""
    from PIL import Image, ImageDraw

    from .media import image_formats

    label = {row["row_index"]: row.get("classification", "") for row in rows}
    groups = {}
    for item in report:
        group = item["artwork_group"] if item["level"] == "artwork" else str(item["layout_group"])
        groups.setdefault((item["warning"], group), set()).add(item["row_index"])
    members = {str(entry["layout_group"]): entry["members"] for entry in summary}
    for entry in summary:
        members.update(entry["artworks"])
    written = []
    for number, ((warning, group), flagged) in enumerate(sorted(groups.items()), 1):
        others = [key for key in members[group] if key not in flagged]
        shown = (sorted(flagged) + others)[:limit]
        columns = 8
        sheet = Image.new("RGB", (columns * tile, ((len(shown) + columns - 1) // columns) * (tile + 18)), "white")
        draw = ImageDraw.Draw(sheet)
        for position, key in enumerate(shown):
            x, y = position % columns * tile, position // columns * (tile + 18)
            with Image.open(paths[key], formats=image_formats()) as image:
                rgba = image.convert("RGBA")
            thumb = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            thumb.alpha_composite(rgba)
            thumb = thumb.convert("RGB")
            thumb.thumbnail((tile - 8, tile - 8))
            sheet.paste(thumb, (x + 4, y + 18))
            if key in flagged:
                draw.rectangle((x + 1, y + 16, x + tile - 2, y + tile + 16), outline=(200, 0, 0), width=2)
            draw.text((x + 4, y + 2), f"{key} {label.get(key, '')}", fill="black")
        path = Path(folder) / f"{number:03d}_{warning}_{group.replace('.', '-')}.png"
        sheet.save(path)
        written.append(path)
    return written


def _write_csv(path, rows, columns):
    from .io import sanitize_cell

    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, delimiter=";", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: sanitize_cell(row.get(column, "")) for column in columns})
    tmp.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", required=True, help="Exported Combined.csv (read only).")
    parser.add_argument("--images", required=True, help="Folder of artwork images (<row_index>.png) and image cache.")
    parser.add_argument("--out", required=True, help="Folder for the report; created if missing.")
    parser.add_argument("--approved-hosts", help="Text file of exact HTTPS hostnames; enables fetching missing images.")
    parser.add_argument("--layout-threshold", type=float, default=LAYOUT_THRESHOLD)
    parser.add_argument("--sheets", action="store_true", help="Also write one contact sheet per warned group.")
    args = parser.parse_args(argv)
    if not 0.5 <= args.layout_threshold <= 1.0:
        parser.error("--layout-threshold must be between 0.5 and 1.0")
    rows = read_results(args.results)
    images, out = Path(args.images), Path(args.out)
    images.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    fetcher = None
    if args.approved_hosts:
        from .production_media import ApprovedMedia

        hosts = [line.strip() for line in Path(args.approved_hosts).read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#")]
        fetcher = ApprovedMedia(hosts, 30 * 1024 * 1024).fetch
    before = [(row["row_index"], row.get("classification"), row.get("confidence"), row.get("needs_review"))
              for row in rows]
    signatures, missing, paths = load_signatures(rows, images, fetcher=fetcher)
    report, summary = check(rows, signatures, layout_threshold=args.layout_threshold)
    after = [(row["row_index"], row.get("classification"), row.get("confidence"), row.get("needs_review"))
             for row in rows]
    changed = sum(1 for old, new in zip(before, after) if old != new)
    if changed:  # The check is read only; anything else is a bug, never a result.
        raise RuntimeError("The consistency check changed a result field")
    _write_csv(out / "template_warnings.csv", report, REPORT_COLUMNS)
    _write_csv(out / "template_groups.csv", summary, ("layout_group", "rows", "per", "fix", "artwork_groups", "flagged"))
    counts = {warning: sum(1 for item in report if item["warning"] == warning) for warning in (MIXED, VARIABLE)}
    overview = {"rows": len(rows), "with_image": len(signatures), "without_image": missing,
                "labelled_checked": sum(1 for row in rows if row.get("classification") in ("PER", "FIX")
                                        and row["row_index"] in signatures),
                "warnings": counts, "rows_flagged": len({item["row_index"] for item in report}),
                "labels_changed": changed, "layout_threshold": args.layout_threshold}
    if args.sheets:
        sheets = out / "sheets"
        sheets.mkdir(exist_ok=True)
        overview["sheets"] = len(write_sheets(sheets, report, rows, summary, paths))
    (out / "template_summary.json").write_text(json.dumps(overview, indent=2), encoding="utf-8")
    print(json.dumps(overview, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
