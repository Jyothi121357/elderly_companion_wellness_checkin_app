"""Login with a 10-digit mobile number or an email address + a one-time code."""
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Elder, User, UserRole
from app.schemas import OtpRequest, OtpRequestResponse, OtpVerify, TokenResponse, UserOut
from app.security import create_access_token, create_otp, get_current_user, verify_otp
from app.services.notifications import send_login_code_email, send_login_code_sms

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger(__name__)


@router.post("/request-otp", response_model=OtpRequestResponse)
def request_otp(body: OtpRequest, db: Session = Depends(get_db)):
    settings = get_settings()
    code = create_otp(db, body.target)
    # Email codes go by email (Gmail or AWS SES); mobile codes go by SMS (Fast2SMS)
    result = send_login_code_email(body.email, code) if body.email else send_login_code_sms(body.phone, code)
    if not result.success and not settings.otp_dev_mode:
        how = "email" if body.email else "SMS"
        raise HTTPException(status_code=503, detail=f"We couldn't send the {how} right now. Please try again.")
    if settings.otp_dev_mode:
        logger.warning("DEV OTP for %s: %s", body.target, code)
    # TODO (production): rate-limit code requests per phone/email
    return OtpRequestResponse(
        message="Code sent",
        sent_to=body.target,
        expires_in_seconds=settings.otp_expire_minutes * 60,
        dev_otp=code if settings.otp_dev_mode else None,
        delivered=result.success,
        delivery_error=(None if result.success else result.detail) if settings.otp_dev_mode else None,
    )


@router.post("/verify-otp", response_model=TokenResponse)
def verify(body: OtpVerify, db: Session = Depends(get_db)):
    if not verify_otp(db, body.target, body.code):
        raise HTTPException(status_code=400, detail="That code is wrong or has expired")

    if body.phone:
        user = db.scalar(select(User).where(User.phone == body.phone))
    else:
        user = db.scalar(select(User).where(User.email == body.email))
    if user is None:
        user = User(phone=body.phone, email=body.email, name=body.name)
        db.add(user)
        db.flush()
    elif body.name and not user.name:
        user.name = body.name

    # If a family member already registered this number as an elder, link the app to it
    elder = None
    if body.phone:
        elder = db.scalar(select(Elder).where(Elder.phone == body.phone, Elder.user_id.is_(None)))
    if elder is not None and not user.care_links:
        elder.user_id = user.id
        user.role = UserRole.elder
        user.language = elder.language
        user.name = user.name or elder.name

    db.commit()
    linked = db.scalar(select(Elder).where(Elder.user_id == user.id))
    return TokenResponse(
        access_token=create_access_token(user.id),
        user=UserOut.model_validate(user),
        elder_id=linked.id if linked else None,
    )


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user
