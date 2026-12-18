from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["configured", "sqlite_fallback"]
    ai: Literal["model_loaded", "development_mock", "unavailable"]
    ollama: Literal["enabled", "disabled"]
    storage: Literal["available", "unavailable"]


class ImageQualityResult(BaseModel):
    accepted: bool
    issues: list[str] = Field(default_factory=list)
    width: int | None = None
    height: int | None = None
    brightness: float | None = None
    blur_score: float | None = None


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