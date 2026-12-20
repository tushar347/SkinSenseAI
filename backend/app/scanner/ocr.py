"""Backwards-compatible entry point. The real logic lives in `ocr_service`.

`extract_text` keeps its old `(text, provider)` shape so any caller written
against it still works, but it now routes through the adapter resolver, which
means it reports *why* a read produced nothing instead of collapsing every
failure into an empty string.

New code should call `ocr_service.read_text` directly: the `(text, provider)`
pair cannot carry the difference between "no reader is installed", "the reader
is installed and failed", and "the reader is a development mock", and those
three need different handling.
"""

from __future__ import annotations

from backend.app.core.config import get_settings
from backend.app.scanner.ocr_service import read_text

__all__ = ["extract_text"]


def extract_text(image_bytes: bytes) -> tuple[str, str]:
    """Return `(text, provider)`.

    `provider` is the adapter name, `"mock"`, or `"none"` when no reader is
    installed. Use `read_text` when the status matters.
    """
    result = read_text(image_bytes, get_settings())
    return result.text, result.provider
