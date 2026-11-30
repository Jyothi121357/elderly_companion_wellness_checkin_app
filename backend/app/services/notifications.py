"""Sending alerts to people.

Each message is tried on a list of channels in order (e.g. WhatsApp, then SMS,
then an automated voice call) until one succeeds. Every attempt is recorded as
an AlertEvent so the family can see exactly who was told what, and when.

NOTIFY_MODE=console  -> every channel just logs the message (for development)
NOTIFY_MODE=live     -> real providers (WhatsApp/SMS/voice). These are stubs
                        until provider accounts (e.g. Gupshup, Exotel, MSG91)
                        are set up; they report "not configured" and fail.
"""
import logging
from dataclasses import dataclass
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


def get_provider(channel: str) -> Provider:
    if get_settings().notify_mode == "console":
        return ConsoleProvider(channel)
    # TODO: plug in real providers here (WhatsApp Business API, SMS, IVR voice call)
    return NotConfiguredProvider(channel)


def channels_for_contact(contact: EmergencyContact) -> list[str]:
    chans = ["whatsapp"] if contact.whatsapp_enabled else []
    return chans + ["sms", "voice"]


def notify(db: Session, alert: Alert, recipient: str, message: str, channels: list[str],
           contact: EmergencyContact | None = None) -> bool:
    """Try each channel in order until one succeeds. Returns True if delivered."""
    for channel in channels:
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
            return True
    return False


def notify_elder(db: Session, alert: Alert, elder: Elder, message: str) -> bool:
    # Elders get a push/app reminder first, then an automated voice call
    return notify(db, alert, elder.phone, message, ["push", "voice"])


def notify_contact(db: Session, alert: Alert, contact: EmergencyContact, message: str) -> bool:
    return notify(db, alert, contact.phone, message, channels_for_contact(contact), contact)


# ---------- Message templates ----------
# English only for now; translations (kn, hi, ...) come in a later phase.
def maps_link(lat: float | None, lng: float | None) -> str:
    if lat is None or lng is None:
        return "Location not available."
    return f"Location: https://maps.google.com/?q={lat},{lng}"


def msg_elder_reminder(elder: Elder) -> str:
    return f"Hello {elder.name}, please tap 'I'm okay' in the app or press 1 on the call to check in today."


def msg_missed_checkin(elder: Elder, minutes_late: int) -> str:
    return (
        f"⚠️ {elder.name} has not checked in today ({minutes_late} min past the "
        f"{elder.checkin_deadline.strftime('%H:%M')} deadline). Please call them on {elder.phone}."
    )


def msg_sos(elder: Elder, lat: float | None, lng: float | None) -> str:
    return f"🚨 SOS from {elder.name} ({elder.phone}). {maps_link(lat, lng)} Please contact them immediately."


def msg_medicine_reminder(elder: Elder, name: str, dose: str | None, instructions: str | None) -> str:
    what = f"{dose} of {name}" if dose else name
    extra = f" ({instructions})" if instructions else ""
    return f"💊 {elder.name}, it's time for {what}{extra}. Tap 'Taken' in the app after you take it."


def msg_fall(elder: Elder, lat: float | None, lng: float | None) -> str:    
    return (
        f"🚨 Possible fall detected for {elder.name} ({elder.phone}) and they did not respond. "
        f"{maps_link(lat, lng)} Please contact them immediately."
    )
