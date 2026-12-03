"""Webhooks called by telephony providers (IVR "press 1" / missed-call check-ins).

This is how elders without a smartphone check in. The provider (e.g. Exotel)
calls this endpoint with the caller's number; it must send the shared secret
in the X-Webhook-Secret header.
"""
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import CheckInMethod, Elder, VoiceCall, utcnow
from app.routers.checkins import record_checkin
from app.schemas import CheckInCreate, IvrCheckIn, VoiceStatusIn

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/ivr/checkin")
def ivr_checkin(body: IvrCheckIn, x_webhook_secret: str = Header(default=""), db: Session = Depends(get_db)):
    if not hmac.compare_digest(x_webhook_secret, get_settings().webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
    if body.method not in (CheckInMethod.ivr, CheckInMethod.missed_call):
        raise HTTPException(status_code=400, detail="Method must be 'ivr' or 'missed_call'")
    if body.method == CheckInMethod.ivr and body.digit != "1":
        return {"ok": True, "checked_in": False, "detail": "Caller did not press 1"}

    elders = db.scalars(select(Elder).where(Elder.phone == body.phone, Elder.is_active.is_(True))).all()
    if not elders:
        return {"ok": True, "checked_in": False, "detail": "Unknown number"}
    for elder in elders:
        record_checkin(db, elder, CheckInCreate(method=body.method))
    return {"ok": True, "checked_in": True, "elder_ids": [e.id for e in elders]}


@router.post("/voice/status")
def voice_status(body: VoiceStatusIn, x_webhook_secret: str = Header(default=""), db: Session = Depends(get_db)):
    """The calling service tells us how a reminder call went. Pressing 1 on a check-in call = checked in."""
    if not hmac.compare_digest(x_webhook_secret, get_settings().webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
    call = db.get(VoiceCall, body.call_id)
    if call is None:
        raise HTTPException(status_code=404, detail="Unknown call")
    if body.status not in ("answered", "no_answer", "failed"):
        raise HTTPException(status_code=400, detail="Status must be answered, no_answer or failed")
    call.status = body.status
    checked_in = False
    if body.status == "answered" and body.digit == "1":
        call.status = "pressed_1"
        if call.reminder is not None and call.reminder.kind == "checkin":
            record_checkin(db, call.reminder.elder, CheckInCreate(method=CheckInMethod.ivr))
            checked_in = True
    call.updated_at = utcnow()
    db.commit()
    return {"ok": True, "status": call.status, "checked_in": checked_in}
