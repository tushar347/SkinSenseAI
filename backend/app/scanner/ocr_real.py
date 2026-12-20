"""The two real OCR readers, behind the same interface as the mock.

Both are lazily imported, so importing this module costs nothing on a server
that has neither installed — which is the default for the API image, since
`requirements-app.txt` deliberately omits them (PaddleOCR alone pulls a
multi-hundred-megabyte model stack).

`available()` imports the library and reports whether that worked. `read()` does
the actual reading and **never raises**: an exception becomes
`OcrResult(status=OCR_FAILED, error=...)`. The error string is the exception's
class name and message, never the image bytes and never the path of anything on
disk — a read failure is surfaced to an operator, and an operator does not need
the image to understand "PaddleOCR raised OSError".

A reader that *is* installed and fails is reported differently from a reader
that is *not* installed. Collapsing the two is what made the original
`except Exception` chain impossible to debug.
"""

from __future__ import annotations

from io import BytesIO

from backend.app.scanner.ocr_base import (
    OCR_FAILED,
    OCR_OK,
    BaseOcrAdapter,
    OcrResult,
)

__all__ = ["PaddleOcrAdapter", "TesseractOcrAdapter", "describe_failure"]


def describe_failure(exc: BaseException) -> str:
    """A short, non-leaking description of why a read failed.

    Class name plus message. No traceback, no locals, no image bytes: this
    string travels into an HTTP response, so it must not carry the contents of
    an uploaded file or the filesystem layout of the server.
    """
    return f"{type(exc).__name__}: {exc}"[:200]


class PaddleOcrAdapter(BaseOcrAdapter):
    """PaddleOCR. Preferred when installed: better on dense label text.

    The instance is built once and reused. PaddleOCR's constructor downloads and
    initialises models, so constructing one per request would turn a 2-second
    first call into a 2-second call every time.
    """

    name = "paddleocr"

    def __init__(self) -> None:
        self._engine = None

    def available(self) -> bool:
        try:
            import paddleocr  # noqa: F401
        except Exception:
            return False
        return True

    def _get_engine(self):
        if self._engine is None:
            from paddleocr import PaddleOCR

            self._engine = PaddleOCR(
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )
        return self._engine

    def read(self, image_bytes: bytes) -> OcrResult:
        try:
            import numpy as np
            from PIL import Image

            with Image.open(BytesIO(image_bytes)) as image:
                array = np.array(image.convert("RGB"))
            result = self._get_engine().predict(array)
            lines: list[str] = []
            for page in result:
                for text in page.get("rec_texts", []):
                    lines.append(str(text))
            return OcrResult(text="\n".join(lines), provider=self.name, status=OCR_OK)
        except Exception as exc:  # noqa: BLE001 — a read failure is a result, not a crash
            return OcrResult(
                text="",
                provider=self.name,
                status=OCR_FAILED,
                error=describe_failure(exc),
            )


class TesseractOcrAdapter(BaseOcrAdapter):
    """pytesseract. Second choice: a smaller install, weaker on rotated labels."""

    name = "tesseract"

    def available(self) -> bool:
        try:
            import pytesseract  # noqa: F401
        except Exception:
            return False
        return True

    def read(self, image_bytes: bytes) -> OcrResult:
        try:
            import pytesseract
            from PIL import Image

            with Image.open(BytesIO(image_bytes)) as image:
                text = pytesseract.image_to_string(image)
            return OcrResult(text=str(text), provider=self.name, status=OCR_OK)
        except Exception as exc:  # noqa: BLE001 — a read failure is a result, not a crash
            return OcrResult(
                text="",
                provider=self.name,
                status=OCR_FAILED,
                error=describe_failure(exc),
            )
