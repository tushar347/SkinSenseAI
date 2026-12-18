from typing import Literal

from pydantic import BaseModel, Field


class PredictionResult(BaseModel):
    status: Literal["SUCCESS", "UNCERTAIN", "MODEL_UNAVAILABLE", "PROCESSING_ERROR"]
    model_version: str
    model_name: str = "SkinDisNet classifier"
    is_mock: bool
    predicted_class: str | None = None
    scores: dict[str, float] = Field(default_factory=dict)
    observations: list[str] = Field(default_factory=list)
    confidence_category: Literal["LOW", "MODERATE", "HIGH"] = "LOW"
    message: str


class UncertaintyConfig(BaseModel):
    minimum_top_score: float = 0.60
    minimum_margin: float = 0.15
    moderate_top_score: float = 0.75
    high_top_score: float = 0.90