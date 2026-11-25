"""Generate unique synthetic product artwork without downloads."""

import base64
import csv
import io
import random
from pathlib import Path
from urllib.parse import urlsplit

from product_classifier.config import SOURCE_FIELDS

from verification.c04.benchmark import save

CASE_NAMES = ("graphic", "personal-text", "scene", "two-artworks", "thumbnail", "corrupt",
              "collage", "multipage", "empty")
MIME = {"png": "image/png", "jpg": "image/jpeg", "pdf": "application/pdf"}


def artwork(index, variant, kind, *, transparent=False):
    from PIL import Image, ImageDraw, ImageFont

    rng = random.Random(index * 8 + variant)
    width, height = ((608, 392), (550, 780), (960, 612), (1520, 960))[index % 4]
    mode = "RGBA" if transparent else "RGB"
    image = Image.new(mode, (width, height), (222, 229, 220, 85) if transparent else (222, 229, 220))
    draw = ImageDraw.Draw(image)
    colors = [(rng.randrange(20, 218), rng.randrange(20, 218), rng.randrange(20, 218))
              for _ in range(9)]
    if kind in ("scene", "collage", "multipage"):
        for y in range(height):
            draw.line((0, y, width, y), fill=(100 + 100 * y // height, 145 + 55 * y // height, 205))
        for offset in range(0, width, max(1, width // 5)):
            draw.polygon([(offset, height), (offset + width // 8, rng.randrange(height // 3, height)),
                          (offset + width // 2, height)], fill=colors[offset % len(colors)])
    else:
        for step, color in enumerate(colors):
            pad = (step + 1) * min(width, height) // 25
            draw.rounded_rectangle((pad, pad, width - pad, height - pad), radius=32, fill=color)
    captions = {"graphic": "MOUNTAIN TRAILS", "personal-text": f"THE RIVERA FAMILY • {1980 + index % 40}",
                "scene": "SUNDAY AT THE LAKE", "two-artworks": "CITY CYCLING CLUB",
                "thumbnail": "MILO • OUR ADVENTURE DOG", "collage": "THREE DAYS TOGETHER",
                "multipage": "WEEKEND TRAVEL PRINT"}
    if kind == "collage":
        for offset, color in enumerate(colors[:3]):
            x = width * (offset * 2 + 1) // 8
            draw.rectangle((x, height // 5, x + width // 5, height // 2), fill=color,
                           outline="white", width=8)
    label = f"{captions[kind]} {index + 1:03}/{variant + 1}"
    draw.rectangle((0, height * 3 // 4, width, height), fill=(24, 32, 44))
    draw.text((width // 20, height * 4 // 5), label, fill="white",
              font=ImageFont.load_default(size=max(14, width // 34)))
    return image


def encode(index, kind, ext, variant=0):
    image = artwork(index, variant, kind, transparent=ext == "png" and index % 2 == 0)
    output = io.BytesIO()
    if ext == "pdf":
        image.save(output, "PDF", save_all=True, append_images=[artwork(index, variant + 1, kind)],
                   resolution=96, title="Synthetic artwork", creationDate="D:20250101000000Z",
                   modDate="D:20250101000000Z")
    elif ext == "jpg":
        image.save(output, "JPEG", quality=89)
    else:
        image.save(output, "PNG")
    return output.getvalue()


def product(index, kind, designs="", thumbnail=""):
    return dict(zip(SOURCE_FIELDS, ("C06 Synthetic", f"{kind} print {index + 1:03}",
                                   ("Poster", "T-shirt", "Mug")[index % 3],
                                   ("S", "M", "L")[index % 3], thumbnail, designs)))


def freeze(path, row_count):
    if not 72 <= row_count <= 144:
        raise ValueError("Choose 72–144 synthetic rows")
    if path.exists():
        raise FileExistsError("Choose a fresh snapshot path")
    assets, rows = {}, []

    def add(index, kind, ext, variant=0):
        alias = f"https://c06.invalid/row-{index:03}-{variant}.{ext}"
        assets[alias] = [base64.b64encode(encode(index, kind, ext, variant)).decode(), MIME[ext]]
        return alias

    for index in range(row_count):
        kind = CASE_NAMES[index % len(CASE_NAMES)]
        designs = thumbnail = ""
        if kind == "thumbnail":
            designs = f"https://c06.invalid/missing-{index:03}.jpg"
            thumbnail = add(index, kind, "png")
        elif kind == "corrupt":
            designs = f"https://c06.invalid/corrupt-{index:03}.png"
            assets[designs] = [base64.b64encode(f"bad synthetic image {index}".encode()).decode(), "image/png"]
        elif kind == "two-artworks":
            designs = "|".join((add(index, kind, "png"), add(index, kind, "jpg", 1)))
        elif kind == "multipage":
            designs = add(index, kind, "pdf")
        elif kind != "empty":
            designs = add(index, kind, "png" if index % 2 == 0 else "jpg")
        rows.append(product(index, kind, designs, thumbnail))
    save(path, {"scope": "synthetic", "rows": rows, "assets": assets})


def make_smoke(folder, base_url):
    """Write upload-ready synthetic images and CSV locally without a network call."""
    url = urlsplit(base_url)
    if (url.scheme != "https" or not url.hostname or url.netloc != url.hostname
            or url.query or url.fragment or url.hostname.endswith(".invalid")):
        raise ValueError("Use the approved HTTPS directory URL without credentials, port or query")
    folder = Path(folder)
    media = folder / "media"
    media.mkdir(parents=True, exist_ok=False)
    rows = []
    for index, kind in enumerate(("graphic", "personal-text", "scene", "two-artworks", "thumbnail", "empty")):
        links = []
        if kind != "empty":
            for variant in range(2 if kind == "two-artworks" else 1):
                name = f"c06-smoke-{index + 1}-{variant + 1}.png"
                (media / name).write_bytes(encode(index, kind, "png", variant))
                links.append(f"{base_url.rstrip('/')}/{name}")
        rows.append(product(index, kind, "|".join(links) if kind != "thumbnail" else "",
                            links[0] if kind == "thumbnail" else ""))
    with (folder / "products.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=SOURCE_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return folder / "products.csv"
