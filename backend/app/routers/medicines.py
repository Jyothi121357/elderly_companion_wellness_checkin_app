"""Medicines: family sets them up, the elder marks each dose as taken."""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.config import get_settings
from app.models import Medicine, MedicineLog, MedicineLogStatus, User, utcnow
from app.schemas import DoseOut, DoseTake, MedicineIn, MedicineOut, MedicineUpdate, StockAdd, times_to_str
from app.security import get_current_user, get_elder_or_404, require_family
from app.services.escalation import elder_local_now
from app.services.medicines import check_stock, todays_doses

router = APIRouter(prefix="/elders/{elder_id}/medicines", tags=["medicines"])


def to_out(med: Medicine) -> MedicineOut:
    out = MedicineOut.model_validate(med)
    out.days_left = med.remaining_days()
    out.low_stock = out.days_left is not None and out.days_left <= get_settings().low_stock_days
    return out


def _get_medicine(db: Session, elder_id: int, medicine_id: int) -> Medicine:
    med = db.get(Medicine, medicine_id)
    if med is None or med.elder_id != elder_id:
        raise HTTPException(status_code=404, detail="Medicine not found")
    return med


@router.get("", response_model=list[MedicineOut])
def list_medicines(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    meds = db.scalars(
        select(Medicine).where(Medicine.elder_id == elder.id).order_by(Medicine.is_active.desc(), Medicine.name)
    ).all()
    return [to_out(m) for m in meds]


@router.post("", response_model=MedicineOut, status_code=201)
def add_medicine(elder_id: int, body: MedicineIn, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    med = Medicine(elder_id=elder.id, name=body.name, dose=body.dose,
                   times=times_to_str(body.times), instructions=body.instructions,
                   category=body.category, tablets_per_dose=body.tablets_per_dose, stock=body.stock)
    db.add(med)
    db.flush()
    check_stock(db, elder, med)  # warn straight away if they're already running low
    db.commit()
    db.refresh(med)
    return to_out(med)


@router.patch("/{medicine_id}", response_model=MedicineOut)
def update_medicine(elder_id: int, medicine_id: int, body: MedicineUpdate,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    med = _get_medicine(db, elder.id, medicine_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("times") is not None:
        changes["times"] = times_to_str(changes["times"])
    for field, value in changes.items():
        if value is not None:
            setattr(med, field, value)
    if "stock" in changes or "tablets_per_dose" in changes or "times" in changes:
        check_stock(db, elder, med, refilled=True)
    db.commit()
    db.refresh(med)
    return to_out(med)


@router.delete("/{medicine_id}", status_code=204)
def delete_medicine(elder_id: int, medicine_id: int, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    db.delete(_get_medicine(db, elder.id, medicine_id))
    db.commit()
    return Response(status_code=204)


@router.post("/{medicine_id}/stock", response_model=MedicineOut)
def add_stock(elder_id: int, medicine_id: int, body: StockAdd,
              user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Bought more tablets. Either the family or the elder can record it."""
    elder = get_elder_or_404(db, user, elder_id)
    med = _get_medicine(db, elder.id, medicine_id)
    added = body.tablets if body.tablets is not None else body.days * med.tablets_per_day()
    med.stock = (med.stock or 0) + added
    check_stock(db, elder, med, refilled=True)
    db.commit()
    db.refresh(med)
    return to_out(med)


@router.get("/today", response_model=list[DoseOut])
def today(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return todays_doses(db, get_elder_or_404(db, user, elder_id))


@router.post("/{medicine_id}/take", response_model=DoseOut)
def take_dose(elder_id: int, medicine_id: int, body: DoseTake,
              user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Mark today's dose at `scheduled_time` as taken (also allowed after it was marked missed)."""
    elder = get_elder_or_404(db, user, elder_id)
    med = _get_medicine(db, elder.id, medicine_id)
    slot = body.scheduled_time.replace(second=0, microsecond=0)
    if not med.is_active or slot not in med.time_list():
        raise HTTPException(status_code=400, detail="This medicine isn't scheduled at that time")

    today = elder_local_now(elder, utcnow()).date()
    log = db.scalars(select(MedicineLog).where(
        MedicineLog.medicine_id == med.id, MedicineLog.local_date == today, MedicineLog.scheduled_time == slot
    )).first()
    if log is not None and log.status == MedicineLogStatus.taken:
        raise HTTPException(status_code=409, detail="This dose is already marked as taken")
    if log is None:
        log = MedicineLog(medicine_id=med.id, elder_id=elder.id, local_date=today, scheduled_time=slot,
                          status=MedicineLogStatus.taken)
        db.add(log)
    log.status = MedicineLogStatus.taken  # a dose marked "missed" can still be taken late
    log.taken_at = utcnow()
    if med.stock is not None:
        med.stock = max(0.0, med.stock - med.tablets_per_dose)
        check_stock(db, elder, med)
    db.commit()
    return DoseOut(medicine_id=med.id, name=med.name, dose=med.dose, instructions=med.instructions,
                   scheduled_time=slot, status="taken", taken_at=log.taken_at)
