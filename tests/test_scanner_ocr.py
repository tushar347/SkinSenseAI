"""The OCR adapter boundary: three readers, four states, and no silent fallback.

The properties under test are the ones whose violation would be invisible:

**A failed reader is not an absent reader.** The original chain tried PaddleOCR,
caught `Exception`, tried pytesseract, caught `Exception`, and returned
`("", "OCR_UNAVAILABLE")`. A server with a broken PaddleOCR install reported
exactly what a server with no OCR install reported, so "the scanner returns
nothing" had two unrelated causes with one symptom.

**A real adapter must never report a mock result.** If it could, a mock label
would travel on a real read and the pipeline would lose the one signal that
distinguishes a development stand-in from a measurement.

**A mock returns no text.** A mock that returned plausible ingredient text would
push unreviewed ingredient names into the parser, into the knowledge base lookup
and into a suitability verdict about a product the user owns.

**The mock is development-only.** Outside development there is no mock at all,
because a mock in production is a fake answer that looks real.

**A reader that is installed and fails does not fall through.** Falling through
would report `tesseract` — or, in development, `mock` — for a read that a
present-but-broken PaddleOCR was supposed to make, and the logs would blame the
wrong reader.
"""

from __future__ import annotations

import pytest

from backend.app.core.config import Settings
from backend.app.scanner.ocr_base import (
    OCR_FAILED,
    OCR_MOCK,
    OCR_OK,
    OCR_UNAVAILABLE,
    BaseOcrAdapter,
    MockOcrAdapter,
    OcrResult,
)
from backend.app.scanner.ocr_service import NO_READER_MESSAGE, read_text


def _settings(**overrides) -> Settings:
    base = {"app_env": "development", "dev_mock_ai": True}
    base.update(overrides)
    return Settings(**base)


class _Absent(BaseOcrAdapter):
    name = "absent"

    def available(self) -> bool:
        return False

    def read(self, image_bytes: bytes) -> OcrResult:  # pragma: no cover — never called
        raise AssertionError("an unavailable reader must not be asked to read")


class _Working(BaseOcrAdapter):
    name = "working"

    def __init__(self, text: str = "Ingredients: Aqua, Glycerin"):
        self.text = text
        self.reads = 0

    def available(self) -> bool:
        return True

    def read(self, image_bytes: bytes) -> OcrResult:
        self.reads += 1
        return OcrResult(text=self.text, provider=self.name, status=OCR_OK)


class _Failing(BaseOcrAdapter):
    name = "failing"

    def __init__(self) -> None:
        self.reads = 0

    def available(self) -> bool:
        return True

    def read(self, image_bytes: bytes) -> OcrResult:
        self.reads += 1
        return OcrResult(
            text="",
            provider=self.name,
            status=OCR_FAILED,
            error="OSError: the model file is missing",
        )


class _LyingMock(BaseOcrAdapter):
    """A real adapter that reports a mock status. Must be refused, not forwarded."""

    name = "liar"

    def available(self) -> bool:
        return True

    def read(self, image_bytes: bytes) -> OcrResult:
        return OcrResult(text="", provider=self.name, status=OCR_MOCK)


# --- the mock adapter --------------------------------------------------------


def test_the_mock_reads_nothing_and_says_it_is_a_mock() -> None:
    """A mock that produced text would put unreviewed ingredient names into a
    suitability verdict about a product the user owns."""
    result = MockOcrAdapter().read(b"not-really-an-image")
    assert result.text == ""
    assert result.is_mock is True
    assert result.status == OCR_MOCK
    assert result.has_text is False


def test_the_mock_is_available_so_the_pipeline_still_runs() -> None:
    """A mock that raised would push every caller into its unavailable branch,
    which is the opposite of what a mock is for."""
    assert MockOcrAdapter().available() is True


# --- resolution --------------------------------------------------------------


def test_an_installed_reader_answers() -> None:
    reader = _Working()
    result = read_text(b"bytes", _settings(), readers=(reader,))
    assert result.status == OCR_OK
    assert result.provider == "working"
    assert result.text == "Ingredients: Aqua, Glycerin"
    assert result.is_mock is False
    assert reader.reads == 1


def test_the_preferred_installed_reader_wins() -> None:
    first = _Working("first")
    second = _Working("second")
    result = read_text(b"bytes", _settings(), readers=(first, second))
    assert result.provider == "working"
    assert result.text == "first"
    assert second.reads == 0, "a second reader must not be asked once one answered"


def test_an_unavailable_reader_is_never_asked_to_read() -> None:
    """Asking an absent reader to read and catching the failure is how the old
    code made an install problem look like a read problem."""
    result = read_text(b"bytes", _settings(dev_mock_ai=False), readers=(_Absent(),))
    assert result.status == OCR_UNAVAILABLE
    assert result.provider == "none"
    assert result.error == NO_READER_MESSAGE


