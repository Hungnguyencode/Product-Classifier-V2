import csv
import hashlib
import io
import json
import struct
import subprocess
import sys
import threading
import zlib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image, ImageFile, ImageOps

from product_classifier.config import V1Config
from product_classifier.dataset import load_dataset, row_signature
from product_classifier.media import MediaLoader, split_urls
from product_classifier.notebook_assets import load_embedded_dataset
from tests.fixtures.synthetic.generator import generate_all, make_minimal_pdf

from .oracle import PRIVATE, ROOT, SOURCES, run_cell

FIELDS = ["provider", "title", "product_type", "size", "thumbnail", "designs"]


def test_package_imports_with_standard_library_only():
    command = (
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from product_classifier import Dataset, V1Classifier, V1Config, load_dataset, run_v1\n"
        "assert not {'torch', 'transformers', 'PIL', 'cv2', 'fitz', 'requests', 'rapidocr'} & set(sys.modules)\n"
    )
    subprocess.run([sys.executable, "-I", "-S", "-c", command, str(ROOT / "src")], check=True)


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("a01")
    return {key: root / info["rel_path"] for key, info in generate_all(root).items()}


def test_config_defaults():
    expected = run_cell("M", 5, {"Path": Mock(), "hashlib": hashlib, "Image": Mock(), "ImageFile": Mock()},
                        first=11, omit_lines=(19, 20, 36))
    cfg = V1Config()
    assert [getattr(cfg, name) for name in cfg.__dataclass_fields__] == [
        expected[name] for name in (
            "NUM_DOWNLOAD_WORKERS", "PREFETCH_ROWS", "CHECKPOINT_EVERY", "HTTP_TIMEOUT", "HTTP_RETRIES",
            "MAX_DOWNLOAD_BYTES", "MAX_PDF_PAGES", "MAX_IMAGE_SIDE", "QWEN_IMAGE_SIDE", "MIN_ACCEPT_CONFIDENCE",
        )
    ]
    assert cfg.run_signature == expected["RUN_SIGNATURE"]


@pytest.mark.parametrize("max_rows", [None, 2, -1])
def test_dataset_matches_verified_loader(corpus, max_rows):
    path = corpus["input_csv_semicolon_bom"]
    ref = run_cell("M", 7, dict(SOURCE_PATH=path, SOURCE_FIELDS=FIELDS, csv=csv, hashlib=hashlib,
                               json=json, MAX_ROWS=max_rows), first=3506, last=3515)
    got = load_dataset(path, max_rows=max_rows)
    assert (got.source_path, got.all_rows, got.rows, got.dataset_hash) == (
        ref["SOURCE_PATH"], ref["ALL_ROWS"], ref["ROWS"], ref["DATASET_HASH"],
    )
    assert list(map(row_signature, got.all_rows)) == list(map(ref["row_signature"], ref["ALL_ROWS"]))


@pytest.mark.parametrize("content", ["", "provider;title\nP;T\n", ",".join(FIELDS) + "\n",
                                     ";".join(FIELDS) + "\n"])
def test_invalid_schema_matches_loader(tmp_path, content):
    path = tmp_path / "bad.csv"
    path.write_text(content, encoding="utf-8-sig")
    with pytest.raises(AssertionError) as source:
        run_cell("M", 7, dict(SOURCE_PATH=path, SOURCE_FIELDS=FIELDS, csv=csv, hashlib=hashlib,
                              json=json, MAX_ROWS=None), first=3506, last=3515)
    with pytest.raises(AssertionError) as output:
        load_dataset(path)
    assert str(output.value) == str(source.value)


def test_missing_input_matches_notebook(tmp_path):
    path = tmp_path / "missing.csv"
    with pytest.raises(FileNotFoundError) as source:
        run_cell("M", 7, dict(INPUT_CSV=path, Path=Path), first=3497, last=3504)
    with pytest.raises(FileNotFoundError) as actual:
        load_dataset(path)
    assert str(actual.value) == str(source.value)


@pytest.mark.parametrize("alias", ["M", "R"])
def test_embedded_dataset_reads_without_writing_private_data(alias):
    source = PRIVATE / "merged_designs_02-11-26.csv"
    got = load_embedded_dataset(PRIVATE / SOURCES[alias][0], max_rows=1)
    if got.dataset_hash != hashlib.sha256(source.read_bytes()).hexdigest():
        pytest.fail("Embedded dataset differs from the supplied CSV")
    assert got.source_path.name == source.name
    assert len(got.rows) == 1 and got.rows[0] is got.all_rows[0]


