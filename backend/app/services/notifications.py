"""Sending alerts to people.

Each message is tried on a list of channels in order (e.g. WhatsApp, then SMS,
then an automated voice call) until one succeeds. Every attempt is recorded as
an AlertEvent so the family can see exactly who was told what, and when.

NOTIFY_MODE=console  -> every channel just logs the message (for development)
NOTIFY_MODE=live     -> email is sent from Gmail (App Password) or AWS SES, and
                        SMS through Fast2SMS. WhatsApp is a stub until a provider
                        account is set up; it reports "not configured" and fails.
"""
import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Alert, AlertEvent, Elder, EmergencyContact

logger = logging.getLogger("notifications")


@dataclass
class SendResult:
    success: bool
    detail: str = ""


class Provider(Protocol):
    channel: str

    def send(self, to: str, message: str) -> SendResult: ...


class ConsoleProvider:
    def __init__(self, channel: str):
        self.channel = channel

    def send(self, to: str, message: str) -> SendResult:
        logger.warning("[%s -> %s] %s", self.channel.upper(), to, message)
        return SendResult(True, "logged to console")


class NotConfiguredProvider:
    """Placeholder for a real provider that hasn't been set up yet."""

    def __init__(self, channel: str):
        self.channel = channel

    def send(self, to: str, message: str) -> SendResult:
        return SendResult(False, f"{self.channel} provider not configured")


EMAIL_FOOTER = "\n\n- Elder Companion\nYou're getting this because you're an emergency contact."


@lru_cache
def _ses_client():
    import boto3  # imported here so the app runs without AWS in console mode
    s = get_settings()
    keys = {}
    if s.aws_access_key_id and s.aws_secret_access_key:
        # Keys from .env. (Without them, boto3 falls back to AWS's own config, e.g. on a server.)
        keys = {"aws_access_key_id": s.aws_access_key_id, "aws_secret_access_key": s.aws_secret_access_key}
    return boto3.client("ses", region_name=s.aws_region, **keys)


class SesEmailProvider:
    """Sends alert emails through AWS SES."""

    channel = "email"

    def send(self, to: str, message: str, footer: str = EMAIL_FOOTER, subject: str | None = None) -> SendResult:
        sender = get_settings().ses_from_email
        if not sender:
            return SendResult(False, "SES_FROM_EMAIL is not set")
        subject = subject or "Elder Companion: " + message.split(". ")[0][:90]
        resp = _ses_client().send_email(
            Source=sender,
            Destination={"ToAddresses": [to]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {"Text": {"Data": message + footer, "Charset": "UTF-8"}},
            },
        )
        return SendResult(True, f"SES message {resp['MessageId']}")


class GmailEmailProvider:
    """Sends emails from a Gmail account using a Google App Password (works for any recipient).

    Gmail allows roughly 500 emails a day from a normal account - plenty for testing and a pilot.
    """

    channel = "email"
    HOST, PORT = "smtp.gmail.com", 587

    def send(self, to: str, message: str, footer: str = EMAIL_FOOTER, subject: str | None = None) -> SendResult:
        import smtplib
        from email.message import EmailMessage
        from email.utils import formataddr
        s = get_settings()
        address, password = s.gmail_address.strip(), s.gmail_app_password.replace(" ", "")
        if not address or not password:
            return SendResult(False, "GMAIL_ADDRESS or GMAIL_APP_PASSWORD is not set")
        mail = EmailMessage()
        mail["From"] = formataddr(("Elder Companion", address))
        mail["To"] = to
        mail["Subject"] = subject or "Elder Companion: " + message.split(". ")[0][:90]
        mail.set_content(message + footer)
        try:
            with smtplib.SMTP(self.HOST, self.PORT, timeout=20) as smtp:
                smtp.starttls()
                smtp.login(address, password)
                smtp.send_message(mail)
        except smtplib.SMTPAuthenticationError:
            return SendResult(False, "Gmail refused the login: check GMAIL_ADDRESS and the App Password")
        return SendResult(True, f"sent from Gmail ({address})")


def email_provider():
    """The email sender chosen by EMAIL_PROVIDER (see config.py)."""
    s = get_settings()
    choice = s.email_provider.lower()
    if choice == "gmail" or (choice == "auto" and s.gmail_address and s.gmail_app_password):
        return GmailEmailProvider()
    return SesEmailProvider()


class Fast2SmsProvider:
    """Sends SMS to Indian mobile numbers through Fast2SMS."""

    channel = "sms"
    URL = "https://www.fast2sms.com/dev/bulkV2"

    def send(self, to: str, message: str) -> SendResult:
        import httpx  # imported here so the app runs without it in console mode
        settings = get_settings()
        if not settings.fast2sms_api_key:
            return SendResult(False, "FAST2SMS_API_KEY is not set")
        if not to.startswith("+91") or len(to) != 13:
            return SendResult(False, "SMS only goes to Indian (+91) mobile numbers")
        resp = httpx.post(self.URL, headers={"authorization": settings.fast2sms_api_key},
                          data={"route": settings.fast2sms_route, "message": message, "numbers": to[3:]},
                          timeout=15)
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if resp.status_code == 200 and data.get("return") is True:
            return SendResult(True, f"Fast2SMS request {data.get('request_id')}")
        return SendResult(False, f"Fast2SMS error {resp.status_code}: {data.get('message') or resp.text[:200]}")


def get_provider(channel: str) -> Provider:
    if get_settings().notify_mode == "console":
        return ConsoleProvider(channel)
    if channel == "email":
        return email_provider()
    if channel == "sms":
        return Fast2SmsProvider()
    # TODO: plug in more real providers here (WhatsApp Business API, push notifications)
    return NotConfiguredProvider(channel)


