"""Setting up the elder's phone with a QR code.

A family member makes a one-time setup link on the People page; the app shows it as a QR code.
The elder's phone camera scans it, the web app opens on that phone already logged in as the elder,
and no login code (SMS or email) is needed. The link works once and expires after SETUP_LINK_HOURS.
Only a hash of the link's secret is stored, so even someone reading the database can't use it.
"""
import hashlib
import io
import logging
import secrets
from datetime import timedelta

import qrcode
import qrcode.image.svg
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Elder, SetupLink, User, UserRole, utcnow
from app.schemas import SetupLinkIn, SetupLinkOut, SetupLinkStatus, SetupLoginIn, TokenResponse, UserOut
from app.security import create_access_token, get_current_user, get_elder_or_404, require_family

router = APIRouter(tags=["setup"])
logger = logging.getLogger(__name__)
SETUP_LINK_HOURS = 24


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def qr_svg(text: str) -> str:
    """An SVG QR code (black on white, with the quiet border scanners need)."""
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, border=4,
                      error_correction=qrcode.constants.ERROR_CORRECT_M)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode()
    svg = svg[svg.index("<svg"):]  # drop the XML declaration so it can sit inside the page
    return svg.replace("<svg ", '<svg role="img" aria-label="QR code to set up the phone" ', 1)


def _cancel_active(db: Session, elder_id: int) -> None:
    db.execute(update(SetupLink).where(SetupLink.elder_id == elder_id, SetupLink.used_at.is_(None),
                                       SetupLink.cancelled.is_(False)).values(cancelled=True))


def _active(db: Session, elder_id: int) -> SetupLink | None:
    return db.scalars(select(SetupLink).where(
        SetupLink.elder_id == elder_id, SetupLink.used_at.is_(None), SetupLink.cancelled.is_(False),
        SetupLink.expires_at > utcnow()).order_by(SetupLink.id.desc())).first()


@router.post("/elders/{elder_id}/setup-link", response_model=SetupLinkOut, status_code=201)
def make_setup_link(elder_id: int, body: SetupLinkIn, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Make a new setup QR code for the elder's phone. Any earlier unused one stops working."""
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    _cancel_active(db, elder.id)
    token = secrets.token_urlsafe(24)
    link = SetupLink(elder_id=elder.id, token_hash=_hash(token), created_by=user.id,
                     expires_at=utcnow() + timedelta(hours=SETUP_LINK_HOURS))
    db.add(link)
    db.commit()
    url = f"{body.origin.rstrip('/')}/app/#/setup/{token}"
    return SetupLinkOut(url=url, qr_svg=qr_svg(url), expires_at=link.expires_at)


@router.get("/elders/{elder_id}/setup-link", response_model=SetupLinkStatus)
def setup_link_status(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    link = _active(db, elder.id)
    return SetupLinkStatus(active=link is not None, expires_at=link.expires_at if link else None)


@router.delete("/elders/{elder_id}/setup-link", status_code=204)
def cancel_setup_link(elder_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    elder = get_elder_or_404(db, user, elder_id)
    require_family(db, user, elder)
    _cancel_active(db, elder.id)
    db.commit()
    return Response(status_code=204)


def _elder_login(db: Session, elder: Elder) -> User:
    """The elder's own login, made now if they've never used the app."""
    if elder.user_id is not None:
        user = db.get(User, elder.user_id)
        if user is not None:
            return user
    user = db.scalar(select(User).where(User.phone == elder.phone))
    if user is not None and (user.care_links or db.scalar(select(Elder.id).where(Elder.user_id == user.id))):
        user = None  # that number belongs to a family member or another elder: make a separate login
    if user is None:
        free = db.scalar(select(User.id).where(User.phone == elder.phone)) is None
        user = User(phone=elder.phone if free else None, name=elder.name)
        db.add(user)
        db.flush()
    elder.user_id = user.id
    user.role = UserRole.elder
    user.language = elder.language
    user.name = user.name or elder.name
    return user


@router.post("/auth/setup-login", response_model=TokenResponse)
def setup_login(body: SetupLoginIn, db: Session = Depends(get_db)):
    """The elder's phone opened a setup QR code: log it in as the elder."""
    link = db.scalar(select(SetupLink).where(SetupLink.token_hash == _hash(body.token)))
    if (link is None or link.cancelled or link.used_at is not None or link.expires_at <= utcnow()):
        raise HTTPException(status_code=400, detail="This setup code has expired or was already used. "
                                                    "Ask your family to make a new one in their app.")
    elder = db.get(Elder, link.elder_id)
    if elder is None or not elder.is_active:
        raise HTTPException(status_code=400, detail="This setup code is no longer valid.")
    user = _elder_login(db, elder)
    link.used_at = utcnow()
    db.commit()
    logger.info("Elder %s's phone set up with a QR code", elder.id)
    return TokenResponse(access_token=create_access_token(user.id), user=UserOut.model_validate(user),
                         elder_id=elder.id)
