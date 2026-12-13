"""Login with a 10-digit mobile number or an email address + a one-time code."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import PRIVACY_POLICY_VERSION, Elder, User, UserRole, utcnow
from app.schemas import (ConsentIn, DeleteAccountIn, OtpRequest, OtpRequestResponse, OtpVerify, TokenResponse,
                         UserOut, UserSettingsIn)
from app.security import create_access_token, create_otp, get_current_user, verify_otp
from app.services.account import delete_account
from app.services.notifications import send_login_code_email, send_login_code_sms, sms_login_available

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger(__name__)
NO_SMS_LOGIN = ("Login with a mobile number isn't available yet. Family members: use the Email tab. "
                "Elders: ask your family to set up this phone with the QR code from their app (People page).")


@router.post("/request-otp", response_model=OtpRequestResponse)
def request_otp(body: OtpRequest, db: Session = Depends(get_db)):
    settings = get_settings()
    if body.phone and not settings.otp_dev_mode and not sms_login_available():
        # No SMS service yet: say what to do instead of failing to send
        raise HTTPException(status_code=503, detail=NO_SMS_LOGIN)
    code = create_otp(db, body.target)
    # Email codes go by email (Gmail or AWS SES); mobile codes go by SMS (Fast2SMS)
    result = send_login_code_email(body.email, code) if body.email else send_login_code_sms(body.phone, code)
    if not result.success and not settings.otp_dev_mode:
        if body.phone:
            raise HTTPException(status_code=503, detail="We couldn't text the code right now. Please try again, "
                                                        "or log in with your email.")
        raise HTTPException(status_code=503, detail="We couldn't send the email right now. Please try again.")
    if settings.otp_dev_mode:
        logger.warning("DEV OTP for %s: %s", body.target, code)
    # Demo mode shows the code on screen only where it couldn't really be delivered: mobile numbers
    # (SMS isn't set up yet), test runs that only print messages, or an email that failed to send.
    # A code that really went out by email stays in the inbox.
    emailed = bool(body.email) and result.success and settings.notify_mode == "live"
    show_code = settings.otp_dev_mode and not emailed
    # TODO (production): rate-limit code requests per phone/email
    return OtpRequestResponse(
        message="Code sent",
        sent_to=body.target,
        expires_in_seconds=settings.otp_expire_minutes * 60,
        dev_otp=code if show_code else None,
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

    db.flush()
    linked = db.scalar(select(Elder).where(Elder.user_id == user.id))
    response = TokenResponse(
        access_token=create_access_token(user.id),
        user=UserOut.model_validate(user),
        elder_id=linked.id if linked else None,
    )
    db.commit()  # only now is the code used up, so a failure above leaves it usable
    return response


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(body: UserSettingsIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Change your own settings (for now: the weekly summary email on or off)."""
    if body.weekly_summary is not None:
        user.weekly_summary = body.weekly_summary
    db.commit()
    return user


@router.post("/consent", response_model=UserOut)
def consent(body: ConsentIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Record that the user agreed to the privacy policy and terms (shown once after the first login)."""
    if not body.agree:
        raise HTTPException(status_code=400, detail="You need to agree to use Elder Companion")
    user.consent_at = utcnow()
    user.consent_version = PRIVACY_POLICY_VERSION
    db.commit()
    return user


@router.delete("/me", status_code=204)
def delete_me(body: DeleteAccountIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Delete this account and its data. Elders that nobody else in the family looks after are deleted too."""
    if body.confirm.strip().upper() != "DELETE":
        raise HTTPException(status_code=400, detail='Type DELETE to confirm')
    removed = delete_account(db, user)
    logger.info("Account %s deleted (%s elder record(s) removed)", user.id, removed)
    return Response(status_code=204)