def send_login_code_email(to: str, code: str) -> SendResult:
    """Email a login code. In console mode it's only printed in the terminal."""
    message = (f"Your login code is {code}. It expires in {get_settings().otp_expire_minutes} minutes. "
               "If you didn't try to log in, you can ignore this email.")
    if get_settings().notify_mode == "console":
        logger.warning("[EMAIL -> %s] %s", to, message)
        return SendResult(True, "printed in the terminal (NOTIFY_MODE=console)")
    try:
        return email_provider().send(to, message, footer="\n\n- Elder Companion")
    except Exception as exc:
        logger.exception("Couldn't send login code to %s", to)
        return SendResult(False, f"{type(exc).__name__}: {exc}")


def send_email(to: str, subject: str, body: str, footer: str) -> SendResult:
    """Send one email (not tied to an alert). In console mode it's only printed in the terminal."""
    if get_settings().notify_mode == "console":
        logger.warning("[EMAIL -> %s] %s\n%s", to, subject, body)
        return SendResult(True, "printed in the terminal (NOTIFY_MODE=console)")
    try:
        return email_provider().send(to, body, footer=footer, subject=subject)
    except Exception as exc:
        logger.exception("Couldn't email %s", to)
        return SendResult(False, f"{type(exc).__name__}: {exc}")


def sms_login_available() -> bool:
    """Can login codes really be texted? (Live mode with a Fast2SMS key, or console mode for testing.)"""
    s = get_settings()
    return s.notify_mode == "console" or bool(s.fast2sms_api_key)


def send_login_code_sms(to: str, code: str) -> SendResult:
    """Text a login code to a mobile number. In console mode it's only printed in the terminal."""
    message = f"Your Elder Companion login code is {code}. It expires in {get_settings().otp_expire_minutes} minutes."
    if get_settings().notify_mode == "console":
        logger.warning("[SMS -> %s] %s", to, message)
        return SendResult(True, "printed in the terminal (NOTIFY_MODE=console)")
    try:
        return Fast2SmsProvider().send(to, message)
    except Exception as exc:
        logger.exception("Couldn't text login code to %s", to)
        return SendResult(False, f"{type(exc).__name__}: {exc}")


def channels_for_contact(contact: EmergencyContact) -> list[tuple[str, str]]:
    """(channel, address) pairs to try in order: email first if the contact has one."""
    targets = [("email", contact.email)] if contact.email else []
    if contact.whatsapp_enabled:
        targets.append(("whatsapp", contact.phone))
    return targets + [("sms", contact.phone), ("voice", contact.phone)]


def notify(db: Session, alert: Alert, message: str, targets: list[tuple[str, str]],
           contact: EmergencyContact | None = None, every_channel: bool = False) -> bool:
    """Try each (channel, recipient) in order until one succeeds. Returns True if delivered.
    every_channel=True (emergencies): send on every channel instead of stopping at the first success."""
    delivered = False
    for channel, recipient in targets:
        try:
            result = get_provider(channel).send(recipient, message)
        except Exception as exc:  # a provider crash must never stop escalation
            logger.exception("Provider %s crashed", channel)
            result = SendResult(False, f"error: {exc}")
        db.add(AlertEvent(
            alert_id=alert.id,
            contact_id=contact.id if contact else None,
            channel=channel,
            recipient=recipient,
            message=message,
            success=result.success,
            detail=result.detail,
        ))
        if result.success:
            delivered = True
            if not every_channel:
                break
    return delivered


def notify_elder(db: Session, alert: Alert, elder: Elder, message: str) -> bool:
    # Elders get a push/app reminder first, then an automated voice call
    return notify(db, alert, message, [("push", elder.phone), ("voice", elder.phone)])


def notify_contact(db: Session, alert: Alert, contact: EmergencyContact, message: str,
                   every_channel: bool = False) -> bool:
    return notify(db, alert, message, channels_for_contact(contact), contact, every_channel)


# ---------- Message templates ----------
# English only for now; translations (kn, hi, ...) come in a later phase.
def reach_links(elder: Elder) -> str:
    """Quick ways for family to reach the elder: a normal call or WhatsApp (video call is one tap from there)."""
    return f"Call {elder.name}: {elder.phone} | WhatsApp: https://wa.me/{elder.phone.lstrip('+')}"


def maps_link(lat: float | None, lng: float | None) -> str:
    if lat is None or lng is None:
        return "Location not available."
    return f"Location: https://maps.google.com/?q={lat},{lng}"


def msg_elder_reminder(elder: Elder) -> str:
    return f"Hello {elder.name}, please tap 'I'm okay' in the app or press 1 on the call to check in today."


def msg_missed_checkin(elder: Elder, minutes_late: int) -> str:
    return (
        f"⚠️ {elder.name} has not checked in today ({minutes_late} min past the "
        f"{elder.checkin_deadline.strftime('%H:%M')} deadline). Please call them.\n{reach_links(elder)}"
    )


def msg_sos(elder: Elder, lat: float | None, lng: float | None) -> str:
    return (f"🚨 SOS from {elder.name} ({elder.phone}). {maps_link(lat, lng)} Please contact them immediately.\n"
            f"{reach_links(elder)}")


def msg_medicine_reminder(elder: Elder, name: str, dose: str | None, instructions: str | None) -> str:
    what = f"{dose} of {name}" if dose else name
    extra = f" ({instructions})" if instructions else ""
    return f"💊 {elder.name}, it's time for {what}{extra}. Tap 'Taken' in the app after you take it."


def msg_fall(elder: Elder, lat: float | None, lng: float | None) -> str:
    return (
        f"🚨 Possible fall detected for {elder.name} ({elder.phone}) and they did not respond. "
        f"{maps_link(lat, lng)} Please contact them immediately.\n{reach_links(elder)}"
    )
