"""Phone OTP login, JWT tokens, and access checks."""
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import CareLink, Elder, OtpCode, User, utcnow

logger = logging.getLogger(__name__)
settings = get_settings()
bearer = HTTPBearer(auto_error=False)


# ---------- OTP ----------
def _hash_code(phone: str, code: str) -> str:
    # Bind the hash to the phone number and the server secret
    return hmac.new(settings.jwt_secret.encode(), f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def create_otp(db: Session, phone: str) -> str:
    """Create a 6-digit OTP, invalidating any earlier unused codes for this phone."""
    for old in db.scalars(select(OtpCode).where(OtpCode.phone == phone, OtpCode.consumed.is_(False))):
        old.consumed = True
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(
        OtpCode(
            phone=phone,
            code_hash=_hash_code(phone, code),
            expires_at=utcnow() + timedelta(minutes=settings.otp_expire_minutes),
        )
    )
    db.commit()
    return code


def verify_otp(db: Session, phone: str, code: str) -> bool:
    otp = db.scalars(
        select(OtpCode)
        .where(OtpCode.phone == phone, OtpCode.consumed.is_(False))
        .order_by(OtpCode.id.desc())
    ).first()
    if otp is None or otp.expires_at < utcnow() or otp.attempts >= settings.otp_max_attempts:
        return False
    otp.attempts += 1
    ok = hmac.compare_digest(otp.code_hash, _hash_code(phone, code))
    if ok:
        # Used up only when the login itself is saved (the caller commits), so if anything fails
        # after this point the same code still works on the next try.
        otp.consumed = True
        db.flush()
    else:
        db.commit()  # a wrong guess always counts
    return ok


# ---------- JWT ----------
def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=settings.jwt_expire_minutes)}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if creds is None:
        raise unauthorized
    try:
        payload = jwt.decode(creds.credentials, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized
    user = db.get(User, user_id)
    if user is None:
        raise unauthorized
    return user


# ---------- Access control ----------
def can_access_elder(db: Session, user: User, elder: Elder) -> bool:
    """A user can access an elder if they are that elder, or are linked as family/caregiver."""
    if elder.user_id == user.id:
        return True
    return (
        db.scalar(select(CareLink.id).where(CareLink.user_id == user.id, CareLink.elder_id == elder.id))
        is not None
    )


def get_elder_or_404(db: Session, user: User, elder_id: int) -> Elder:
    elder = db.get(Elder, elder_id)
    # Same 404 whether it doesn't exist or isn't theirs, so IDs can't be probed
    if elder is None or not can_access_elder(db, user, elder):
        raise HTTPException(status_code=404, detail="Elder not found")
    return elder


def require_family(db: Session, user: User, elder: Elder) -> None:
    """Settings changes are for linked family/caregivers, not the elder's own app."""
    linked = db.scalar(select(CareLink.id).where(CareLink.user_id == user.id, CareLink.elder_id == elder.id))
    if linked is None:
        raise HTTPException(status_code=403, detail="Only linked family members can do this")
