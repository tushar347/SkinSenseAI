from io import BytesIO

from PIL import Image, ImageFilter, UnidentifiedImageError

from backend.app.schemas import ImageQualityResult


MIN_DIMENSION = 224
MIN_BRIGHTNESS = 25.0
MAX_BRIGHTNESS = 235.0
MIN_BLUR_SCORE = 8.0


def assess_image_quality(image_bytes: bytes) -> ImageQualityResult:
    try:
        image = Image.open(BytesIO(image_bytes)).convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("The uploaded file is not a readable image.") from exc

    width, height = image.size
    grayscale = image.convert("L")
    histogram = grayscale.histogram()
    brightness = sum(index * count for index, count in enumerate(histogram)) / (width * height)
    edges = grayscale.filter(ImageFilter.FIND_EDGES)
    edge_histogram = edges.histogram()
    blur_score = sum(index * index * count for index, count in enumerate(edge_histogram)) / (width * height)

    issues: list[str] = []
    if min(width, height) < MIN_DIMENSION:
        issues.append("IMAGE_TOO_SMALL")
    if brightness < MIN_BRIGHTNESS:
        issues.append("IMAGE_TOO_DARK")
    if brightness > MAX_BRIGHTNESS:
        issues.append("IMAGE_TOO_BRIGHT")
    if blur_score < MIN_BLUR_SCORE:
        issues.append("IMAGE_BLURRY")

    return ImageQualityResult(
        accepted=not issues,
        issues=issues,
        width=width,
        height=height,
        brightness=round(brightness, 2),
        blur_score=round(blur_score, 2),
    )