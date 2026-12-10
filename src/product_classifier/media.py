"""Legacy HTTP, decode, and per-row artwork acquisition."""

import io
import random
import threading
import time

from .config import V1Config

# Customer media is untrusted. Only these Pillow decoders may open it: the web and print formats the data uses (JPEG
# covers multi-picture MPO). This removes the legacy decoders (EPS, PSD, TGA, PCX, WMF, ...), which never appear in
# the data, from reach. It does not fix advisories in the allowed decoders. Pixels of the allowed formats are unchanged.
IMAGE_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "AVIF")


def image_formats():
    """The allowed formats this Pillow build can decode (``Image.open`` rejects an unknown format name)."""
    from PIL import Image

    Image.init()
    return tuple(name for name in IMAGE_FORMATS if name in Image.OPEN)


def split_urls(value):
    return list(dict.fromkeys(url.strip() for url in (value or "").split("|") if url.strip()))


class MediaLoader:
    def __init__(self, config: V1Config, *, session_factory=None, pdf=None, sleep=time.sleep,
                 jitter=random.random):
        self.config = config
        self._session_factory = session_factory
        self._pdf = pdf
        self._sleep = sleep
        self._jitter = jitter
        self._local = threading.local()

    def get_session(self):
        if not hasattr(self._local, "sess"):
            if self._session_factory is None:
                import requests

                session = requests.Session()
            else:
                session = self._session_factory()
            session.headers.update({
                "User-Agent": "Mozilla/5.0 (compatible; ProductClassifier/1.2)",
                "Accept": "image/avif,image/webp,image/*,application/pdf,*/*",
            })
            self._local.sess = session
        return self._local.sess

    def fetch_bytes(self, url):
        if not url.lower().startswith(("https://", "http://")):
            raise ValueError("Non-HTTP design URL (e.g. private Windows network path)")
        if "dropbox.com" in url and "dl=0" in url:
            url = url.replace("dl=0", "dl=1")
        errors = []
        for attempt in range(self.config.http_retries):
            try:
                with self.get_session().get(url, timeout=self.config.http_timeout, stream=True,
                                            allow_redirects=True) as response:
                    if response.status_code in (401, 403, 404, 410):
                        raise ValueError(f"HTTP {response.status_code}")
                    response.raise_for_status()
                    data = bytearray()
                    for block in response.iter_content(chunk_size=128 * 1024):
                        if block:
                            data.extend(block)
                            if len(data) > self.config.max_download_bytes:
                                raise ValueError(f"Download > {self.config.max_download_bytes // 1024 // 1024}MB")
                    payload = bytes(data)
                    if not payload:
                        raise ValueError("Empty response")
                    return payload, response.headers.get("Content-Type", "")
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {str(exc)[:160]}")
                if "HTTP 40" in errors[-1] or "Non-HTTP" in errors[-1]:
                    break
                if attempt < self.config.http_retries - 1:
                    self._sleep(min(1.5 * (attempt + 1), 4) + self._jitter() * 0.2)
        raise RuntimeError(" / ".join(errors))

    def image_to_rgb(self, img):
        from PIL import Image, ImageOps

        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            canvas.alpha_composite(rgba)
            img = canvas.convert("RGB")
        else:
            img = img.convert("RGB")
        img.thumbnail((self.config.max_image_side, self.config.max_image_side), Image.Resampling.LANCZOS)
        return img

    def bytes_to_images(self, data, content_type):
        from PIL import Image, ImageFile

        # Preserve the notebook's process-wide Pillow settings at first decode.
        Image.MAX_IMAGE_PIXELS = 180_000_000
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        if data[:5] == b"%PDF-" or "application/pdf" in content_type.lower():
            fitz = self._pdf
            if fitz is None:
                import fitz

            doc = fitz.open(stream=data, filetype="pdf")
            if doc.needs_pass:
                raise ValueError("Encrypted PDF")
            total_pages = len(doc)
            images = []
            for i in range(min(total_pages, self.config.max_pdf_pages)):
                page = doc.load_page(i)
                scale = min(2.0, self.config.max_image_side / max(page.rect.width, page.rect.height, 1))
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
                im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                images.append((self.image_to_rgb(im), i + 1))
            doc.close()
            if not images:
                raise ValueError("PDF without pages")
            return images, total_pages > self.config.max_pdf_pages, total_pages
        try:
            im = Image.open(io.BytesIO(data), formats=image_formats())
            return [(self.image_to_rgb(im), 1)], False, 1
        except Exception as exc:
            raise ValueError(f"Not a supported image/PDF ({content_type}): {exc}")

    def load_row(self, index, row):
        artworks, errors = [], []
        links = split_urls(row["designs"])
        for url in links:
            try:
                data, content_type = self.fetch_bytes(url)
                images, truncated, total_pages = self.bytes_to_images(data, content_type)
                for img, page in images:
                    artworks.append({"image": img, "url": url, "source": "design", "page": page,
                                     "pdf_pages": total_pages})
                if truncated:
                    errors.append(f"PDF truncated ({self.config.max_pdf_pages}/{total_pages} pages): {url[:120]}")
            except Exception as exc:
                errors.append(f"Design URL failed: {url[:120]} — {str(exc)[:180]}")
        if not artworks and row.get("thumbnail"):
            try:
                url = row["thumbnail"].strip()
                data, content_type = self.fetch_bytes(url)
                images, truncated, total_pages = self.bytes_to_images(data, content_type)
                for img, page in images:
                    artworks.append({"image": img, "url": url, "source": "thumbnail", "page": page,
                                     "pdf_pages": total_pages})
                if truncated:
                    errors.append("Thumbnail PDF truncated")
            except Exception as exc:
                errors.append(f"Thumbnail failed: {str(exc)[:200]}")
        return {"row_index": index, "artworks": artworks, "errors": errors, "design_url_count": len(links)}
