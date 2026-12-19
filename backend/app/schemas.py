from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["configured", "sqlite_fallback"]
    ai: Literal["model_loaded", "development_mock", "unavailable"]
    ollama: Literal["enabled", "disabled"]
    storage: Literal["available", "unavailable"]


class ImageQualityResult(BaseModel):
    """What the capture gate measured about one upload.

    `sharpness` replaced `blur_score` in M3.1. The old field was the second
    moment of a `FIND_EDGES` histogram against a threshold of 8.0, and **it could
    never fire**: a flat grey 512x512 image scored 127.75 and the minimum across
    the real dataset was 71.1. The cause was that Pillow's `Kernel` filter leaves
    the outermost pixel ring unfiltered, so a flat image returns a ring of 128.
    The new metric is the variance of a Laplacian with that border cropped, which
    is 0.0 for a flat image.

    `skin_fraction` is stored and **never used to reject**. Measured over the
    real dataset, a skin-colour floor rejects 11.4% of images and does so at a
    rate that tracks luminance — 17 / 13 / 24 / 37 across the four quartiles. A
    gate whose rejection rate depends on how a person's skin photographs is not a
    quality gate, so the signal is recorded for evaluation and gates nothing.
    """

    accepted: bool
    issues: list[str] = Field(default_factory=list)
    width: int | None = None
    height: int | None = None
    brightness: float | None = None
    sharpness: float | None = None
    clipped_fraction: float | None = None
    flatness: float | None = None
    skin_fraction: float | None = None


class SkinScanResponse(BaseModel):
    scan_id: str
    status: Literal["MOCK_RESULT", "UNCERTAIN", "QUALITY_FAILED", "MODEL_UNAVAILABLE"]
    quality: ImageQualityResult
    message: str
    model_version: str
    mock: bool
    observations: list[str] = Field(default_factory=list)
    probabilities: dict[str, float] = Field(default_factory=dict)
    safety_notice: str