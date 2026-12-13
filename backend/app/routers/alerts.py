"""SOS, fall alerts, and alert handling by family."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from datetime import timedelta

from app.models import Alert, AlertStatus, AlertType, CareLink, Elder, User, utcnow
from app.schemas import AlertOut, EmergencyOut, LocationIn, ResolveIn
from app.security import get_current_user, get_elder_or_404
from app.services.escalation import cancel_emergency, raise_emergency

router = APIRouter(tags=["alerts"])


@router.post("/elders/{elder_id}/sos", response_model=AlertOut, status_code=201)
def sos(elder_id: int, body: LocationIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    return raise_emergency(db, elder, AlertType.sos, body.latitude, body.longitude)


@router.post("/elders/{elder_id}/fall", response_model=AlertOut, status_code=201)
def fall(elder_id: int, body: LocationIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Called by the elder's app after a detected fall and an unanswered 'Are you okay?' countdown."""
    elder = get_elder_or_404(db, user, elder_id)
    if elder.user_id != user.id:
        raise HTTPException(status_code=403, detail="Fall alerts come from the elder's device")
    return raise_emergency(db, elder, AlertType.fall, body.latitude, body.longitude)


@router.post("/alerts/{alert_id}/cancel", response_model=AlertOut)
def cancel(alert_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """'I'm safe': the elder cancels their own SOS or fall alert; the family is told straight away."""
    alert = _get_alert(db, user, alert_id)
    elder = db.get(Elder, alert.elder_id)
    if elder.user_id != user.id:
        raise HTTPException(status_code=403, detail="Only the elder's own phone can cancel this")
    if alert.type not in (AlertType.sos, AlertType.fall):
        raise HTTPException(status_code=400, detail="Only SOS and fall alerts can be cancelled")
    if alert.status == AlertStatus.resolved:
        raise HTTPException(status_code=400, detail="Alert already resolved")
    return cancel_emergency(db, alert, elder)


@router.get("/emergencies", response_model=list[EmergencyOut])
def open_emergencies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """SOS and fall alerts from the last day that nobody has answered yet, for every elder you look after.
    The family app asks every few seconds and rings an alarm while there are any."""
    since = utcnow() - timedelta(hours=24)
    rows = db.execute(select(Alert, Elder).join(Elder, Elder.id == Alert.elder_id)
                      .join(CareLink, CareLink.elder_id == Elder.id).where(
        CareLink.user_id == user.id, Alert.type.in_([AlertType.sos, AlertType.fall]),
        Alert.status == AlertStatus.open, Alert.created_at >= since).order_by(Alert.created_at.desc())).all()
    return [EmergencyOut(id=a.id, elder_id=e.id, elder_name=e.name, elder_phone=e.phone, type=a.type,
                         created_at=a.created_at, latitude=a.latitude, longitude=a.longitude) for a, e in rows]


@router.get("/elders/{elder_id}/alerts", response_model=list[AlertOut])
def list_alerts(elder_id: int, status: AlertStatus | None = None, limit: int = Query(50, ge=1, le=200),
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    q = select(Alert).where(Alert.elder_id == elder.id)
    if status is not None:
        q = q.where(Alert.status == status)
    return db.scalars(q.order_by(Alert.created_at.desc()).limit(limit)).all()


def _get_alert(db: Session, user: User, alert_id: int) -> Alert:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    get_elder_or_404(db, user, alert.elder_id)  # access check
    return alert


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertOut)
def acknowledge(alert_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """'I'm handling it' - stops further escalation."""
    alert = _get_alert(db, user, alert_id)
    if alert.status == AlertStatus.resolved:
        raise HTTPException(status_code=400, detail="Alert already resolved")
    alert.status = AlertStatus.acknowledged
    alert.acknowledged_by = user.id
    alert.acknowledged_at = utcnow()
    db.commit()
    db.refresh(alert)
    return alert


@router.post("/alerts/{alert_id}/resolve", response_model=AlertOut)
def resolve(alert_id: int, body: ResolveIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    alert = _get_alert(db, user, alert_id)
    if alert.status == AlertStatus.resolved:
        raise HTTPException(status_code=400, detail="Alert already resolved")
    alert.status = AlertStatus.resolved
    alert.resolved_at = utcnow()
    alert.resolution_note = body.note
    if alert.acknowledged_by is None:
        alert.acknowledged_by = user.id
        alert.acknowledged_at = alert.resolved_at
    db.commit()
    db.refresh(alert)
    return alert
