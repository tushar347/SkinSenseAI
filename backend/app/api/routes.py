import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile, status
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ai.inference.quality import assess_image_quality
from ai.inference.service import predict
from backend.app.api.audit import record as record_audit
from backend.app.api.cookies import clear_auth_cookies, read_access_token, read_refresh_token, set_auth_cookies
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.api.rbac import AdminUser
from backend.app.api.sessions import enforce_session_cap
from backend.app.api.two_factor import (
    create_challenge,
    credential_for,
    decode_challenge,
    second_factor_required,
    verify_second_factor,
)
from backend.app.api.uploads import safe_storage_key, sniff_image
from backend.app.api.schemas import (
    ConsentResponse,
    ConsentUpdate,
    ImageQualityResponse,
    LoginRequest,
    LoginResponse,
    ProfileResponse,
    ProfileUpdate,
    RefreshRequest,
    RegisterRequest,
    ScanResponse,
    SkinProfileResponse,
    SkinProfileUpdate,
    TwoFactorLoginRequest,
    TokenResponse,
    UserResponse,
    IngredientResponse,
    ProductCreate,
    ProductResponse,
    RoutineItem,
    RoutineResponse,
    OwnedProductResponse,
    OwnedProductCreate,
)
from backend.app.auth import (
    ALGORITHM,
    assign_role,
    create_access_token,
    create_refresh_token,
    hash_password,
    hash_refresh_token,
    roles_for,
    verify_password,
)
from backend.app.core.config import get_settings
from backend.app.db.models import Brand, Consent, ImageQualityResult, Ingredient, IngredientAlias, OwnedProduct, Product, ProductCategory, Profile, ScanImage, SkinPrediction, SkinProfile, SkinScan, User, UserSession


router = APIRouter(prefix="/api/v1")
settings = get_settings()
logger = logging.getLogger("skinsense.auth")
SAFETY_NOTICE = "This is an automated screening result based on visible image characteristics and is not a medical diagnosis."
# Confidence bands. Kept here so the route and any future caller agree.
CONFIDENCE_HIGH = 0.90
CONFIDENCE_MODERATE = 0.75
# The statuses in which a predictor actually returned output. Everything else —
# `QUALITY_REJECTED`, `MODEL_UNAVAILABLE`, `PROCESSING_ERROR` — means no model
# produced anything, which is a different fact from "a real model produced it".
MODEL_PRODUCED_STATUSES = frozenset({"SUCCESS", "UNCERTAIN"})


def user_response(user: User) -> UserResponse:
    return UserResponse(id=user.id, email=user.email, roles=sorted(roles_for(user)), is_active=user.is_active)


