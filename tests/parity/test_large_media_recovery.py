import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from PIL import Image

from product_classifier import production_media, production_recovery
from product_classifier.linux_worker import validate_attempt
from product_classifier.production import LEGACY_WORKER_BUNDLE_SHA256
from product_classifier.production_recovery import RecoveryMedia
from tests.parity.test_modal_background import background
from tests.parity.test_production_backend import HOST


def jpeg(size=(64, 32)):
    data = io.BytesIO()
    Image.new("RGB", size, "teal").save(data, "JPEG")
    return data.getvalue()


def serve(monkeypatch, body, *, headers=None, status=200, fail=False):
    reads = []
    hits = []
    headers = {} if headers is None else headers

    class Response(io.BytesIO):
        def getheader(self, name, default=""):
            return headers.get(name, default)

        def read1(self, size):
            reads.append(size)
            if fail:
                raise TimeoutError("private debug value")
            return super().read1(size)

    def connect(host, **kwargs):
        response = Response(body)
        response.status = status
        hits.append(host)
        return SimpleNamespace(request=lambda *a, **kw: None, getresponse=lambda: response,
                               close=response.close)

    monkeypatch.setattr(production_media, "_PublicHTTPS", connect)
    return hits, reads


def test_oversized_design_streamed_on_recovery_and_merged_by_row_identity(
        background, monkeypatch, tmp_path, capsys):
    b = background
    # A valid JPEG body above the regular worker's 30 MiB cap.
    data = jpeg() + b"\0" * (31 * 1024 * 1024)
    original_fetch = production_media.ApprovedMedia.fetch

    def fetch(self, url):
        if "/large?" in url:
            raise production_media.MediaResponseError("too_large", "fixture-only")
        return original_fetch(self, url)

    monkeypatch.setattr(production_media.ApprovedMedia, "fetch", fetch)
    hits, reads = serve(monkeypatch, data, headers={"Content-Type": "image/jpeg", "Content-Length": str(len(data))})
    monkeypatch.setattr(production_recovery.tempfile, "tempdir", str(tmp_path))
    rows = [b.rows[0], dict(b.rows[1], designs=f"https://{HOST}/large?fixture=secret-value")]
    job = b.backend.prepare_rows(rows)
    queued = b.backend.submit()
    request = json.loads((b.sdk.volume.root / job["job_id"] / "a1/attempt.json").read_bytes())
    payload = (b.backend.root / "input.json").read_bytes()
    validate_attempt(request, payload, b.backend.admin, target="modal")
    legacy = next(iter(LEGACY_WORKER_BUNDLE_SHA256.values()))
    with pytest.raises(ValueError, match="fingerprint"):
        validate_attempt(dict(request, bundle_sha256=legacy), payload, b.backend.admin, target="modal")
    b.execute(b.sdk.calls[queued["modal_call_id"]])
    b.backend.poll()
    result = b.backend.fetch_results()["result"]
    final = b.backend.results()
    with ZipFile(b.sdk.volume.root / job["job_id"] / "background/initial.zip") as source:
        original = json.loads(source.read("rows.json"))
    assert original[0] == final[0] and original[1]["classification"] is None
    assert final[1]["row_index"] == 1 and final[1]["classification"] == "FIX"
    assert result["recovered"] == result["recovery_processed"] == 1
    assert hits == [HOST] and sum(min(chunk, len(data)) for chunk in reads) >= len(data)
    assert max(reads) == production_recovery.STREAM_CHUNK
    assert not list(tmp_path.glob("c05-large-media-*"))
    log = capsys.readouterr().out
    assert "BYTE_LIMIT" in log and '"streamed": true' in log and "secret-value" not in log


@pytest.mark.parametrize(("headers", "status", "fail", "body", "code", "read"),
                         [({"Content-Length": "146800641"}, 200, False, b"", "BYTE_LIMIT", False),
                          ({}, 200, False, b"123456789", "BYTE_LIMIT", True),
                          ({}, 403, False, b"", "HTTP_ACCESS_DENIED", False),
                          ({}, 404, False, b"", "HTTP_UNAVAILABLE", False),
                          ({}, 200, True, b"unreadable", "FETCH_TIMEOUT", True),
                          ({}, 200, False, b"bad jpeg", "DECODE_ERROR", True),
                          ({"Content-Type": "text/html"}, 200, False, b"", "DECODE_NOT_MEDIA", False)])
