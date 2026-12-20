from datetime import date, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base, TimestampMixin


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Nullable and unique: many accounts have no phone, but one number must not
    # belong to two accounts. SQLite and PostgreSQL both allow repeated NULLs in
    # a unique index, which is exactly the semantics wanted here.
    phone: Mapped[str | None] = mapped_column(String(20), unique=True, index=True)
    # A timestamp rather than a boolean, because "when was this proven" is the
    # question an audit asks, and a boolean answers only "was it".
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    phone_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    roles: Mapped[list["UserRole"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    profile: Mapped["Profile | None"] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")
    skin_profile: Mapped["SkinProfile | None"] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")
    sessions: Mapped[list["UserSession"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    consents: Mapped[list["Consent"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    scans: Mapped[list["SkinScan"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = (UniqueConstraint("user_id", "role_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), nullable=False)
    user: Mapped[User] = relationship(back_populates="roles")
    role: Mapped[Role] = relationship()


class UserSession(TimestampMixin, Base):
    __tablename__ = "user_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    refresh_token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Device metadata, so a user can tell their own sessions apart and revoke the
    # one they do not recognise. `ip_address` is display-only and comes from a
    # header a client can spoof; it is never used for an access decision.
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    # Advanced when the session is created or rotated. It is deliberately NOT
    # touched per request, which would mean a database write on every API call.
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user: Mapped[User] = relationship(back_populates="sessions")


class Profile(TimestampMixin, Base):
    __tablename__ = "profiles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120))
    user: Mapped[User] = relationship(back_populates="profile")


class SkinProfile(TimestampMixin, Base):
    __tablename__ = "skin_profiles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    skin_type_self_reported: Mapped[str | None] = mapped_column(String(40))
    primary_concerns: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    sensitivity_self_reported: Mapped[str | None] = mapped_column(String(40))
    routine_preference: Mapped[str | None] = mapped_column(String(80))
    budget_range: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text)
    user: Mapped[User] = relationship(back_populates="skin_profile")


class Consent(TimestampMixin, Base):
    __tablename__ = "consents"
    __table_args__ = (UniqueConstraint("user_id", "consent_type"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    consent_type: Mapped[str] = mapped_column(String(40), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    user: Mapped[User] = relationship(back_populates="consents")


class SkinScan(TimestampMixin, Base):
    __tablename__ = "skin_scans"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    model_version: Mapped[str] = mapped_column(String(120), nullable=False)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    safety_notice: Mapped[str] = mapped_column(Text, nullable=False)
    user: Mapped[User] = relationship(back_populates="scans")
    quality: Mapped["ImageQualityResult | None"] = relationship(back_populates="scan", uselist=False, cascade="all, delete-orphan")
    prediction: Mapped["SkinPrediction | None"] = relationship(back_populates="scan", uselist=False, cascade="all, delete-orphan")
    image: Mapped["ScanImage | None"] = relationship(back_populates="scan", uselist=False, cascade="all, delete-orphan")


class ScanImage(TimestampMixin, Base):
    __tablename__ = "scan_images"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    scan_id: Mapped[str] = mapped_column(ForeignKey("skin_scans.id", ondelete="CASCADE"), unique=True, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    scan: Mapped[SkinScan] = relationship(back_populates="image")


class ImageQualityResult(TimestampMixin, Base):
    __tablename__ = "image_quality_results"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    scan_id: Mapped[str] = mapped_column(ForeignKey("skin_scans.id", ondelete="CASCADE"), unique=True, nullable=False)
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    issues: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    brightness: Mapped[float | None] = mapped_column(Float)
    # `blur_score` was dropped in M3.1: it was the second moment of a FIND_EDGES
    # histogram against a threshold of 8.0 and could never fire, because Pillow's
    # Kernel filter leaves the outermost pixel ring unfiltered. See
    # `ai/inference/quality.py`. Historical rows keep their old value in the
    # column until the migration drops it; nothing reads it.
    sharpness: Mapped[float | None] = mapped_column(Float)
    clipped_fraction: Mapped[float | None] = mapped_column(Float)
    flatness: Mapped[float | None] = mapped_column(Float)
    # Recorded for evaluation and never used to reject — the measured rejection
    # rate tracks luminance, which would make this a gate on skin tone.
    skin_fraction: Mapped[float | None] = mapped_column(Float)
    scan: Mapped[SkinScan] = relationship(back_populates="quality")


class SkinPrediction(TimestampMixin, Base):
    __tablename__ = "skin_predictions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    scan_id: Mapped[str] = mapped_column(ForeignKey("skin_scans.id", ondelete="CASCADE"), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    observations: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    scores: Mapped[dict[str, float]] = mapped_column(JSON, default=dict, nullable=False)
    scan: Mapped[SkinScan] = relationship(back_populates="prediction")


class ModelVersion(TimestampMixin, Base):
    __tablename__ = "model_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[str] = mapped_column(String(80), nullable=False)
    architecture: Mapped[str] = mapped_column(String(120), nullable=False)
    dataset: Mapped[str] = mapped_column(String(120), nullable=False)
    checkpoint_path: Mapped[str | None] = mapped_column(String(500))
    class_map: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="EXPERIMENTAL", nullable=False)


class Brand(TimestampMixin, Base):
    __tablename__ = "brands"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)


class ProductCategory(TimestampMixin, Base):
    __tablename__ = "product_categories"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)


class Product(TimestampMixin, Base):
    __tablename__ = "products"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    brand_id: Mapped[str | None] = mapped_column(ForeignKey("brands.id"))
    category_id: Mapped[str | None] = mapped_column(ForeignKey("product_categories.id"))
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    routine_role: Mapped[str | None] = mapped_column(String(50))
    price: Mapped[float | None] = mapped_column(Float)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Ingredient(TimestampMixin, Base):
    __tablename__ = "ingredients"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    usage_notes: Mapped[str | None] = mapped_column(Text)
    # --- M3.6 knowledge-base fields -------------------------------------------
    # `function` is the cosmetic function ("humectant", "surfactant"), not a
    # medical one. Nullable because an ingredient can be known by name without
    # its function being reviewed.
    function: Mapped[str | None] = mapped_column(String(80))
    # Closed vocabularies rather than free text, so a query can ask "everything
    # flagged for pregnancy" without parsing prose. `UNKNOWN` is a real value:
    # it distinguishes "reviewed and found unremarkable" from "not reviewed".
    irritancy: Mapped[str] = mapped_column(String(20), default="UNKNOWN", nullable=False)
    comedogenicity: Mapped[str] = mapped_column(String(20), default="UNKNOWN", nullable=False)
    pregnancy_flag: Mapped[str] = mapped_column(String(20), default="UNKNOWN", nullable=False)
    sensitivity_flag: Mapped[str] = mapped_column(String(20), default="UNKNOWN", nullable=False)
    # Every fact above is a claim, and a claim needs a source and a strength.
    # `source` names where it came from; `confidence` says how much weight it
    # may carry. A row with no source is unreviewed, and the suitability engine
    # must treat it as unknown rather than as an absence of risk.
    source: Mapped[str | None] = mapped_column(String(200))
    confidence: Mapped[str] = mapped_column(String(20), default="UNKNOWN", nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"))


class IngredientAlias(Base):
    __tablename__ = "ingredient_aliases"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    ingredient_id: Mapped[str] = mapped_column(ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False)
    alias: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    # An alias is a spelling variant, not a second ingredient. Recording where
    # the variant was seen stops a typo from being promoted to a synonym by
    # repetition.
    source: Mapped[str | None] = mapped_column(String(200))
    confidence: Mapped[str] = mapped_column(String(20), default="UNKNOWN", nullable=False)


class ProductIngredient(Base):
    __tablename__ = "product_ingredients"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    ingredient_id: Mapped[str] = mapped_column(ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False)


class IngredientRule(Base):
    __tablename__ = "ingredient_rules"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    ingredient_a_id: Mapped[str] = mapped_column(ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False)
    ingredient_b_id: Mapped[str] = mapped_column(ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(80), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    # A conflict rule is the highest-stakes row in this table: it is what tells a
    # user two products in their routine should not be layered. It carries the
    # same source/confidence pair as the ingredient facts, and for the same
    # reason — an unsourced conflict rule is a rumour with a database row.
    source: Mapped[str | None] = mapped_column(String(200))
    confidence: Mapped[str] = mapped_column(String(20), default="UNKNOWN", nullable=False)


class OwnedProduct(TimestampMixin, Base):
    __tablename__ = "owned_products"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    opened_at: Mapped[date | None] = mapped_column(Date)
    expiry_at: Mapped[date | None] = mapped_column(Date)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Dataset(TimestampMixin, Base):
    __tablename__ = "datasets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    version: Mapped[str] = mapped_column(String(80), nullable=False)
    license: Mapped[str | None] = mapped_column(String(180))
    research_allowed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    commercial_training_allowed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    redistribution_allowed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source: Mapped[str | None] = mapped_column(String(500))
    notes: Mapped[str | None] = mapped_column(Text)


class DatasetSample(Base):
    __tablename__ = "dataset_samples"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False)
    sample_key: Mapped[str] = mapped_column(String(180), nullable=False)
    split: Mapped[str | None] = mapped_column(String(20))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class DatasetLicense(Base):
    __tablename__ = "dataset_licenses"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False)
    license_name: Mapped[str] = mapped_column(String(180), nullable=False)
    terms_url: Mapped[str | None] = mapped_column(String(500))


class ResearchExperiment(TimestampMixin, Base):
    __tablename__ = "research_experiments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    dataset_id: Mapped[str | None] = mapped_column(ForeignKey("datasets.id"))
    model_version_id: Mapped[str | None] = mapped_column(ForeignKey("model_versions.id"))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class AuditLog(TimestampMixin, Base):
    __tablename__ = "audit_logs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(80))
    entity_id: Mapped[str | None] = mapped_column(String(36))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class Seller(TimestampMixin, Base):
    __tablename__ = "sellers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    business_name: Mapped[str] = mapped_column(String(180), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)


class SellerProduct(TimestampMixin, Base):
    __tablename__ = "seller_products"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    seller_id: Mapped[str] = mapped_column(ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="DRAFT", nullable=False)
    stock: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_sponsored: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Cart(TimestampMixin, Base):
    __tablename__ = "carts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)


class CartItem(Base):
    __tablename__ = "cart_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class Order(TimestampMixin, Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="PENDING_PAYMENT", nullable=False)
    total: Mapped[float] = mapped_column(Float, default=0, nullable=False)


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)


class Payment(TimestampMixin, Base):
    __tablename__ = "payments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), default="mock", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    reference: Mapped[str | None] = mapped_column(String(120))


class CommunityPost(TimestampMixin, Base):
    __tablename__ = "community_posts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(30), default="QUESTIONS", nullable=False)
    content_type: Mapped[str] = mapped_column(String(30), default="COMMUNITY", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="PUBLISHED", nullable=False)


class CommunityComment(TimestampMixin, Base):
    __tablename__ = "community_comments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    post_id: Mapped[str] = mapped_column(ForeignKey("community_posts.id", ondelete="CASCADE"), nullable=False)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)


class CommunityReport(TimestampMixin, Base):
    __tablename__ = "community_reports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    post_id: Mapped[str] = mapped_column(ForeignKey("community_posts.id", ondelete="CASCADE"), nullable=False)
    reporter_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    reason: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="OPEN", nullable=False)


class Notification(TimestampMixin, Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    notification_type: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NotificationPreference(TimestampMixin, Base):
    __tablename__ = "notification_preferences"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    preferences: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict, nullable=False)


class PasswordResetToken(TimestampMixin, Base):
    __tablename__ = "password_reset_tokens"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TwoFactorCredential(TimestampMixin, Base):
    """A TOTP second factor, opt-in and per user.

    `secret_ciphertext` is a Fernet ciphertext, never the secret itself: anyone
    who reads this table could otherwise generate valid codes forever, which
    would make a database leak a complete 2FA bypass. It is also excluded from
    the data export.

    `enabled` stays false until the user proves they scanned the QR by sending a
    valid code, so nobody can lock themselves out with a secret they never
    registered in an authenticator app.
    """

    __tablename__ = "two_factor_credentials"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    secret_ciphertext: Mapped[str] = mapped_column(String(500), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SHA-256 hashes of the single-use recovery codes, like refresh tokens.
    recovery_code_hashes: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    # Replay guard. A 6-digit code stays valid for its whole 30-second step, so
    # without this a code seen in transit could be reused inside that window.
    last_used_step: Mapped[int | None] = mapped_column(Integer)


class VerificationCode(TimestampMixin, Base):
    """A one-time code proving control of an email address or a phone number.

    Only the SHA-256 hash of the code is stored. A six-digit code is small
    enough that a leaked table of plaintext codes would be directly usable, and
    these are the codes that prove an address or number belongs to somebody.

    `attempts` counts wrong guesses on the current code so a single code cannot
    be brute-forced: six digits is a million possibilities, and the rate limiter
    alone would still allow a few hundred tries per window per account.

    A new code for the same channel replaces the old one, so "resend" is safe
    and a code that was never delivered cannot be guessed later.
    """

    __tablename__ = "verification_codes"
    __table_args__ = (UniqueConstraint("user_id", "channel", "destination"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # "EMAIL" or "PHONE". Kept as a string so a new channel does not need a
    # migration; the API validates the vocabulary.
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    destination: Mapped[str] = mapped_column(String(320), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)