def reference_media(cfg, *, pdf=None, session_factory=None, sleep=None):
    Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES = 180_000_000, True
    return run_cell("M", 13, dict(
        Image=Image, ImageOps=ImageOps, fitz=pdf, io=io, threading=threading,
        requests=SimpleNamespace(Session=session_factory), HTTP_TIMEOUT=cfg.http_timeout,
        HTTP_RETRIES=cfg.http_retries, MAX_DOWNLOAD_BYTES=cfg.max_download_bytes,
        MAX_PDF_PAGES=cfg.max_pdf_pages, MAX_IMAGE_SIDE=cfg.max_image_side,
        time=SimpleNamespace(sleep=sleep), random=SimpleNamespace(random=lambda: 0.125),
    ))


class Response:
    headers = {"Content-Type": "image/test"}

    def __init__(self, status, blocks):
        self.status_code = status
        self.blocks = blocks
        self.chunk_size = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise OSError(f"{self.status_code} synthetic response")

    def iter_content(self, *, chunk_size):
        self.chunk_size = chunk_size
        yield from self.blocks


def outcome(fn, *args):
    try:
        return ("return", fn(*args))
    except Exception as exc:
        return (type(exc), str(exc))


@pytest.mark.parametrize("url,status,blocks", [
    ("https://dropbox.com/c02.invalid?dl=0", 200, (b"ab", b"", b"c")),
    ("https://provider.invalid/auth", 401, ()), ("https://provider.invalid/access", 403, ()),
    ("https://provider.invalid/missing", 404, ()), ("https://provider.invalid/gone", 410, ()),
    ("https://provider.invalid/error", 503, ()), ("https://provider.invalid/timeout", None, ()),
    ("https://provider.invalid/empty", 200, ()), ("https://provider.invalid/large", 200, (b"large",)),
    ("//synthetic.invalid/file", 200, (b"ok",)),
])
def test_fetch_call_trace_and_errors(url, status, blocks):
    cfg = replace(V1Config(), max_download_bytes=4)

    def setup():
        response = Response(status, blocks)
        get = Mock(return_value=response) if status is not None else Mock(side_effect=TimeoutError("test timeout"))
        session = SimpleNamespace(get=get, headers={})
        return response, Mock(return_value=session), Mock()

    ref_response, ref_factory, ref_sleep = setup()
    got_response, got_factory, got_sleep = setup()
    ref = reference_media(cfg, session_factory=ref_factory, sleep=ref_sleep)
    got = MediaLoader(cfg, session_factory=got_factory, sleep=got_sleep, jitter=lambda: 0.125)
    assert outcome(got.fetch_bytes, url) == outcome(ref["fetch_bytes"], url)
    assert got_factory.call_args_list == ref_factory.call_args_list
    assert got_factory.return_value.get.call_args_list == ref_factory.return_value.get.call_args_list
    assert got_factory.return_value.headers == ref_factory.return_value.headers
    assert got_response.chunk_size == ref_response.chunk_size
    assert got_sleep.call_args_list == ref_sleep.call_args_list


def pixels(img):
    return img.mode, img.size, img.tobytes()


def decoded(result):
    images, truncated, total = result
    return [(pixels(img), page) for img, page in images], truncated, total


@pytest.mark.parametrize("key", ["media_png_rgba_alpha", "media_png_rgb"])
def test_real_png_decode(corpus, key):
    data = corpus[key].read_bytes()
    cfg = replace(V1Config(), max_image_side=7)
    assert decoded(MediaLoader(cfg).bytes_to_images(data, "image/png")) == decoded(
        reference_media(cfg)["bytes_to_images"](data, "image/png")
    )


def test_exif_and_corrupt_media():
    cfg = V1Config()
    with io.BytesIO() as stream:
        img = Image.new("RGB", (13, 5), "cyan")
        exif = img.getexif()
        exif[274] = 6
        img.save(stream, "JPEG", exif=exif)
        data = stream.getvalue()
    media = MediaLoader(cfg)
    ref = reference_media(cfg)
    assert decoded(media.bytes_to_images(data, "image/jpeg")) == decoded(ref["bytes_to_images"](data, "image/jpeg"))
    assert outcome(media.bytes_to_images, b"broken", "text/html")[0] is ValueError
    # Pillow's diagnostic can include the identity of a fresh BytesIO. Compare its stable prefix.
    def normalized(error):
        return error[0], error[1].split(" at 0x")[0]
    assert normalized(outcome(media.bytes_to_images, b"broken", "text/html")) == normalized(
        outcome(ref["bytes_to_images"], b"broken", "text/html")
    )


