"""Defaults shared by Main and Resume, with the original limited fingerprint."""

from dataclasses import dataclass
from hashlib import sha256

MODEL_ID = "Qwen/Qwen3.5-4B"
CLIP_ID = "openai/clip-vit-base-patch32"
PIPELINE_VERSION = "personalized-fixed-multivision-v1.2"
SOURCE_FIELDS = ["provider", "title", "product_type", "size", "thumbnail", "designs"]


@dataclass(frozen=True)
class V1Config:
    download_workers: int = 4
    prefetch_rows: int = 8
    checkpoint_every: int = 20
    http_timeout: tuple[int, int] = (10, 35)
    http_retries: int = 3
    max_download_bytes: int = 30 * 1024 * 1024
    max_pdf_pages: int = 5
    max_image_side: int = 1400
    qwen_image_side: int = 768
    min_accept_confidence: float = 0.76

    @property
    def run_signature(self) -> str:
        material = PIPELINE_VERSION + MODEL_ID + CLIP_ID + str(self.max_pdf_pages)
        return sha256(material.encode()).hexdigest()[:16]
