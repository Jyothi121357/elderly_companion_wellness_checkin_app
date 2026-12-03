"""Notifications: every alert for every elder the user looks after, in one place (the bell)."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Alert, CareLink, Elder, User, utcnow
from app.schemas import AlertOut, NotificationOut, NotificationsOut
from app.security import get_current_user

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _my_elder_ids(user: User):
    """Elders this user looks after (as family) or is (as the elder)."""
    linked = select(CareLink.elder_id).where(CareLink.user_id == user.id)
    own = select(Elder.id).where(Elder.user_id == user.id)
    return linked.union(own)


def _seen_since(user: User):
    return user.alerts_seen_at or user.created_at


def _unread_count(db: Session, user: User) -> int:
    return db.scalar(select(func.count(Alert.id)).where(
        Alert.elder_id.in_(_my_elder_ids(user)), Alert.created_at > _seen_since(user))) or 0


@router.get("", response_model=NotificationsOut)
def list_notifications(limit: int = Query(100, ge=1, le=300), user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    rows = db.execute(
        select(Alert, Elder.name).join(Elder, Elder.id == Alert.elder_id)
        .where(Alert.elder_id.in_(_my_elder_ids(user)))
        .order_by(Alert.created_at.desc()).limit(limit)
    ).all()
    since = _seen_since(user)
    items = [
        NotificationOut(**AlertOut.model_validate(alert).model_dump(), elder_name=elder_name,
                        unread=alert.created_at > since)
        for alert, elder_name in rows
    ]
    return NotificationsOut(unread=_unread_count(db, user), items=items)


@router.get("/count")
def unread_count(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"unread": _unread_count(db, user)}


@router.post("/seen")
def mark_seen(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Opening the Notifications page clears the red number on the bell."""
    user.alerts_seen_at = utcnow()
    db.commit()
    return {"unread": 0}