def test_png_pixel_limit_without_allocating_bitmap():
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    # The declared dimensions exceed Pillow's error threshold. No pixel data needs decoding.
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 20_000, 20_000, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", b"placeholder") + chunk(b"IEND", b""))
    cfg = V1Config()
    expected = outcome(reference_media(cfg)["bytes_to_images"], data, "image/png")
    actual = outcome(MediaLoader(cfg).bytes_to_images, data, "image/png")
    assert actual == expected
    assert actual[0] is ValueError and "pixels" in actual[1]


@pytest.mark.parametrize("pages,encrypted,use_mime", [(7, False, False), (0, False, True), (2, True, False)])
def test_pdf_render_contract_stub(pages, encrypted, use_mime):
    cfg = V1Config()
    content = b"bytes" if use_mime else b"%PDF-synthetic"
    mime = "application/pdf; x=1" if use_mime else "application/octet-stream"

    def setup():
        render = Mock(return_value=SimpleNamespace(width=3, height=2, samples=b"\x12\x34\x56" * 6))
        doc = Mock(needs_pass=encrypted)
        doc.__len__ = Mock(return_value=pages)
        doc.load_page.return_value = SimpleNamespace(rect=SimpleNamespace(width=2400, height=480), get_pixmap=render)
        return SimpleNamespace(open=Mock(return_value=doc), Matrix=Mock(side_effect=lambda x, y: (x, y)),
                               csRGB="stub RGB"), doc, render

    ref_pdf, ref_doc, ref_render = setup()
    got_pdf, got_doc, got_render = setup()
    expected = reference_media(cfg, pdf=ref_pdf)["bytes_to_images"]
    actual = MediaLoader(cfg, pdf=got_pdf).bytes_to_images
    assert outcome(lambda: decoded(actual(content, mime))) == outcome(lambda: decoded(expected(content, mime)))
    for got, ref in ((got_pdf.open, ref_pdf.open), (got_pdf.Matrix, ref_pdf.Matrix),
                     (got_doc.load_page, ref_doc.load_page), (got_render, ref_render), (got_doc.close, ref_doc.close)):
        assert got.call_args_list == ref.call_args_list


def test_real_pymupdf_render_if_installed():
    pdf = pytest.importorskip("fitz", reason="PyMuPDF is absent from the offline host")
    data = make_minimal_pdf(7)
    cfg = V1Config()
    got = MediaLoader(cfg).bytes_to_images(data, "application/octet-stream")
    expected = reference_media(cfg, pdf=pdf)["bytes_to_images"](data, "application/octet-stream")
    assert decoded(got) == decoded(expected)


@pytest.mark.parametrize("valid_design", [True, False])
def test_media_order_and_thumbnail_fallback(valid_design):
    cfg = V1Config()
    row = {"designs": " broken | broken | design ", "thumbnail": " thumb "}

    def fetch(url):
        if url == "broken" or (url == "design" and not valid_design):
            raise TimeoutError("synthetic failure")
        return b"synthetic", "image/test"

    def decode(*args):
        return [(Image.new("RGB", (2, 1), "white"), 1)], True, 7

    got = MediaLoader(cfg)
    got.fetch_bytes, got.bytes_to_images = Mock(side_effect=fetch), Mock(side_effect=decode)
    ref = reference_media(cfg)
    ref.update(fetch_bytes=Mock(side_effect=fetch), bytes_to_images=Mock(side_effect=decode))

    def normalize(result):
        return dict(result, artworks=[dict(art, image=pixels(art["image"])) for art in result["artworks"]])

    assert split_urls(row["designs"]) == ref["split_urls"](row["designs"])
    assert normalize(got.load_row(0, row)) == normalize(ref["load_row_artworks"](0, row))
    assert got.fetch_bytes.call_args_list == ref["fetch_bytes"].call_args_list
    assert got.bytes_to_images.call_args_list == ref["bytes_to_images"].call_args_list
