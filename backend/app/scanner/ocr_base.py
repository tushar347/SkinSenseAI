"""The OCR adapter boundary: one interface, three readers, and no silent fallback.

## Why this exists

`backend/app/scanner/ocr.py` used to be a two-level `try/except Exception` that
tried PaddleOCR, then pytesseract, then returned `("", "OCR_UNAVAILABLE")`. That
shape has three defects that matter more than the convenience it bought:

1. **A reader that raised was indistinguishable from a reader that was never
   installed.** Both produced empty text. A PaddleOCR install whose model
   download failed looked exactly like a server without PaddleOCR, so an
   operator debugging "the scanner returns nothing" had no way to tell which
   problem they had.
2. **`except Exception` swallowed real failures.** A corrupt image, a missing
   shared library and a genuine bug in the library all collapsed to the same
   empty string.
3. **The status said nothing about which reader answered.** The route reported
   `ocr_provider`, but only as the name of whichever branch did not raise.

## What replaced it

`BaseOcrAdapter` with an `available()` check that is separate from `read()`. A
reader that is not installed is *unavailable* — a state the resolver reports
honestly. A reader that is installed and then fails is a *failure*, and the
failure is carried in `OcrResult.error` rather than erased, because the caller
must be able to say "the reader is installed and it broke" instead of "there is
no text".

The mock adapter exists for the same reason every other adapter in this
repository has one: so the parser, the route and the tests can be exercised
without a 500 MB OCR model. **A mock OCR result is labelled `MOCK` in the
result itself**, not only in the provider name, because a label the caller
cannot forget is the one that survives being passed around a codebase.

## The rule this module must not break

**No adapter may return text it did not read from the bytes it was given.** A
mock that invented plausible ingredient text would let an unreviewed ingredient
list reach the suitability engine (M3.7) and come back as an "Avoid" verdict on
a product the user never owned. `MockOcrAdapter` therefore reads nothing and
returns no text: it reports that it is a mock, and the parser is expected to
produce an empty result from it.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass

logger = logging.getLogger("skinsense.scanner.ocr")

__all__ = [
    "BaseOcrAdapter",
    "MockOcrAdapter",
    "OcrResult",
    "OCR_UNAVAILABLE",
    "OCR_MOCK",
    "OCR_OK",
    "OCR_FAILED",
]


# Terminal states of a read. `OCR_UNAVAILABLE` and `OCR_FAILED` are kept
# separate on purpose: one means "install the reader", the other means "the
# reader is installed and this read did not work", and an operator needs to
# know which.
OCR_UNAVAILABLE = "OCR_UNAVAILABLE"
OCR_MOCK = "OCR_MOCK"
OCR_OK = "OCR_OK"
OCR_FAILED = "OCR_FAILED"


@dataclass(frozen=True)
class OcrResult:
    """One read attempt, with everything a caller needs to report it honestly.

    `text` is the whole read, newline-separated, exactly as the reader produced
    it. Normalisation is the parser's job, not the adapter's: an adapter that
    cleaned its own output would make two different readers produce
    incomparable text and would hide a reader that emits garbage.

    **`is_mock` is derived from `status`, not stored.** As a stored field it
    could disagree with the status — an adapter returning `status=OCR_MOCK` with
    `is_mock=False` — and the two halves of a mock label are exactly what must
    never come apart. Deriving it makes the disagreement unrepresentable rather
    than merely rejected in the one place that happens to check.
    """

    text: str
    provider: str
    status: str
    error: str | None = None

    @property
    def is_mock(self) -> bool:
        return self.status == OCR_MOCK

    @property
    def has_text(self) -> bool:
        return bool(self.text.strip())


class BaseOcrAdapter(ABC):
    """The interface every reader implements."""

    #: Reported in `OcrResult.provider`. Stable across versions on purpose —
    #: the value is persisted by callers and shown in the UI.
    name: str = "unknown"

    @abstractmethod
    def available(self) -> bool:
        """Whether this reader can serve at all — installed and importable.

        Deliberately separate from `read()`. Checking availability by calling
        `read()` and catching is how the old code made an install failure and a
        read failure look identical.
        """

    @abstractmethod
    def read(self, image_bytes: bytes) -> OcrResult:
        """Read text from one image. Never raises; failures land in the result."""


class MockOcrAdapter(BaseOcrAdapter):
    """A reader that reads nothing and says so.

    It is **not** a reader that returns sample text. A mock returning a
    plausible ingredient list would let unreviewed ingredient names travel into
    the parser, into the knowledge base lookup and into a suitability verdict —
    and a suitability verdict is a statement about a product the user owns. The
    mock's only job is to keep the pipeline reachable without an OCR install.

    `MockOcrAdapter` does implement `read()` rather than raising, because the
    point of a mock is that the code under test runs the same path it runs in
    production, and a mock that raised would push every caller into its
    unavailable branch.
    """

    name = "mock"

    def available(self) -> bool:
        return True

    def read(self, image_bytes: bytes) -> OcrResult:
        return OcrResult(text="", provider=self.name, status=OCR_MOCK)
