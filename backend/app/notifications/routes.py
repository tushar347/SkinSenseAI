from fastapi import APIRouter
from sqlalchemy import select

from backend.app.api.deps import CurrentUser, DbSession
from backend.app.db.models import Notification, NotificationPreference


router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


@router.get("")
def notifications(user: CurrentUser, db: DbSession):
    return db.scalars(select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc())).all()


@router.get("/preferences")
def preferences(user: CurrentUser, db: DbSession):
    preference = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == user.id))
    if preference is None:
        preference = NotificationPreference(user_id=user.id, preferences={})
        db.add(preference)
        db.commit()
        db.refresh(preference)
    return preference.preferences