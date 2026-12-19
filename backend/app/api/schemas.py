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


class LoginResponse(BaseModel):
    """The two possible answers to `/auth/login`.

    Either a token pair, or a short-lived challenge that must be exchanged for
    one at `/auth/login/2fa`. Never both: an account with a confirmed second
    factor must not receive tokens from a password alone, so `access_token` is
    absent and `two_factor_required` is true.

    `two_factor_required` is always present, so a client can branch on it without
    guessing from a missing field.
    """

    access_token: str | None = None
    refresh_token: str | None = None
    token_type: Literal["bearer"] = "bearer"
    two_factor_required: bool = False
    challenge_token: str | None = None


class RefreshRequest(BaseModel):
    refresh_token: str


class TwoFactorLoginRequest(BaseModel):
    """The second step of a sign-in: the challenge plus one code.

    `code` is deliberately unconstrained beyond length: a TOTP code is six
    digits, a recovery code is ten letters and digits, and a too-strict schema
    would leak which kind is expected.
    """

    challenge_token: str = Field(min_length=1, max_length=1024)
    code: str = Field(min_length=1, max_length=32)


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
    """The capture gate's measurements, as returned to a client.

    `sharpness` replaced `blur_score` in M3.1 — the old metric could never fire
    because Pillow's `Kernel` filter leaves the outermost pixel ring unfiltered.
    A row written before that change has `None` here rather than a stale number
    that would read as a measurement of something else.

    `skin_fraction` is returned because it is part of what was measured, and is
    named so that it cannot be mistaken for a verdict: it gates nothing, because
    its measured rejection rate tracks luminance.
    """

    accepted: bool
    issues: list[str]
    width: int | None
    height: int | None
    brightness: float | None
    sharpness: float | None = None
    clipped_fraction: float | None = None
    flatness: float | None = None
    skin_fraction: float | None = None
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
    result_source: Literal["model", "mock", "none"]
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