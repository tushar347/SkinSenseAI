"""Upload validation.

A declared ``Content-Type`` is a claim by the client, not evidence. These helpers
identify an upload from its magic bytes, so a file renamed to ``.png`` is
rejected rather than decoded. Storage keys are derived from the sniffed type, so
a hostile filename never reaches the filesystem.
"""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

ALLOWED_CONTENT_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})

# (magic prefix, content type, canonical suffix)
_SIGNATURES: tuple[tuple[bytes, str, str], ...] = (
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
)


@dataclass(frozen=True)
class SniffedImage:
    content_type: str
    suffix: str


def sniff_image(data: bytes) -> SniffedImage | None:
    """Identify an image from its magic bytes, or return None if unsupported.

    WebP is a RIFF container, so its signature is split across two offsets.
    """
    for prefix, content_type, suffix in _SIGNATURES:
        if data.startswith(prefix):
            return SniffedImage(content_type=content_type, suffix=suffix)
    if len(data) >= 12 and data[0:4] == b"RIFF" and data[8:12] == b"WEBP":
        return SniffedImage(content_type="image/webp", suffix=".webp")
    return None


def safe_storage_key(data: bytes, filename: str | None) -> str:
    """Return a safe suffix for a stored image, derived from the sniffed type.

    The client filename is ignored: it is attacker-controlled and could contain
    path separators, traversal sequences or a misleading extension.
    """
    sniffed = sniff_image(data)
    return sniffed.suffix if sniffed else ".bin"


def decode_dimensions(data: bytes) -> tuple[int, int] | None:
    """Return ``(width, height)`` without fully decoding the image."""
    from PIL import Image

    try:
        with Image.open(BytesIO(data)) as image:
            return image.size
    except Exception:
        return None


def is_within_size_limit(data: bytes, limit: int) -> bool:
    return len(data) <= limit


def normalise_filename(filename: str | None) -> str:
    """Keep only a basename, for logging and messages. Never used as a path."""
    if not filename:
        return ""
    return Path(filename).name[:120]
