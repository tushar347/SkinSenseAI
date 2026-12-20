"""Which reader answers, and how an operator learns why one did not.

This is the only module that chooses an OCR reader. The route, the parser and
the tests all go through `read_text`, so "which reader answered" has exactly one
implementation.

## The resolution order

1. **A real reader that is installed.** PaddleOCR first, then pytesseract. The
   order is a preference, not a quality claim: PaddleOCR is better on the dense,
   rotated ingredient panels this feature exists to read, and it is the one the
   original code tried first.
2. **The mock, in development only.** `DEV_MOCK_AI=true` and `APP_ENV=development`
   are both required. The mock is a development convenience for exercising the
   pipeline; outside development there is no mock and the answer is
   `OCR_UNAVAILABLE`.
3. **`OCR_UNAVAILABLE`.** Reported with the reason, so a caller can say "install
   a reader" rather than "no text was found".

## Why a failed real reader does not fall through to the next one

If PaddleOCR is installed and its read raises, the resolver **stops**. It does
not quietly try tesseract and then the mock.

Falling through would mean a server with a broken PaddleOCR install reports
`ocr_provider: "tesseract"` — or worse, in development, `ocr_provider: "mock"` —
and an operator reading the logs would conclude the preferred reader is absent
when it is present and broken. A silent fallback hides the broken deployment
behind a reply that looks like a working one, which is the same substitution the
AI capabilities in this repository refuse.

## What `settings` is doing here

`read_text` takes the settings object as an argument rather than calling
`get_settings()` itself. `get_settings` is `lru_cache`d, so a test that needs a
different `dev_mock_ai` value would otherwise be reading the cached instance and
silently testing the wrong configuration.
"""

from __future__ import annotations

import logging

from backend.app.core.config import Settings
from backend.app.scanner.ocr_base import (
    OCR_MOCK,
    OCR_UNAVAILABLE,
    BaseOcrAdapter,
    MockOcrAdapter,
    OcrResult,
)
from backend.app.scanner.ocr_real import PaddleOcrAdapter, TesseractOcrAdapter

logger = logging.getLogger("skinsense.scanner.ocr")

__all__ = [
    "NO_READER_MESSAGE",
    "build_readers",
    "read_text",
]


NO_READER_MESSAGE = (
    "No OCR reader is installed on this server, so no text could be read from "
    "the photo. Install PaddleOCR or pytesseract to enable label reading."
)


def build_readers() -> tuple[BaseOcrAdapter, ...]:
    """The candidate real readers, in preference order.

    A function rather than a module constant so a test can substitute adapters
    without monkeypatching a module-level name that other tests also read.
    """
    return (PaddleOcrAdapter(), TesseractOcrAdapter())


def _unavailable(reason: str) -> OcrResult:
    return OcrResult(text="", provider="none", status=OCR_UNAVAILABLE, error=reason)


def read_text(
    image_bytes: bytes,
    settings: Settings,
    readers: tuple[BaseOcrAdapter, ...] | None = None,
) -> OcrResult:
    """Read text from one image, or report exactly why that was not possible.

    `readers` exists so a test can pass adapters whose `available()` and
    `read()` are both under the test's control. It defaults to the real pair,
    which on this repository's API image resolves to `OCR_UNAVAILABLE`.
    """
    candidates = build_readers() if readers is None else readers

    installed = [reader for reader in candidates if reader.available()]
    if installed:
        chosen = installed[0]
        result = chosen.read(image_bytes)
        if result.status == OCR_MOCK:
            # A real adapter that reports MOCK is a bug in the adapter, and
            # letting it through would put a mock label on a real read.
            raise RuntimeError(
                f"OCR adapter {chosen.name!r} reported a mock result; "
                "real adapters must never do that."
            )
        logger.info(
            "ocr read finished",
            extra={"provider": result.provider, "status": result.status, "chars": len(result.text)},
        )
        return result

    # No real reader is installed. The mock is a development-only stand-in for
    # the *pipeline*, never for a read: it returns no text, and its status says
    # MOCK so no caller can mistake the result for a real read.
    if settings.is_development and settings.dev_mock_ai:
        mock = MockOcrAdapter()
        return OcrResult(text="", provider=mock.name, status=OCR_MOCK)

    return _unavailable(NO_READER_MESSAGE)
