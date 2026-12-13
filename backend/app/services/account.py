"""Deleting an account and the data that goes with it ("Delete my account" in the app).

- An elder deleting their account removes their whole record: check-ins, alerts, medicines,
  reminders, contacts and family links.
- A family member deleting their account removes their login. Any elder that nobody else in the
  family looks after is removed too, so no health data is left behind without an owner.
"""
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models import (Alert, AlertEvent, CareLink, CheckIn, Elder, MedicineLog, OtpCode, PushSubscription,
                        SetupLink, User, VoiceCall)


def delete_elder_data(db: Session, elder: Elder) -> None:
    """Remove one elder and everything recorded about them."""
    alert_ids = select(Alert.id).where(Alert.elder_id == elder.id)
    db.execute(delete(AlertEvent).where(AlertEvent.alert_id.in_(alert_ids)))
    db.execute(delete(Alert).where(Alert.elder_id == elder.id))
    db.execute(delete(VoiceCall).where(VoiceCall.elder_id == elder.id))
    db.execute(delete(MedicineLog).where(MedicineLog.elder_id == elder.id))
    db.execute(delete(CheckIn).where(CheckIn.elder_id == elder.id))
    db.execute(delete(SetupLink).where(SetupLink.elder_id == elder.id))
    elder_user_id = elder.user_id
    db.delete(elder)  # also removes contacts, family links, medicines and reminders
    db.flush()
    if elder_user_id is not None:  # the elder's own login goes too
        elder_user = db.get(User, elder_user_id)
        if elder_user is not None:
            _delete_login(db, elder_user)


def _delete_login(db: Session, user: User) -> None:
    db.execute(update(Alert).where(Alert.acknowledged_by == user.id).values(acknowledged_by=None))
    db.execute(delete(PushSubscription).where(PushSubscription.user_id == user.id))
    db.execute(update(SetupLink).where(SetupLink.created_by == user.id).values(created_by=None))
    for target in (user.phone, user.email):
        if target:
            db.execute(delete(OtpCode).where(OtpCode.phone == target))  # "phone" holds the email too
    db.delete(user)
    db.flush()


def delete_account(db: Session, user: User) -> int:
    """Delete this user and their data. Returns how many elder records were removed."""
    removed = 0
    own = db.scalars(select(Elder).where(Elder.user_id == user.id)).first()
    if own is not None:  # an elder deleting themselves
        delete_elder_data(db, own)  # also deletes this login
        db.commit()
        return 1
    elder_ids = [link.elder_id for link in user.care_links]
    for elder_id in elder_ids:
        others = db.scalar(select(CareLink.id).where(CareLink.elder_id == elder_id, CareLink.user_id != user.id))
        if others is None:
            elder = db.get(Elder, elder_id)
            if elder is not None:
                delete_elder_data(db, elder)
                removed += 1
    db.refresh(user)
    _delete_login(db, user)
    db.commit()
    return removed
