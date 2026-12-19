"""Account deletion and personal-data export.

`docs/SECURITY.md` commits to deletion on request and to data export, but until
now there was no endpoint that did either. These two routes are the
implementation of that commitment.

Deletion is a hard delete, not a soft flag: the user row is removed and the
foreign keys declared `ondelete="CASCADE"` take the rest. That only works because
`enable_sqlite_foreign_keys` turns the pragma on — with it off, deletion would
leave orphaned scans, consents and community rows behind. Stored scan images are
unlinked from disk explicitly, since the database cannot reach the filesystem.

The audit row survives deletion on purpose: `audit_logs.actor_user_id` is
`SET NULL`, so the record that an account was deleted remains without retaining
the account.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from backend.app.api.audit import record as record_audit
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.auth import verify_password
from backend.app.core.config import get_settings
from backend.app.db.models import (
    Cart,
    CartItem,
    CommunityComment,
    CommunityPost,
    CommunityReport,
    Consent,
    Notification,
    Order,
    OrderItem,
    OwnedProduct,
    ScanImage,
    Seller,
    SkinScan,
    TwoFactorCredential,
    UserSession,
)

router = APIRouter(prefix="/api/v1/account", tags=["account"])

settings = get_settings()


class DeleteAccountRequest(BaseModel):
    """Re-authentication is required so a stolen access token cannot delete an account."""

    password: str = Field(min_length=1, max_length=128)


def _scan_payload(scan: SkinScan) -> dict:
    return {
        "id": scan.id,
        "status": scan.status,
        "message": scan.message,
        "model_version": scan.model_version,
        "is_mock": scan.is_mock,
        "safety_notice": scan.safety_notice,
        "created_at": scan.created_at.isoformat() if scan.created_at else None,
        "quality": {
            "accepted": scan.quality.accepted,
            "issues": scan.quality.issues,
            "width": scan.quality.width,
            "height": scan.quality.height,
        }
        if scan.quality
        else None,
        "prediction": {
            "status": scan.prediction.status,
            "observations": scan.prediction.observations,
            "scores": scan.prediction.scores,
        }
        if scan.prediction
        else None,
        "image_stored": scan.image is not None,
    }


@router.get("/export")
def export_my_data(request: Request, user: CurrentUser, db: DbSession):
    """Return everything the system holds about the caller, as JSON.

    This is a machine-readable export, not a formatted report. Fields that are
    not personal data (password hashes, refresh-token hashes, other users' ids)
    are deliberately absent.
    """
    rate_limit_check("account_export", client_key(user_id=user.id))
    scans = db.scalars(select(SkinScan).where(SkinScan.user_id == user.id)).all()
    orders = db.scalars(select(Order).where(Order.user_id == user.id)).all()
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    seller = db.scalar(select(Seller).where(Seller.user_id == user.id))
    credential = db.scalar(select(TwoFactorCredential).where(TwoFactorCredential.user_id == user.id))

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "format_version": 1,
        "account": {
            "id": user.id,
            "email": user.email,
            "is_active": user.is_active,
            "created_at": user.created_at.isoformat() if user.created_at else None,
            "roles": sorted({assignment.role.name for assignment in user.roles if assignment.role}),
        },
        "profile": {
            "display_name": user.profile.display_name if user.profile else None,
        },
        "skin_profile": {
            "skin_type_self_reported": user.skin_profile.skin_type_self_reported if user.skin_profile else None,
            "primary_concerns": user.skin_profile.primary_concerns if user.skin_profile else [],
            "sensitivity_self_reported": user.skin_profile.sensitivity_self_reported if user.skin_profile else None,
            "routine_preference": user.skin_profile.routine_preference if user.skin_profile else None,
            "budget_range": user.skin_profile.budget_range if user.skin_profile else None,
            "notes": user.skin_profile.notes if user.skin_profile else None,
        },
        "consents": [
            {"consent_type": item.consent_type, "granted": item.granted, "updated_at": item.updated_at.isoformat()}
            for item in db.scalars(select(Consent).where(Consent.user_id == user.id)).all()
        ],
        "scans": [_scan_payload(scan) for scan in scans],
        "owned_products": [
            {
                "id": item.id,
                "product_id": item.product_id,
                "opened_at": item.opened_at.isoformat() if item.opened_at else None,
                "expiry_at": item.expiry_at.isoformat() if item.expiry_at else None,
                "favorite": item.favorite,
                "notes": item.notes,
                "active": item.active,
            }
            for item in db.scalars(select(OwnedProduct).where(OwnedProduct.user_id == user.id)).all()
        ],
        "orders": [
            {
                "id": order.id,
                "status": order.status,
                "total": order.total,
                "created_at": order.created_at.isoformat() if order.created_at else None,
                "items": [
                    {"product_id": item.product_id, "quantity": item.quantity, "unit_price": item.unit_price}
                    for item in db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all()
                ],
            }
            for order in orders
        ],
        "cart_items": [
            {"product_id": item.product_id, "quantity": item.quantity}
            for item in (
                db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all() if cart else []
            )
        ],
        "community": {
            "posts": [
                {"id": post.id, "title": post.title, "body": post.body, "category": post.category, "status": post.status}
                for post in db.scalars(select(CommunityPost).where(CommunityPost.author_id == user.id)).all()
            ],
            "comments": [
                {"id": comment.id, "post_id": comment.post_id, "body": comment.body}
                for comment in db.scalars(select(CommunityComment).where(CommunityComment.author_id == user.id)).all()
            ],
            "reports": [
                {"id": report.id, "post_id": report.post_id, "reason": report.reason, "status": report.status}
                for report in db.scalars(select(CommunityReport).where(CommunityReport.reporter_id == user.id)).all()
            ],
        },
        "notifications": [
            {"type": item.notification_type, "title": item.title, "body": item.body, "read_at": item.read_at}
            for item in db.scalars(select(Notification).where(Notification.user_id == user.id)).all()
        ],
        "seller": {"business_name": seller.business_name, "status": seller.status} if seller else None,
        # Whether a second factor exists, but never the secret or the recovery
        # code hashes: those are credentials, not personal data, and exporting
        # them would turn a data export into a 2FA bypass.
        "two_factor": {
            "enabled": bool(credential and credential.enabled),
            "confirmed_at": credential.confirmed_at.isoformat()
            if credential and credential.enabled and credential.confirmed_at
            else None,
            "recovery_codes_remaining": len(credential.recovery_code_hashes or []) if credential else 0,
        },
        "active_sessions": db.scalar(
            select(func.count())
            .select_from(UserSession)
            .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        ),
    }


@router.delete("")
def delete_my_account(payload: DeleteAccountRequest, request: Request, user: CurrentUser, db: DbSession):
    """Permanently delete the caller's account and everything attached to it.

    Requires the current password. A bearer token alone is not enough: an access
    token is short-lived but not proof of presence, and deletion is
    irreversible.
    """
    rate_limit_check("account_delete", client_key(user_id=user.id))
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Password is incorrect")

    # Unlink stored images before the rows disappear, otherwise the files leak.
    storage_path = settings.local_storage_path
    removed_images = 0
    scan_ids = [
        scan.id for scan in db.scalars(select(SkinScan).where(SkinScan.user_id == user.id)).all()
    ]
    if scan_ids:
        for image in db.scalars(select(ScanImage).where(ScanImage.scan_id.in_(scan_ids))).all():
            stored = storage_path / image.storage_key
            if stored.is_file():
                stored.unlink()
                removed_images += 1

    email = user.email
    user_id = user.id

    # Deleting the user row cascades to sessions, consents, scans, orders,
    # community rows and the rest. The audit row is written first and survives
    # because audit_logs.actor_user_id is ON DELETE SET NULL.
    record_audit(
        db,
        action="ACCOUNT_DELETED",
        actor_user_id=user_id,
        entity_type="user",
        entity_id=user_id,
        details={"self_service": True, "images_unlinked": removed_images},
    )
    db.delete(user)
    db.commit()

    return {"success": True, "deleted_user_id": user_id, "images_unlinked": removed_images}
