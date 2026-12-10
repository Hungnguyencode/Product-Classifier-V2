"""Only the allowed Pillow decoders open customer media, in the normal and the Recovery path."""
import io

import pytest
from PIL import Image, UnidentifiedImageError

from product_classifier.config import V1Config
from product_classifier.media import IMAGE_FORMATS, MediaLoader, image_formats


def encoded(fmt, mode="RGB", **options):
    stream = io.BytesIO()
    Image.new(mode, (6, 4), (200, 30, 90)[:len(mode)] if mode != "P" else 3).save(stream, fmt, **options)
    return stream.getvalue()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF"])
def test_allowed_formats_decode_exactly_as_before(fmt):
    data = encoded(fmt)
    media = MediaLoader(V1Config())
    [(image, page)], truncated, pages = media.bytes_to_images(data, "image/x")
    reference = media.image_to_rgb(Image.open(io.BytesIO(data)))  # The decode without any restriction.
    assert image.tobytes() == reference.tobytes() and (page, truncated, pages) == (1, False, 1)


def test_multi_picture_jpeg_still_opens_through_the_jpeg_decoder():
    stream = io.BytesIO()
    Image.new("RGB", (6, 4), "red").save(stream, "MPO", save_all=True, append_images=[Image.new("RGB", (6, 4))])
    [(image, _)], _, _ = MediaLoader(V1Config()).bytes_to_images(stream.getvalue(), "image/jpeg")
    assert image.size == (6, 4)


@pytest.mark.parametrize("fmt,mode", [("TGA", "RGB"), ("PCX", "RGB"), ("PPM", "RGB"), ("SGI", "RGB"),
                                      ("XBM", "1"), ("IM", "RGB"), ("DDS", "RGBA")])
def test_other_decoders_are_refused(fmt, mode):
    data = encoded(fmt, mode)
    assert Image.open(io.BytesIO(data)).format == fmt  # Pillow itself would decode it.
    with pytest.raises(ValueError, match="Not a supported image"):
        MediaLoader(V1Config()).bytes_to_images(data, "image/x")


def test_the_list_only_names_decoders_this_build_has():
    assert set(image_formats()) <= set(IMAGE_FORMATS) and {"JPEG", "PNG", "WEBP", "GIF", "TIFF"} <= set(image_formats())


def test_recovery_decoder_refuses_other_formats(tmp_path):
    source = (tmp_path / "x.tga")
    source.write_bytes(encoded("TGA"))
    decoder = _recovery_decoder()
    with pytest.raises(UnidentifiedImageError):  # The download path turns it into DECODE_ERROR.
        decoder._decode_file(source, "image/x-tga")
    png = tmp_path / "x.png"
    png.write_bytes(encoded("PNG"))
    [(image, _)], _, _ = decoder._decode_file(png, "image/png")
    assert image.size == (6, 4)


def _recovery_decoder():
    from product_classifier import production_recovery

    owner = next(cls for cls in vars(production_recovery).values()
                 if isinstance(cls, type) and "_decode_file" in vars(cls))
    decoder = owner.__new__(owner)
    decoder.media = MediaLoader(V1Config())
    return decoder