def issue_tokens(db, user: User, response: Response, request: Request | None = None) -> TokenResponse:
    """Create a session and set the auth cookies.

    The tokens are still returned in the body for non-browser clients; the web
    frontend ignores them and relies on the httpOnly cookies instead.

    Both tokens carry the session id they belong to, so revoking a session
    invalidates its access tokens immediately instead of waiting for them to
    expire. `request` is optional so existing callers that have no request in
    scope still work; the device fields are then simply left empty.
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    # The id is generated here rather than by the column default, because both
    # tokens must carry it and they are minted before the row is flushed.
    session = UserSession(
        id=str(uuid4()),
        user_id=user.id,
        # Placeholder so the unique constraint holds until the real hash is set
        # below; the row is not visible to any other transaction until commit.
        refresh_token_hash=f"pending-{uuid4()}",
        expires_at=now + timedelta(days=14),
        user_agent=_user_agent(request),
        ip_address=_client_ip(request),
        last_used_at=now,
    )
    db.add(session)
    db.flush()
    access_token = create_access_token(user.id, session.id)
    refresh_token, refresh_hash = create_refresh_token(user.id, session.id)
    session.refresh_token_hash = refresh_hash
    db.commit()
    enforce_session_cap(db, user.id)
    db.commit()
    set_auth_cookies(response, access_token, refresh_token)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


def _user_agent(request: Request | None) -> str | None:
    """Trim the user agent to a display length. It is metadata, not an identity."""
    if request is None:
        return None
    raw = request.headers.get("user-agent")
    return raw[:300] if raw else None


def _client_ip(request: Request | None) -> str | None:
    """Display-only. `X-Forwarded-For` is client-controlled, so it is never
    used for an access decision — only to help a user recognise a session."""
    if request is None:
        return None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host[:64] if request.client else None


@router.post("/auth/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, response: Response, db: DbSession):
    """Create an account and sign it in.

    A duplicate email is rejected by the **unique constraint**, not by a
    read-then-write check. The check alone could not close the window: two
    concurrent requests both read "no such email", both insert, and the loser
    used to turn `IntegrityError` into a 500 for a request that had done
    nothing wrong. The check is kept only as a fast path that avoids burning an
    Argon2 hash on an address that is already taken; correctness comes from the
    constraint.

    The 409 is raised after `db.rollback()`, because a session that has hit an
    `IntegrityError` cannot be used again until it is rolled back — the
    subsequent `issue_tokens` would fail on the aborted transaction instead.
    """
    rate_limit_check("auth_register", client_key(request))
    email = payload.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    user = User(email=email, password_hash=hash_password(payload.password))
    assign_role(db, user, "USER")
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        # Lost the race: another request inserted this email between the check
        # above and this insert. That is a 409, not a server fault.
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists") from None
    db.add(Profile(user_id=user.id))
    db.commit()
    db.refresh(user)
    return issue_tokens(db, user, response, request)


@router.post("/auth/login", response_model=LoginResponse)
def login(payload: LoginRequest, request: Request, response: Response, db: DbSession):
    """Exchange a password for tokens — or, when a second factor is owed, for a challenge.

    The password is verified first and the account lookup is unchanged, so the
    timing equalisation below still holds: an unknown email and a wrong password
    cost the same and return the same 401.

    When the account has a **confirmed** second factor, no session is created and
    no cookie is set. The caller gets a short-lived challenge instead, which only
    `/auth/login/2fa` can turn into tokens. That is the whole point of this
    module: a stolen password must not be enough.

    A **successful** sign-in is audited. A failed one deliberately is not, and
    the reason is timing: writing a row costs a database round trip, so auditing
    only the failures of accounts that exist would make that path measurably
    slower than the unknown-email path — reintroducing exactly the difference the
    dummy-hash equalisation below exists to remove. A log line costs nothing
    comparable and carries the same information, so failures go to the log and
    successes go to the audit table.
    """
    rate_limit_check("auth_login", client_key(request))
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    # Verify against a dummy hash when the account is unknown so that response
    # time does not reveal whether an email is registered.
    if user is None:
        verify_password(payload.password, DUMMY_PASSWORD_HASH)
        logger.info("login failed: no such account")
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not verify_password(payload.password, user.password_hash) or not user.is_active:
        logger.info(
            "login failed for %s: %s",
            user.id,
            "account inactive" if not user.is_active else "wrong password",
        )
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if second_factor_required(db, user.id):
        return LoginResponse(two_factor_required=True, challenge_token=create_challenge(user.id))
    tokens = issue_tokens(db, user, response, request)
    record_audit(
        db,
        action="LOGIN_SUCCEEDED",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        details={"method": "password"},
    )
    db.commit()
    return LoginResponse(access_token=tokens.access_token, refresh_token=tokens.refresh_token)


@router.post("/auth/login/2fa", response_model=LoginResponse)
def login_two_factor(payload: TwoFactorLoginRequest, request: Request, response: Response, db: DbSession):
    """Finish a sign-in by presenting the second factor.

    Rate-limited on its own bucket: the challenge token proves only that the
    password step succeeded, and without a separate limit a 6-digit code could
    be brute-forced inside the challenge's five-minute lifetime.
    """
    rate_limit_check("auth_2fa_login", client_key(request))
    user_id = decode_challenge(payload.challenge_token)
    user = db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    credential = credential_for(db, user.id)
    if credential is None or not credential.enabled:
        # The factor was removed between the two steps. Refuse rather than
        # quietly downgrading to a password-only sign-in.
        raise HTTPException(status_code=401, detail="Two-factor authentication is not enabled for this account")

    method = verify_second_factor(db, credential, payload.code)
    record_audit(
        db,
        action="TWO_FACTOR_LOGIN",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        details={"method": method},
    )
    db.commit()
    tokens = issue_tokens(db, user, response, request)
    return LoginResponse(access_token=tokens.access_token, refresh_token=tokens.refresh_token)


@router.post("/auth/refresh", response_model=TokenResponse)
def refresh(request: Request, response: Response, db: DbSession, payload: RefreshRequest | None = None):
    rate_limit_check("auth_refresh", client_key(request))
    refresh_token = read_refresh_token(request, payload.refresh_token if payload else None)
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    try:
        decoded = jwt.decode(refresh_token, settings.secret_key, algorithms=[ALGORITHM])
        if decoded.get("type") != "refresh" or not decoded.get("sub"):
            raise ValueError
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    session = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == hash_refresh_token(refresh_token), UserSession.revoked_at.is_(None)))
    if session is None or session.expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        raise HTTPException(status_code=401, detail="Refresh session is expired or revoked")
    session.revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
    user = db.get(User, decoded["sub"])
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="User is unavailable")
    db.commit()
    return issue_tokens(db, user, response, request)


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: DbSession, payload: RefreshRequest | None = None):
    """Revoke the caller's session and clear the cookies.

    Two ways in, because one of them is not enough on its own. A refresh token
    (body or cookie) identifies the session by hash. A request authenticated by
    an `Authorization` header alone carries no refresh token, so it is matched on
    the `sid` claim of its access token instead — otherwise a bearer-only caller
    would "log out" while its session stayed alive and its access token kept
    working.
    """
    refresh_token = read_refresh_token(request, payload.refresh_token if payload else None)
    revoked = False
    if refresh_token:
        session = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == hash_refresh_token(refresh_token), UserSession.revoked_at.is_(None)))
        if session:
            session.revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
            revoked = True
    if not revoked:
        session_id = _session_id_from_access_token(request)
        if session_id:
            session = db.scalar(select(UserSession).where(UserSession.id == session_id, UserSession.revoked_at.is_(None)))
            if session:
                session.revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
                revoked = True
    if revoked:
        db.commit()
    # Always clear the cookies, even when the session was already gone, so the
    # browser is not left holding a token the server no longer honours.
    clear_auth_cookies(response)
    return {"success": True, "session_revoked": revoked}


def _session_id_from_access_token(request: Request) -> str | None:
    """Read `sid` off the caller's access token, if it carries a valid one.

    This route is unauthenticated by design, so the token is decoded but never
    trusted for identity — it is only used to find a session row to revoke. A
    forged `sid` can at worst revoke a session whose id the attacker already
    knows, which is no more than the revocation endpoint already allows.
    """
    token = read_access_token(request)
    if not token:
        return None
    try:
        decoded = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    except (JWTError, ValueError):
        return None
    return decoded.get("sid") if decoded.get("type") == "access" else None


@router.get("/auth/me", response_model=UserResponse)
def me(user: CurrentUser):
    return user_response(user)


@router.get("/users/me", response_model=UserResponse)
def user_me(user: CurrentUser):
    return user_response(user)


@router.get("/profile", response_model=ProfileResponse)
def get_profile(user: CurrentUser, db: DbSession):
    profile = db.scalar(select(Profile).where(Profile.user_id == user.id))
    if profile is None:
        profile = Profile(user_id=user.id)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@router.patch("/users/me", response_model=ProfileResponse)
@router.patch("/profile", response_model=ProfileResponse)
def update_profile(payload: ProfileUpdate, user: CurrentUser, db: DbSession):
    profile = db.scalar(select(Profile).where(Profile.user_id == user.id)) or Profile(user_id=user.id)
    profile.display_name = payload.display_name
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


@router.get("/skin/profile", response_model=SkinProfileResponse)
def get_skin_profile(user: CurrentUser, db: DbSession):
    profile = db.scalar(select(SkinProfile).where(SkinProfile.user_id == user.id))
    if profile is None:
        profile = SkinProfile(user_id=user.id, primary_concerns=[])
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@router.put("/skin/profile", response_model=SkinProfileResponse)
def update_skin_profile(payload: SkinProfileUpdate, user: CurrentUser, db: DbSession):
    profile = db.scalar(select(SkinProfile).where(SkinProfile.user_id == user.id)) or SkinProfile(user_id=user.id)
    for key, value in payload.model_dump().items():
        setattr(profile, key, value)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


CONSENT_TYPES = ("SCAN_PROCESSING", "IMAGE_HISTORY_STORAGE", "RESEARCH_TRAINING")


@router.get("/consents", response_model=list[ConsentResponse])
def list_consents(user: CurrentUser, db: DbSession):
    existing = {consent.consent_type: consent for consent in db.scalars(select(Consent).where(Consent.user_id == user.id)).all()}
    for consent_type in CONSENT_TYPES:
        if consent_type not in existing:
            consent = Consent(user_id=user.id, consent_type=consent_type, granted=False)
            db.add(consent)
            existing[consent_type] = consent
    db.commit()
    return [existing[consent_type] for consent_type in CONSENT_TYPES]


@router.put("/consents/{consent_type}", response_model=ConsentResponse)
def update_consent(consent_type: str, payload: ConsentUpdate, user: CurrentUser, db: DbSession):
    """Grant or withdraw one purpose-specific consent.

    Audited because a consent change is the record of what the user agreed to:
    the privacy commitment says consent is explicit and per purpose, and an
    audit row is what makes "when did they agree, and to what" answerable.
    """
    if consent_type not in CONSENT_TYPES:
        raise HTTPException(status_code=404, detail="Unknown consent type")
    consent = db.scalar(select(Consent).where(Consent.user_id == user.id, Consent.consent_type == consent_type))
    previous = consent.granted if consent is not None else False
    if consent is None:
        consent = Consent(user_id=user.id, consent_type=consent_type)
    consent.granted = payload.granted
    db.add(consent)
    # The id is a column default, so it does not exist until the row is flushed.
    # Without this the audit row below would record a NULL entity_id and point at
    # nothing, which is worse than having no row at all: it looks like a record.
    db.flush()
    record_audit(
        db,
        action="CONSENT_CHANGED",
        actor_user_id=user.id,
        entity_type="consent",
        entity_id=consent.id,
        details={"consent_type": consent_type, "granted": payload.granted, "previous": previous},
    )
    db.commit()
    db.refresh(consent)
    return consent


CLASS_LABELS = json.loads(Path("config/class_map.json").read_text(encoding="utf-8"))
# Hashed once at import so an unknown-email login costs the same as a known one.
DUMMY_PASSWORD_HASH = hash_password("timing-equalisation-placeholder")


def consent_granted(db, user_id: str, consent_type: str) -> bool:
    """True only when the user has an explicit granted row for this purpose."""
    return db.scalar(
        select(Consent).where(
            Consent.user_id == user_id,
            Consent.consent_type == consent_type,
            Consent.granted.is_(True),
        )
    ) is not None


def history_consent_granted(db, user_id: str) -> bool:
    return consent_granted(db, user_id, "IMAGE_HISTORY_STORAGE")


def confidence_category(top_score: float) -> str:
    """Single source of truth for the reported confidence band."""
    if top_score >= CONFIDENCE_HIGH:
        return "HIGH"
    if top_score >= CONFIDENCE_MODERATE:
        return "MODERATE"
    return "LOW"


def result_source(scan: SkinScan) -> str:
    """Whether a model produced this scan's output: `model`, `mock` or `none`.

    `is_mock: false` does **not** mean a real model answered. A scan rejected by
    the quality gate, or one answered while no approved model could serve, also
    carries `mock: false`, because no mock was involved — nothing ran at all.
    Consumers that read the flag alone therefore present "no result" as an
    approved-model result. This derives the third state from the stored status
    rather than adding a column, so it cannot disagree with what was recorded.
    """
    if scan.is_mock:
        return "mock"
    return "model" if scan.status in MODEL_PRODUCED_STATUSES else "none"


def scan_response(scan: SkinScan) -> ScanResponse:
    quality = ImageQualityResponse.model_validate(scan.quality) if scan.quality else None
    prediction = scan.prediction
    scores = prediction.scores if prediction else {}
    top_score = max(scores.values(), default=0.0)
    top_code = max(scores, key=scores.get) if scores else None
    return ScanResponse(
        scan_id=scan.id,
        status=scan.status,
        quality=quality,
        message=scan.message,
        model_version=scan.model_version,
        model_name="SkinDisNet classifier",
        predicted_class=top_code,
        predicted_class_label=CLASS_LABELS.get(top_code) if top_code else None,
        mock=scan.is_mock,
        result_source=result_source(scan),
        observations=prediction.observations if prediction else [],
        probabilities=scores,
        safety_notice=scan.safety_notice,
        created_at=scan.created_at,
        confidence_category=confidence_category(top_score),
    )


@router.post("/skin/scan", response_model=ScanResponse)
async def scan_skin(image: UploadFile = File(...), user: CurrentUser = None, db: DbSession = None):
    rate_limit_check("skin_scan", client_key(user_id=user.id))
    consent = db.scalar(select(Consent).where(Consent.user_id == user.id, Consent.consent_type == "SCAN_PROCESSING", Consent.granted.is_(True)))
    if consent is None:
        raise HTTPException(status_code=403, detail="SCAN_PROCESSING consent is required")
    image_bytes = await image.read(settings.max_upload_bytes + 1)
    if len(image_bytes) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="The uploaded image exceeds the configured size limit")
    sniffed = sniff_image(image_bytes)
    if sniffed is None:
        raise HTTPException(status_code=400, detail="Upload a JPEG, PNG, or WebP image")
    try:
        quality = assess_image_quality(image_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    prediction = None if not quality.accepted else predict(image_bytes)
    status_value = "QUALITY_REJECTED" if not quality.accepted else prediction.status
    # The stored message is the scan's headline, shown as the report page's lede
    # and in the history list. It used to advise "better lighting and focus" for
    # every rejection, which is wrong advice for a screenshot, a too-small crop or
    # a clipped frame — and it now sits directly above M3.1's per-issue hints, so
    # it would visibly contradict them. It states the fact the client cannot
    # derive from the issue codes alone: nothing was analysed, so there is no
    # result to read. The fix instructions are the hints; this says why they are
    # being given.
    message = "This photo was not analysed, so there is no result to read. The reasons are listed below." if not quality.accepted else prediction.message
    scan = SkinScan(user_id=user.id, status=status_value, message=message, model_version=prediction.model_version if prediction else settings.ai_model_version, is_mock=prediction.is_mock if prediction else False, safety_notice=SAFETY_NOTICE)
    db.add(scan)
    db.flush()
    db.add(ImageQualityResult(scan_id=scan.id, accepted=quality.accepted, issues=quality.issues, width=quality.width, height=quality.height, brightness=quality.brightness, sharpness=quality.sharpness, clipped_fraction=quality.clipped_fraction, flatness=quality.flatness, skin_fraction=quality.skin_fraction))
    db.add(SkinPrediction(scan_id=scan.id, status=status_value, observations=prediction.observations if prediction else [], scores=prediction.scores if prediction else {}))
    if settings.store_scan_images and quality.accepted and history_consent_granted(db, user.id):
        settings.local_storage_path.mkdir(parents=True, exist_ok=True)
        storage_key = f"{uuid4()}{safe_storage_key(image_bytes, image.filename)}"
        (settings.local_storage_path / storage_key).write_bytes(image_bytes)
        db.add(ScanImage(scan_id=scan.id, storage_key=storage_key, content_type=sniffed.content_type))
    db.commit()
    db.refresh(scan)
    return scan_response(scan)


@router.get("/skin/scans", response_model=list[ScanResponse])
def list_scans(user: CurrentUser, db: DbSession):
    return [scan_response(scan) for scan in db.scalars(select(SkinScan).where(SkinScan.user_id == user.id).order_by(SkinScan.created_at.desc())).all()]


@router.get("/skin/scans/{scan_id}", response_model=ScanResponse)
def get_scan(scan_id: str, user: CurrentUser, db: DbSession):
    scan = db.scalar(select(SkinScan).where(SkinScan.id == scan_id, SkinScan.user_id == user.id))
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found")
    return scan_response(scan)


@router.delete("/skin/scans/{scan_id}")
def delete_scan(scan_id: str, user: CurrentUser, db: DbSession):
    """Delete one scan, its stored image, and record that it happened.

    The audit row is written **before** the delete and names only the scan id and
    whether an image was unlinked. It must not carry the prediction or the image
    key: the row outlives the scan, so anything copied into it would undo the
    deletion the user just asked for.
    """
    scan = db.scalar(select(SkinScan).where(SkinScan.id == scan_id, SkinScan.user_id == user.id))
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan not found")
    had_image = scan.image is not None
    if scan.image:
        stored_path = settings.local_storage_path / scan.image.storage_key
        if stored_path.is_file():
            stored_path.unlink()
    record_audit(
        db,
        action="SCAN_DELETED",
        actor_user_id=user.id,
        entity_type="skin_scan",
        entity_id=scan.id,
        details={"image_unlinked": had_image},
    )
    db.delete(scan)
    db.commit()
    return {"success": True}


def product_response(product: Product, db) -> ProductResponse:
    brand = db.get(Brand, product.brand_id) if product.brand_id else None
    category = db.get(ProductCategory, product.category_id) if product.category_id else None
    return ProductResponse(id=product.id, name=product.name, routine_role=product.routine_role, price=product.price, verified=product.verified, brand=brand.name if brand else None, category=category.name if category else None)


@router.get("/products", response_model=list[ProductResponse])
def list_products(db: DbSession):
    return [product_response(product, db) for product in db.scalars(select(Product).order_by(Product.name)).all()]


@router.get("/products/{product_id}", response_model=ProductResponse)
def get_product(product_id: str, db: DbSession):
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product_response(product, db)


@router.post("/products", response_model=ProductResponse, status_code=201)
def create_product(payload: ProductCreate, user: AdminUser, db: DbSession):
    brand = db.scalar(select(Brand).where(Brand.name == payload.brand)) if payload.brand else None
    if payload.brand and brand is None:
        brand = Brand(name=payload.brand)
        db.add(brand)
        db.flush()
    category = db.scalar(select(ProductCategory).where(ProductCategory.name == payload.category)) if payload.category else None
    if payload.category and category is None:
        category = ProductCategory(name=payload.category)
        db.add(category)
        db.flush()
    product = Product(name=payload.name, routine_role=payload.routine_role, price=payload.price, verified=payload.verified, brand_id=brand.id if brand else None, category_id=category.id if category else None)
    db.add(product)
    db.commit()
    db.refresh(product)
    return product_response(product, db)


@router.get("/ingredients", response_model=list[IngredientResponse])
def list_ingredients(db: DbSession):
    ingredients = db.scalars(select(Ingredient).order_by(Ingredient.name)).all()
    return [IngredientResponse(id=item.id, name=item.name, usage_notes=item.usage_notes, aliases=[alias.alias for alias in db.scalars(select(IngredientAlias).where(IngredientAlias.ingredient_id == item.id)).all()]) for item in ingredients]


@router.get("/ingredients/{ingredient_id}", response_model=IngredientResponse)
def get_ingredient(ingredient_id: str, db: DbSession):
    ingredient = db.get(Ingredient, ingredient_id)
    if ingredient is None:
        raise HTTPException(status_code=404, detail="Ingredient not found")
    aliases = db.scalars(select(IngredientAlias).where(IngredientAlias.ingredient_id == ingredient.id)).all()
    return IngredientResponse(id=ingredient.id, name=ingredient.name, usage_notes=ingredient.usage_notes, aliases=[alias.alias for alias in aliases])


@router.get("/my-products", response_model=list[OwnedProductResponse])
def list_owned_products(user: CurrentUser, db: DbSession):
    return db.scalars(select(OwnedProduct).where(OwnedProduct.user_id == user.id).order_by(OwnedProduct.created_at.desc())).all()


@router.post("/my-products", response_model=OwnedProductResponse, status_code=201)
def add_owned_product(payload: OwnedProductCreate, user: CurrentUser, db: DbSession):
    if db.get(Product, payload.product_id) is None:
        raise HTTPException(status_code=404, detail="Product not found")
    owned = OwnedProduct(user_id=user.id, **payload.model_dump())
    db.add(owned)
    db.commit()
    db.refresh(owned)
    return owned


@router.delete("/my-products/{owned_id}")
def delete_owned_product(owned_id: str, user: CurrentUser, db: DbSession):
    owned = db.scalar(select(OwnedProduct).where(OwnedProduct.id == owned_id, OwnedProduct.user_id == user.id))
    if owned is None:
        raise HTTPException(status_code=404, detail="Owned product not found")
    db.delete(owned)
    db.commit()
    return {"success": True}


@router.get("/routine", response_model=RoutineResponse)
def routine(user: CurrentUser, db: DbSession):
    owned = db.scalars(select(OwnedProduct).where(OwnedProduct.user_id == user.id, OwnedProduct.active.is_(True))).all()
    products = {product.id: product for product in db.scalars(select(Product)).all()}
    by_role = {products[item.product_id].routine_role: (item, products[item.product_id]) for item in owned if item.product_id in products and products[item.product_id].routine_role}
    result: dict[str, list[RoutineItem]] = {"morning": [], "evening": [], "optional": []}
    for role, bucket in (("CLEANSER", "morning"), ("MOISTURIZER", "morning"), ("SUN_PROTECTION", "morning"), ("CLEANSER", "evening"), ("MOISTURIZER", "evening")):
        if role in by_role:
            item, product = by_role[role]
            result[bucket].append(RoutineItem(product_id=product.id, product_name=product.name, role=role, action="Use owned product", reason_code="OWNED_PRODUCT_MATCHES_ROLE", explanation="An active product you already own fits this routine role."))
    return RoutineResponse(**result)