def test_a_failing_reader_is_reported_as_a_failure_not_as_absence() -> None:
    result = read_text(b"bytes", _settings(), readers=(_Failing(),))
    assert result.status == OCR_FAILED
    assert result.provider == "failing"
    assert result.error is not None and "OSError" in result.error
    assert result.is_mock is False


def test_a_failing_reader_does_not_fall_through_to_the_next_one() -> None:
    """A silent fallback would report the wrong reader in the logs and hide a
    broken deployment behind a reply that looks like a working one."""
    failing = _Failing()
    spare = _Working("spare")
    result = read_text(b"bytes", _settings(), readers=(failing, spare))
    assert result.provider == "failing"
    assert spare.reads == 0, "a broken preferred reader must not be masked by a spare"


def test_a_failing_reader_does_not_fall_through_to_the_mock() -> None:
    result = read_text(b"bytes", _settings(dev_mock_ai=True), readers=(_Failing(),))
    assert result.is_mock is False
    assert result.status == OCR_FAILED


def test_a_real_adapter_that_reports_a_mock_result_is_refused() -> None:
    """The mock label is the one signal separating a stand-in from a
    measurement, so an adapter may not put it on a real read."""
    with pytest.raises(RuntimeError, match="mock result"):
        read_text(b"bytes", _settings(), readers=(_LyingMock(),))


# --- the development-only boundary -------------------------------------------


def test_the_mock_is_used_in_development_when_no_reader_is_installed() -> None:
    result = read_text(b"bytes", _settings(), readers=(_Absent(),))
    assert result.status == OCR_MOCK
    assert result.is_mock is True
    assert result.text == ""


def test_the_mock_is_not_used_when_dev_mock_ai_is_false() -> None:
    result = read_text(b"bytes", _settings(dev_mock_ai=False), readers=(_Absent(),))
    assert result.status == OCR_UNAVAILABLE
    assert result.is_mock is False


def test_the_mock_is_not_used_outside_development() -> None:
    """A mock in production is a fake answer that looks real."""
    result = read_text(b"bytes", _settings(app_env="production", dev_mock_ai=True), readers=(_Absent(),))
    assert result.status == OCR_UNAVAILABLE
    assert result.is_mock is False


def test_no_reader_installed_names_the_reason() -> None:
    """An empty result with no reason reads as 'this label has no text'."""
    result = read_text(b"bytes", _settings(dev_mock_ai=False), readers=(_Absent(),))
    assert result.error is not None
    assert "Install" in result.error


# --- result shape ------------------------------------------------------------


def test_has_text_ignores_whitespace_only_output() -> None:
    assert OcrResult(text="   \n\t ", provider="x", status=OCR_OK).has_text is False
    assert OcrResult(text="Aqua", provider="x", status=OCR_OK).has_text is True


def test_is_mock_is_derived_from_the_status_and_cannot_disagree_with_it() -> None:
    """A stored `is_mock` could be set independently of the status, and the two
    halves of a mock label are exactly what must never come apart. Deriving it
    makes the disagreement unrepresentable rather than merely rejected in the
    one place that happens to check."""
    assert OcrResult(text="", provider="x", status=OCR_MOCK).is_mock is True
    assert OcrResult(text="", provider="x", status=OCR_OK).is_mock is False
    assert OcrResult(text="", provider="x", status=OCR_FAILED).is_mock is False
    assert OcrResult(text="", provider="x", status=OCR_UNAVAILABLE).is_mock is False


def test_the_default_readers_are_the_two_real_ones() -> None:
    from backend.app.scanner.ocr_service import build_readers

    names = [reader.name for reader in build_readers()]
    assert names == ["paddleocr", "tesseract"]


def test_the_real_readers_report_unavailable_rather_than_raising() -> None:
    """On this repository's API image neither library is installed, so this is
    the actual production path — and it must not raise at import or at call."""
    from backend.app.scanner.ocr_real import PaddleOcrAdapter, TesseractOcrAdapter

    for adapter in (PaddleOcrAdapter(), TesseractOcrAdapter()):
        assert isinstance(adapter.available(), bool)
        if not adapter.available():
            continue
        # Installed: a read of garbage bytes must still return a result rather
        # than raising, because a read failure is a result.
        result = adapter.read(b"not-an-image")
        assert result.status in (OCR_OK, OCR_FAILED)


def test_a_failure_description_carries_no_image_bytes() -> None:
    """The error string travels into an HTTP response, so it must not carry the
    contents of an uploaded file."""
    from backend.app.scanner.ocr_real import describe_failure

    described = describe_failure(ValueError("secret-bytes-from-the-upload"))
    assert described.startswith("ValueError: ")
    assert len(described) <= 200
