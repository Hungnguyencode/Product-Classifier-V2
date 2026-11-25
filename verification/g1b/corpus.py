"""Freeze local snapshot bytes and produce the default synthetic corpus."""

import hashlib
import io
import json
import re
from pathlib import Path
from time import struct_time

from product_classifier.config import SOURCE_FIELDS


def digest(data):
    return hashlib.sha256(data).hexdigest()


def freeze(manifest, root, authorization_id=None):
    scope = manifest["scope"]
    if scope == "authorized":
        if not authorization_id or manifest.get("authorization_id") != authorization_id:
            raise ValueError("Snapshot authorization ID does not match")
    elif scope != "synthetic":
        raise ValueError("Unknown corpus scope")

    root = Path(root).resolve()
    assets = {}
    for key, item in manifest["assets"].items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", key):
            raise ValueError("Media aliases must be opaque identifiers")
        relative = Path(item["path"])
        path = (root / relative).resolve()
        if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(root):
            raise ValueError("Media path escapes the snapshot")
        if path.stat().st_size > 30 * 1024 * 1024:
            raise ValueError("Frozen asset exceeds the V1 30 MiB limit")
        payload = path.read_bytes()
        if digest(payload) != item["sha256"]:
            raise ValueError("Media SHA-256 mismatch")
        mime = item["content_type"]
        if mime not in ("image/png", "image/jpeg", "image/webp", "application/pdf", "application/octet-stream"):
            raise ValueError("Unknown media content type")
        assets[key] = (payload, mime)

    rows = manifest["rows"]
    if not 20 <= len(rows) <= 30:
        raise ValueError("Use 20–30 rows")
    for row in rows:
        if set(row) != set(SOURCE_FIELDS) or any(not isinstance(value, str) for value in row.values()):
            raise ValueError("Rows must have the six V1 string fields")
        references = [alias.strip() for alias in row["designs"].split("|")] + [row["thumbnail"].strip()]
        if any(alias and alias not in assets and alias != "missing" for alias in references):
            raise ValueError("Unknown snapshot media alias")
    if "missing" in assets:
        raise ValueError("The 'missing' alias is reserved for a simulated failure")
    manifest_hash = digest(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode())
    return scope, rows, assets, manifest_hash


def load_snapshot(path, authorization_id):
    path = Path(path)
    manifest = json.loads(path.read_bytes())
    if manifest["scope"] != "authorized":
        raise ValueError("A custom snapshot must be explicitly authorized")
    return freeze(manifest, path.parent, authorization_id)


def synthetic_snapshot(root):
    from PIL import Image, ImageDraw, ImageFont

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    assets = {}

    def save(alias, filename, data, content_type):
        (root / filename).write_bytes(data)
        assets[alias] = {"path": filename, "sha256": digest(data), "content_type": content_type}

    designs = [
        ("birthday", "HAPPY BIRTHDAY, MIRA", "poster"),
        ("monogram", "THE LINDEN FAMILY", "emblem"),
        ("new_home", "WELCOME HOME, ELLIS", "house"),
        ("couple", "AVA & NOAH", "emblem"),
        ("team", "SAM - 24", "jersey"),
        ("pet", "FOR OLIVER", "pet"),
        ("generic", "GOOD VIBES", "poster"),
        ("space", "MOON PHASES", "space"),
        ("mountain", "", "mountain"),
        ("pattern", "", "pattern"),
        ("tarot", "THE STAR", "space"),
        ("placeholder", "YOUR NAME", "jersey"),
        ("mockup", "STAY CURIOUS", "jersey"),
        ("wedding", "RILEY + AVERY", "house"),
        ("memories", "SUMMER WITH NORA", "mountain"),
        ("flower", "", "emblem"),
    ]
    font = ImageFont.load_default(size=26)
    for index, (alias, lettering, style) in enumerate(designs):
        bg = (230 - 6 * index, 225 + index, 242 - 4 * index)
        image = Image.new("RGBA", (440, 320), (*bg, 0 if alias == "monogram" else 255))
        draw = ImageDraw.Draw(image)
        ink = (26, 42 + 3 * index, 71, 255)
        color = (194, 76 + 6 * index, 85 + 2 * index, 255)
        draw.rounded_rectangle((25, 25, 415, 295), 22, outline=ink, width=4)
        if style == "mountain":
            draw.polygon([(48, 228), (157, 75), (220, 165), (290, 65), (390, 228)], fill=ink)
        elif style == "pattern":
            for x in range(55, 390, 48):
                for y in range(55, 265, 48):
                    draw.polygon([(x, y + 16), (x + 16, y), (x + 32, y + 16), (x + 16, y + 32)], fill=color)
        elif style in ("jersey", "house"):
            draw.polygon([(100, 127), (220, 65), (340, 127), (300, 127), (300, 224),
                          (140, 224), (140, 127)], fill=color, outline=ink)
        else:
            for offset in (-60, 0, 60):
                draw.ellipse((170 + offset, 75, 270 + offset, 195), fill=color, outline=ink, width=3)
        if lettering:
            draw.text((220, 260), lettering, font=font, fill=ink, anchor="mm")
        with io.BytesIO() as out:
            image.save(out, format="PNG")
            save(alias, alias + ".png", out.getvalue(), "image/png")
    save("corrupt", "corrupt.bin", b"\x89PNG\r\n\x1a\nG1b synthetic corrupt PNG", "image/png")
    save("nonmedia", "nonmedia.bin", b"<html>synthetic non-media response</html>", "application/octet-stream")
    with Image.open(root / "mountain.png") as page, io.BytesIO() as out:
        rgb = page.convert("RGB")
        fixed_date = struct_time((2026, 1, 1, 0, 0, 0, 3, 1, 0))
        rgb.save(out, format="PDF", save_all=True, append_images=[rgb.copy() for _ in range(5)],
                 creationDate=fixed_date, modDate=fixed_date)
        save("multipage", "multipage.pdf", out.getvalue(), "application/pdf")

    scenarios = [(alias, alias, "") for alias, _, _ in designs if alias not in ("mockup", "flower")]
    scenarios += [
        ("mixed_art", "pattern | couple | pattern", ""),
        ("two_fixed", "space | multipage", ""),
        ("thumbnail_only", "", "mockup"),
        ("thumbnail_after_corrupt", "corrupt", "birthday"),
        ("thumbnail_after_missing", "missing", "flower"),
        ("mixed_decode_error", "corrupt | monogram", "mockup"),
        ("shared_pixels_design", "mockup", ""),
        ("all_missing", "missing", "missing"),
        ("all_invalid", "corrupt | nonmedia", ""),
        ("no_media", "", ""),
    ]
    rows = [dict(provider="synthetic", title=case.replace("_", " "), product_type="print",
                 size="standard", thumbnail=thumb, designs=design)
            for case, design, thumb in scenarios]
    return freeze({"scope": "synthetic", "assets": assets, "rows": rows}, root)
