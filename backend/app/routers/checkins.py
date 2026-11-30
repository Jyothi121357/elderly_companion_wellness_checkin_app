"""Daily check-ins and today's status."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Alert, AlertStatus, CheckIn, CheckInMethod, User, utcnow
from app.schemas import AlertOut, CheckInCreate, CheckInOut, ElderStatus
from app.security import get_current_user, get_elder_or_404
from app.services.escalation import elder_local_now, has_checked_in, resolve_missed_alerts

router = APIRouter(prefix="/elders/{elder_id}", tags=["check-ins"])


def record_checkin(db: Session, elder, body: CheckInCreate) -> CheckIn:
    """Shared by the app endpoint and the IVR webhook."""
    today = elder_local_now(elder, utcnow()).date()
    checkin = CheckIn(elder_id=elder.id, local_date=today, **body.model_dump())
    db.add(checkin)
    resolve_missed_alerts(db, elder.id, today, note=f"Elder checked in ({body.method.value})")
    db.commit()
    db.refresh(checkin)
    return checkin


@router.post("/checkins", response_model=CheckInOut, status_code=201)
def create_checkin(elder_id: int, body: CheckInCreate, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    is_elder = elder.user_id == user.id
    # Family can only log a "caregiver" check-in (they spoke to the elder); the rest come from the elder
    if not is_elder and body.method != CheckInMethod.caregiver:
        raise HTTPException(status_code=400, detail="Family members must use method 'caregiver'")
    if is_elder and body.method in (CheckInMethod.caregiver, CheckInMethod.ivr, CheckInMethod.missed_call):
        raise HTTPException(status_code=400, detail="Invalid method for the elder app")
    return record_checkin(db, elder, body)


@router.get("/checkins", response_model=list[CheckInOut])
def list_checkins(elder_id: int, days: int = Query(7, ge=1, le=90),
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    since = elder_local_now(elder, utcnow()).date() - timedelta(days=days - 1)
    return db.scalars(
        select(CheckIn)
        .where(CheckIn.elder_id == elder.id, CheckIn.local_date >= since)
        .order_by(CheckIn.created_at.desc())
    ).all()


@router.get("/status", response_model=ElderStatus)
def status(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    local_now = elder_local_now(elder, utcnow())
    today = local_now.date()
    deadline = datetime.combine(today, elder.checkin_deadline, tzinfo=local_now.tzinfo)
    last = db.scalars(
        select(CheckIn).where(CheckIn.elder_id == elder.id).order_by(CheckIn.created_at.desc())
    ).first()
    open_alerts = db.scalars(
        select(Alert)
        .where(Alert.elder_id == elder.id, Alert.status != AlertStatus.resolved)
        .order_by(Alert.created_at.desc())
    ).all()
    return ElderStatus(
        elder_id=elder.id,
        local_date=today,
        checkin_deadline=elder.checkin_deadline,
        checked_in_today=has_checked_in(db, elder.id, today),
        deadline_passed=local_now >= deadline,
        last_checkin=CheckInOut.model_validate(last) if last else None,
        open_alerts=[AlertOut.model_validate(a) for a in open_alerts],
    )
