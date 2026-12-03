"""Elder profiles and emergency contacts (managed by family members)."""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CareLink, Elder, EmergencyContact, User, UserRole
from app.schemas import ContactIn, ContactOut, ContactUpdate, ElderCreate, ElderOut, ElderUpdate
from app.security import get_current_user, get_elder_or_404, require_family

router = APIRouter(prefix="/elders", tags=["elders"])


def to_out(elder: Elder) -> ElderOut:
    out = ElderOut.model_validate(elder)
    out.has_app = elder.user_id is not None
    return out


@router.post("", response_model=ElderOut, status_code=201)
def create_elder(body: ElderCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == UserRole.elder:
        raise HTTPException(status_code=403, detail="Elder accounts cannot add other elders")
    if body.phone == user.phone:
        raise HTTPException(status_code=400, detail="Use the elder's own phone number, not yours")

    elder = Elder(
        name=body.name,
        phone=body.phone,
        language=body.language,
        timezone=body.timezone,
        checkin_deadline=body.checkin_deadline,
    )
    # If the elder already has an app account, link it straight away
    existing = db.scalar(select(User).where(User.phone == body.phone))
    if existing is not None and not existing.care_links and \
            db.scalar(select(Elder.id).where(Elder.user_id == existing.id)) is None:
        elder.user_id = existing.id
        existing.role = UserRole.elder

    db.add(elder)
    db.flush()
    db.add(CareLink(user_id=user.id, elder_id=elder.id, relation=body.relation))
    for c in body.contacts:
        elder.contacts.append(EmergencyContact(**c.model_dump()))
    db.commit()
    db.refresh(elder)
    return to_out(elder)


@router.get("", response_model=list[ElderOut])
def list_elders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elders = db.scalars(
        select(Elder)
        .outerjoin(CareLink, CareLink.elder_id == Elder.id)
        .where((CareLink.user_id == user.id) | (Elder.user_id == user.id))
        .distinct()
        .order_by(Elder.id)
    )
    return [to_out(e) for e in elders]


@router.get("/{elder_id}", response_model=ElderOut)
def get_elder(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return to_out(get_elder_or_404(db, user, elder_id))


@router.patch("/{elder_id}", response_model=ElderOut)
def update_elder(elder_id: int, body: ElderUpdate, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    clearable = {"address", "date_of_birth", "doctor_name", "doctor_phone", "notes"}
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is not None or field in clearable:  # optional details can be cleared
            setattr(elder, field, value)
    db.commit()
    db.refresh(elder)
    return to_out(elder)


# ---------- Emergency contacts ----------
@router.get("/{elder_id}/contacts", response_model=list[ContactOut])
def list_contacts(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return get_elder_or_404(db, user, elder_id).contacts


@router.post("/{elder_id}/contacts", response_model=ContactOut, status_code=201)
def add_contact(elder_id: int, body: ContactIn, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    if len(elder.contacts) >= 10:
        raise HTTPException(status_code=400, detail="Maximum 10 emergency contacts")
    contact = EmergencyContact(elder_id=elder.id, **body.model_dump())
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


@router.patch("/{elder_id}/contacts/{contact_id}", response_model=ContactOut)
def update_contact(elder_id: int, contact_id: int, body: ContactUpdate, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    contact = db.get(EmergencyContact, contact_id)
    if contact is None or contact.elder_id != elder.id:
        raise HTTPException(status_code=404, detail="Contact not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        if field in ("relation", "email"):
            setattr(contact, field, value or None)  # these can be cleared
        elif value is not None:
            setattr(contact, field, value)
    db.commit()
    db.refresh(contact)
    return contact


@router.delete("/{elder_id}/contacts/{contact_id}", status_code=204)
def delete_contact(elder_id: int, contact_id: int, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    contact = db.get(EmergencyContact, contact_id)
    if contact is None or contact.elder_id != elder.id:
        raise HTTPException(status_code=404, detail="Contact not found")
    db.delete(contact)
    db.commit()
    return Response(status_code=204)
