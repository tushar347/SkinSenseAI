from io import BytesIO

from PIL import Image

from ai.inference.quality import assess_image_quality


def image_bytes(size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", size, color)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_quality_rejects_small_images() -> None:
    result = assess_image_quality(image_bytes((64, 64), (128, 128, 128)))
    assert result.accepted is False
    assert "IMAGE_TOO_SMALL" in result.issues


def test_quality_rejects_dark_images() -> None:
    result = assess_image_quality(image_bytes((224, 224), (0, 0, 0)))
    assert result.accepted is False
    assert "IMAGE_TOO_DARK" in result.issues