def test_stream_bounds_cleanup_and_sanitized_errors(
        monkeypatch, tmp_path, capsys, headers, status, fail, body, code, read):
    _, reads = serve(monkeypatch, body, headers=headers, status=status, fail=fail)
    monkeypatch.setattr(production_recovery, "LARGE_BYTE_LIMIT", 8)
    monkeypatch.setattr(production_recovery.tempfile, "tempdir", str(tmp_path))
    url = f"https://{HOST}/image?private=fixture-secret"
    ref = production_recovery.sha256(url.encode())
    media = RecoveryMedia((HOST,), retry_sources=[(ref,)], large_sources=[(ref,)],
                          source_indices=[37], sleep=lambda _: None)
    output = media.load_row(0, {"designs": url, "thumbnail": ""})
    assert not output["artworks"] and bool(reads) is read
    assert not list(tmp_path.glob("c05-large-media-*"))
    log = capsys.readouterr().out
    assert code in log and '"row_index": 37' in log and "fixture-secret" not in log


def test_large_stream_revalidates_redirect_before_connecting(monkeypatch, capsys):
    hits, reads = serve(monkeypatch, b"", headers={"Location": "https://127.0.0.1/source"}, status=302)
    url = f"https://{HOST}/design"
    ref = production_recovery.sha256(url.encode())
    media = RecoveryMedia((HOST,), retry_sources=[(ref,)], large_sources=[(ref,)])
    assert not media.load_row(0, {"designs": url, "thumbnail": ""})["artworks"]
    assert hits == [HOST] and not reads and "MEDIA_SCOPE_BLOCKED" in capsys.readouterr().out


def test_jpeg_draft_and_nonjpeg_cap(tmp_path, monkeypatch):
    media = RecoveryMedia((HOST,))
    path = tmp_path / "image"
    path.write_bytes(jpeg((3000, 3000)))
    monkeypatch.setattr(production_recovery, "DECODE_PIXELS", 3_000_000)
    pages, _, _ = media._decode_file(path, "image/jpeg")
    assert pages[0][0].size == (1400, 1400)
    Image.new("RGB", (1800, 1800)).save(path, "PNG")
    with pytest.raises(production_recovery.DecodeLimit, match="IMAGE_DECODE_PIXEL_LIMIT"):
        media._decode_file(path, "image/png")
    monkeypatch.setattr(production_recovery, "SOURCE_PIXELS", 1_000_000)
    with pytest.raises(production_recovery.DecodeLimit, match="IMAGE_SOURCE_PIXEL_LIMIT"):
        media._decode_file(path, "image/png")


def test_print_size_png_above_old_cap_decodes_like_v1(tmp_path):
    # V1 Final Recovery decoded non-JPEG up to 120 million pixels; >30 MiB print PNGs are typically 27-45 million.
    assert production_recovery.DECODE_PIXELS == 120_000_000
    path = tmp_path / "print.png"
    Image.new("RGB", (4500, 6000), "teal").save(path, "PNG", compress_level=1)  # 27 million > old 24 million cap
    pages, truncated, count = RecoveryMedia((HOST,))._decode_file(path, "image/png")
    assert pages[0][0].size == (1050, 1400) and pages[0][0].mode == "RGB" and not truncated and count == 1


@pytest.mark.parametrize("mode", ["RGBA", "P"])
def test_large_nonjpeg_is_reduced_before_rgb_conversion_with_v2_white_matte(tmp_path, mode):
    media = RecoveryMedia((HOST,))
    source = Image.new("RGBA", (2800, 1400), (0, 0, 0, 0))
    source.paste((200, 30, 30, 255), (0, 0, 1400, 1400))
    if mode == "P":
        source = source.convert("P")
        source.info["transparency"] = source.getpixel((2799, 0))
    path = tmp_path / "alpha.png"
    source.save(path, "PNG", **({"transparency": source.info["transparency"]} if mode == "P" else {}))
    image = media._decode_file(path, "image/png")[0][0][0]
    with Image.open(path) as full:
        expected = media.media.image_to_rgb(full)  # Previous full-size order: matte first, then shrink.
    assert image.size == expected.size == (1400, 700) and image.mode == "RGB"
    assert image.getpixel((350, 350)) == (200, 30, 30) and image.getpixel((1050, 350)) == (255, 255, 255)
    from PIL import ImageChops, ImageStat

    assert max(ImageStat.Stat(ImageChops.difference(image, expected)).mean) < 1


def test_pdf_renders_only_four_bounded_pages(tmp_path):
    import fitz

    path = tmp_path / "large.pdf"
    with fitz.open() as document:
        for _ in range(5):
            document.new_page(width=2000, height=1000)
        document.save(path)
    media = RecoveryMedia((HOST,))
    pages, truncated, count = media._decode_file(path, "application/pdf")
    assert [number for _, number in pages] == [1, 2, 3, 4]
    assert all(image.size == (1400, 700) for image, _ in pages)
    assert truncated and count == 5
