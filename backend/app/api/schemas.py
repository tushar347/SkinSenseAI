from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegisterRequest(BaseModel):
    email: str
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if "@" not in normalized or normalized.startswith("@") or normalized.endswith("@"):
            raise ValueError("Enter a valid email address")
        return normalized


class LoginRequest(RegisterRequest):
    pass


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: str
    roles: list[str]
    is_active: bool


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)


class ProfileResponse(ProfileUpdate):
    id: str
    user_id: str
    model_config = ConfigDict(from_attributes=True)


class SkinProfileUpdate(BaseModel):
    skin_type_self_reported: str | None = Field(default=None, max_length=40)
    primary_concerns: list[str] = Field(default_factory=list, max_length=12)
    sensitivity_self_reported: str | None = Field(default=None, max_length=40)
    routine_preference: str | None = Field(default=None, max_length=80)
    budget_range: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)


class SkinProfileResponse(SkinProfileUpdate):
    id: str
    user_id: str
    model_config = ConfigDict(from_attributes=True)


class ConsentUpdate(BaseModel):
    granted: bool


class ConsentResponse(BaseModel):
    id: str
    consent_type: str
    granted: bool
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


class ImageQualityResponse(BaseModel):
    accepted: bool
    issues: list[str]
    width: int | None
    height: int | None
    brightness: float | None
    blur_score: float | None
    model_config = ConfigDict(from_attributes=True)


class ScanResponse(BaseModel):
    scan_id: str
    status: str
    quality: ImageQualityResponse | None
    message: str
    model_version: str
    model_name: str = "SkinDisNet classifier"
    predicted_class: str | None = None
    predicted_class_label: str | None = None
    mock: bool
    observations: list[str] = Field(default_factory=list)
    probabilities: dict[str, float] = Field(default_factory=dict)
    safety_notice: str
    created_at: datetime
    confidence_category: Literal["LOW", "MODERATE", "HIGH"] = "LOW"


class ProductResponse(BaseModel):
    id: str
    name: str
    routine_role: str | None
    price: float | None
    verified: bool
    brand: str | None = None
    category: str | None = None


class ProductCreate(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    routine_role: str | None = Field(default=None, max_length=50)
    price: float | None = Field(default=None, ge=0)
    brand: str | None = Field(default=None, max_length=120)
    category: str | None = Field(default=None, max_length=120)
    verified: bool = False


class IngredientResponse(BaseModel):
    id: str
    name: str
    usage_notes: str | None
    aliases: list[str] = Field(default_factory=list)


class RoutineItem(BaseModel):
    product_id: str | None
    product_name: str
    role: str
    action: str
    reason_code: str
    explanation: str


class RoutineResponse(BaseModel):
    morning: list[RoutineItem]
    evening: list[RoutineItem]
    optional: list[RoutineItem]


class OwnedProductCreate(BaseModel):
    product_id: str
    opened_at: date | None = None
    expiry_at: date | None = None
    favorite: bool = False
    notes: str | None = Field(default=None, max_length=2000)
    active: bool = True


class OwnedProductResponse(OwnedProductCreate):
    id: str


class DatasetResponse(BaseModel):
    id: str
    name: str
    version: str
    license: str | None
    research_allowed: bool
    commercial_training_allowed: bool
    sample_count: int
    notes: str | None
    model_config = ConfigDict(from_attributes=True)


class ModelVersionResponse(BaseModel):
    id: str
    name: str
    version: str
    architecture: str
    dataset: str
    status: str
    metrics: dict[str, Any]
    model_config = ConfigDict(from_attributes=True)